"""Accounts, login sessions, personal access tokens and the per-request principal.

* Browser: `wos_session` cookie (HttpOnly, SameSite=Strict). Only its SHA-256 is stored.
  Unsafe methods must also send `X-Requested-With: wos` (CSRF guard for cookie auth).
* Scripts / MCP: `Authorization: Bearer wpat_...` personal access token, acting as its owner
  but limited to the scopes chosen when it was created.
* APP_TOKEN (legacy machine token) acts as the system owner, the earliest active admin.

Two checks protect every request: `core/policy.py` decides which kind of action the caller
may take, and each handler filters rows by `user_id`, or by a verified space (core/spaces.py). Sources, models, schedules and the
shared report are visible to admins only.
"""
import base64
import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass
from datetime import timedelta
from fastapi import Depends,HTTPException
from sqlalchemy import select,func,update,delete,text,exists
from starlette.requests import HTTPConnection
from ..config import settings
from ..db import Session,now
from . import net,policy,rls
from .models import User,UserSession,ApiToken,LoginEvent,Space,ROLES

COOKIE='wos_session'
CSRF_HEADER='x-requested-with'
SESSION_PREFIX='sess_'
TOKEN_PREFIX='wpat_'
SAFE_METHODS={'GET','HEAD','OPTIONS'}
MAX_FAILURES=5
LOCK_MINUTES=15
IP_WINDOW_MINUTES=15
IP_MAX_FAILURES=20
SEEN_EVERY=timedelta(seconds=60)
USERNAME=re.compile(r'^[a-z0-9][a-z0-9._-]{2,39}$')
COMMON={'password','password1','password123','1234567890','12345678910','qwertyuiop','iloveyou123','admin12345','administrator','changeme123'}

# ---------- passwords ----------

N,R,P=2**14,8,1


def _b64(raw):return base64.urlsafe_b64encode(raw).decode().rstrip('=')


def _unb64(value):return base64.urlsafe_b64decode(value+'='*(-len(value)%4))


def hash_password(password):
    salt=secrets.token_bytes(16)
    digest=hashlib.scrypt(password.encode(),salt=salt,n=N,r=R,p=P,dklen=32,maxmem=64*1024*1024)
    return f'scrypt${N}${R}${P}${_b64(salt)}${_b64(digest)}'


def verify_password(password,stored):
    try:
        kind,n,r,p,salt,digest=stored.split('$')
        if kind!='scrypt':return False
        calc=hashlib.scrypt(password.encode(),salt=_unb64(salt),n=int(n),r=int(r),p=int(p),dklen=len(_unb64(digest)),maxmem=64*1024*1024)
        return hmac.compare_digest(calc,_unb64(digest))
    except (ValueError,TypeError):return False


_DUMMY=None


def burn_time(password):
    """Spend the same scrypt work for unknown users so timing does not reveal usernames."""
    global _DUMMY
    _DUMMY=_DUMMY or hash_password(secrets.token_hex(8))
    verify_password(password,_DUMMY)


def check_password_policy(password,username=''):
    if not 10<=len(password)<=128:raise ValueError('密碼長度需為 10–128 個字元')
    lowered=password.lower()
    if username and len(username)>=3 and username.lower() in lowered:raise ValueError('密碼不可包含帳號名稱')
    if lowered in COMMON or len(set(password))<4:raise ValueError('密碼太常見或重複字元過多，請換一組')


def normalize_username(username):
    value=str(username or '').strip().lower()
    if not USERNAME.match(value):raise ValueError('帳號需為 3–40 個英數字，可含 . _ -，且以英數字開頭')
    return value


NO_PASSWORD='!'   # nothing can match it: an account that signs in as somebody known elsewhere (core/signup.py)


def has_password(user):return user.password_hash!=NO_PASSWORD


def digest(raw):return hashlib.sha256(raw.encode()).hexdigest()

# ---------- principal ----------


@dataclass
class Principal:
    id:str|None
    username:str
    role:str
    via:str
    display_name:str=''
    session_id:str|None=None
    must_change_password:bool=False
    # None = everything the role allows; tokens carry an explicit, smaller set.
    scopes:frozenset|None=None
    disabled:frozenset=frozenset()
    # Shared spaces a token may use; None = every space the person is a member of.
    spaces:frozenset|None=None

    def has(self,*needs):
        held=policy.granted(self.role,self.disabled)
        if self.scopes is not None:held=held&self.scopes
        return all(self.via!='token' if x==policy.SESSION else x in held for x in needs)

    @property
    def is_admin(self):return self.has('admin')


def principal_for(user,via,session_id=None,scopes=None,spaces=None):
    return Principal(id=user.id,username=user.username,role=user.role,via=via,display_name=user.display_name or user.username,session_id=session_id,must_change_password=user.must_change_password,scopes=scopes,disabled=frozenset(user.disabled_scopes or ()),spaces=spaces)


def system_owner(db):
    """The earliest active admin: owns APP_TOKEN calls and the scheduled AI report."""
    return db.scalar(select(User).where(User.role=='admin',User.active.is_(True)).order_by(User.created_at,User.id).limit(1))


def client_ip(connection):return net.source(connection)[0]


def _session_principal(db,raw):
    if not raw or not raw.startswith(SESSION_PREFIX):return None
    row=db.scalar(select(UserSession).where(UserSession.token_hash==digest(raw),UserSession.revoked_at.is_(None)))
    stamp=now()
    if not row or row.expires_at<=stamp:return None
    idle=timedelta(days=settings().session_remember_idle_days) if row.remember else timedelta(hours=settings().session_hours)
    if stamp-row.last_seen_at>idle:return None
    user=db.get(User,row.user_id)
    if not user or not user.active:return None
    if stamp-row.last_seen_at>SEEN_EVERY:row.last_seen_at=stamp;db.commit()
    return principal_for(user,'session',row.id)


def token_principal(db,raw):
    """Resolve a Bearer value: APP_TOKEN, MCP_TOKEN (when allowed by the caller) or a personal access token."""
    raw=str(raw or '')
    app_token=settings().app_token
    if app_token and hmac.compare_digest(raw,app_token):
        owner=system_owner(db)
        return principal_for(owner,'app_token') if owner else Principal(id=None,username='app-token',role='admin',via='app_token')
    if not raw.startswith(TOKEN_PREFIX):return None
    row=db.scalar(select(ApiToken).where(ApiToken.token_hash==digest(raw),ApiToken.revoked_at.is_(None)))
    stamp=now()
    if not row or (row.expires_at and row.expires_at<=stamp):return None
    user=db.get(User,row.user_id)
    if not user or not user.active:return None
    if not row.last_used_at or stamp-row.last_used_at>SEEN_EVERY:row.last_used_at=stamp;db.commit()
    # A token cannot be used to finish a forced password change; that needs a browser login.
    return principal_for(user,'token',scopes=frozenset(row.scopes or ()),spaces=frozenset(row.space_ids or ()))


def resolve(connection):
    header=connection.headers.get('authorization','')
    with Session() as db:
        if header.startswith('Bearer '):return token_principal(db,header[7:].strip())
        return _session_principal(db,connection.cookies.get(COOKIE,''))

# ---------- authorization policy ----------

PUBLIC=re.compile(r'^(/api/v1/webhooks/|/metrics$|/health/live$|/api/v1/auth/(status|login|register|signup/check|tailscale(/enabled)?)$)')
PASSWORD_CHANGE_ALLOWED=re.compile(r'^/api/v1/auth/')


def enforce(principal,method,path,connection=None):
    if principal.must_change_password and not PASSWORD_CHANGE_ALLOWED.match(path):
        raise HTTPException(403,{'code':'password_change_required','message':'請先變更密碼'})
    if method not in SAFE_METHODS and principal.via=='session' and connection is not None and connection.headers.get(CSRF_HEADER)!='wos':
        raise HTTPException(403,'缺少 X-Requested-With 標頭')
    if connection is not None and connection.query_params.get('space') and policy.capability(method,path) is None:
        raise HTTPException(400,'這個功能不屬於任何空間，不能指定 space')  # never act on the personal ledger instead without saying so
    needs=policy.required(method,path)
    if principal.has(*needs):return
    raise HTTPException(403,policy.refusal(principal,needs,method in SAFE_METHODS))


def auth(connection:HTTPConnection):
    """Global dependency. WebSockets authenticate inside their handler."""
    path=connection.scope['path']  # the path the router matched, independent of the Host header
    if connection.scope['type']=='websocket' or PUBLIC.match(path) or not path.startswith('/api/'):return None
    principal=resolve(connection)
    if not principal:raise HTTPException(401,'請先登入')
    enforce(principal,connection.scope.get('method','GET'),path,connection)
    connection.state.principal=principal
    return principal


def current_user(principal:Principal|None=Depends(auth)):
    """The signed-in user whose data a scoped endpoint reads or writes."""
    if principal is None:raise HTTPException(401,'請先登入')
    if principal.id is None:raise HTTPException(409,'尚未建立任何帳號，請先建立管理員')
    return principal


def require_admin(principal:Principal=Depends(current_user)):
    if not principal.is_admin:raise HTTPException(403,'僅管理員可執行')
    return principal

# ---------- login / sessions ----------


def record(db,event,success,user=None,username='',reason='',ip='',user_agent='',detail=None):
    if event=='login':
        from .metrics import LOGIN
        LOGIN.labels('success' if success else reason or 'failed',(detail or {}).get('method','password')).inc()
    row=LoginEvent(user_id=user.id if user else None,username=(user.username if user else username)[:40],event=event,success=success,reason=reason[:300],ip=ip[:64],user_agent=user_agent[:300],detail=detail or {});db.add(row)
    return row


class LoginFailed(Exception):
    def __init__(self,status,message):
        super().__init__(message);self.status=status;self.message=message


def login(db,username,password,ip='',user_agent='',remember=False):
    """Return (raw session token, session row, user). Commits failures so lockout counts survive."""
    stamp=now();name=str(username or '').strip().lower()[:40]
    recent=db.scalar(select(func.count()).select_from(LoginEvent).where(LoginEvent.ip==ip,LoginEvent.event=='login',LoginEvent.success.is_(False),LoginEvent.created_at>=stamp-timedelta(minutes=IP_WINDOW_MINUTES)))
    if ip and recent>=IP_MAX_FAILURES:
        record(db,'login',False,username=name,reason='ip_throttled',ip=ip,user_agent=user_agent);db.commit()
        raise LoginFailed(429,f'登入失敗次數過多，請 {IP_WINDOW_MINUTES} 分鐘後再試')
    user=db.scalar(select(User).where(User.username==name).with_for_update())
    if not user or not user.active:
        burn_time(password)
        record(db,'login',False,user=user,username=name,reason='unknown_user' if not user else 'inactive',ip=ip,user_agent=user_agent);db.commit()
        raise LoginFailed(401,'帳號或密碼錯誤')
    if not has_password(user):
        burn_time(password)
        record(db,'login',False,user=user,reason='no_password',ip=ip,user_agent=user_agent);db.commit()
        raise LoginFailed(401,'帳號或密碼錯誤')
    if user.locked_until and user.locked_until>stamp:
        burn_time(password)
        record(db,'login',False,user=user,reason='locked',ip=ip,user_agent=user_agent);db.commit()
        minutes=max(1,int((user.locked_until-stamp).total_seconds()//60)+1)
        raise LoginFailed(429,f'帳號已暫時鎖定，請 {minutes} 分鐘後再試')
    if not verify_password(password,user.password_hash):
        user.failed_attempts+=1;reason='bad_password'
        if user.failed_attempts>=MAX_FAILURES:
            user.locked_until=stamp+timedelta(minutes=LOCK_MINUTES);user.failed_attempts=0;reason='bad_password_locked'
        record(db,'login',False,user=user,reason=reason,ip=ip,user_agent=user_agent);db.commit()
        raise LoginFailed(401,'帳號或密碼錯誤'+('，帳號已暫時鎖定' if reason.endswith('locked') else ''))
    user.failed_attempts=0;user.locked_until=None;user.last_login_at=stamp
    raw,row=new_session(db,user,ip,user_agent,remember)
    record(db,'login',True,user=user,ip=ip,user_agent=user_agent,detail={'method':'password','session_id':row.id,'remember':remember})
    return raw,row,user


def new_session(db,user,ip='',user_agent='',remember=False):
    raw=SESSION_PREFIX+secrets.token_urlsafe(32);stamp=now()
    life=timedelta(days=settings().session_remember_days) if remember else timedelta(hours=settings().session_hours)
    row=UserSession(user_id=user.id,token_hash=digest(raw),remember=remember,ip=ip[:64],user_agent=user_agent[:300],created_at=stamp,last_seen_at=stamp,expires_at=stamp+life)
    db.add(row);db.flush()
    return raw,row


def revoke_sessions(db,user_id,keep=None):
    q=update(UserSession).where(UserSession.user_id==user_id,UserSession.revoked_at.is_(None))
    if keep:q=q.where(UserSession.id!=keep)
    return db.execute(q.values(revoked_at=now())).rowcount


def set_password(db,user,password,must_change=False):
    check_password_policy(password,user.username)
    if verify_password(password,user.password_hash):raise ValueError('新密碼不可與目前密碼相同')
    user.password_hash=hash_password(password);user.must_change_password=must_change
    user.password_changed_at=now();user.updated_at=now();user.failed_attempts=0;user.locked_until=None


def new_api_token(db,user,name,days=None,scopes=(),space_ids=()):
    from .spaces import households
    beyond=set(space_ids)-{s.id for s,_ in households(db,principal_for(user,'session')) if not s.archived_at}
    if beyond:raise ValueError('只能選擇你目前是成員的共用帳本')
    raw=TOKEN_PREFIX+secrets.token_urlsafe(32)
    row=ApiToken(user_id=user.id,name=name[:100],scopes=policy.normalize(scopes,policy.granted(user.role,user.disabled_scopes)),space_ids=sorted(set(space_ids)),token_hash=digest(raw),prefix=raw[:12],expires_at=now()+timedelta(days=days) if days else None)
    db.add(row);db.flush()
    return raw,row

# ---------- users and data ownership ----------


def active_admins(db,exclude=None):
    q=select(func.count()).select_from(User).where(User.role=='admin',User.active.is_(True))
    if exclude:q=q.where(User.id!=exclude)
    return db.scalar(q)


def create_user(db,username,password,role='member',display_name='',must_change=True,actor=None,disabled_scopes=(),by='system'):
    """`password` None: the account has no password and needs another way in."""
    name=normalize_username(username)
    if role not in ROLES:raise ValueError('角色只能是 '+'、'.join(ROLES))
    if password is not None:check_password_policy(password,name)
    if db.scalar(select(User.id).where(User.username==name)):raise ValueError('帳號已存在')
    first=not db.scalar(select(func.count()).select_from(User))
    if first:role='admin'
    from .spaces import create_personal
    user=User(username=name,display_name=(display_name or name)[:80],role=role,password_hash=hash_password(password) if password is not None else NO_PASSWORD,must_change_password=must_change,disabled_scopes=policy.switched_off(disabled_scopes))
    db.add(user);db.flush()
    if first:claim_legacy(db,user.id)
    seed_user(db,user.id);create_personal(db,user)
    record(db,'user_created',True,user=user,detail={'by':actor.username if actor else by,'role':role})
    return user


def seed_user(db,user_id):
    """Every new account starts with the default ledger categories and strategy templates."""
    from ..modules.ledger.service import seed_ledger
    from ..strategy_service import seed_user_strategies
    rls.allow(db,user_id);seed_ledger(db,user_id);seed_user_strategies(db,user_id)


LEDGER_OWNED=('ledger.accounts','ledger.categories','ledger.transactions','ledger.merchant_memory','ledger.webhook_keys','ledger.statement_imports','wealth.holdings','wealth.net_worth_snapshots','wealth.advisor_questions')
MARKET_OWNED=('strategies','strategy_drafts','backtests','paper_accounts','alert_rules','research_notes')


def claim_legacy(db,user_id):
    """Give data created before accounts existed to the first admin."""
    claimed={}
    with rls.everything(db):
        for table in LEDGER_OWNED:claimed[table]=db.execute(text(f"UPDATE {table} SET user_id=:u WHERE user_id='owner'"),{'u':user_id}).rowcount
    for table in MARKET_OWNED:claimed[table]=db.execute(text(f'UPDATE {table} SET user_id=:u WHERE user_id IS NULL'),{'u':user_id}).rowcount
    from ..models import Instrument,WatchItem,AppSetting
    if not db.scalar(select(func.count()).select_from(WatchItem).where(WatchItem.user_id==user_id)):
        order=db.get(AppSetting,'watchlist_order');ids=list(order.value.get('ids',[])) if order else []
        rank={iid:n for n,iid in enumerate(ids)}
        watched=sorted(db.scalars(select(Instrument).where(Instrument.watched.is_(True))),key=lambda x:(rank.get(x.id,len(ids)),x.code))
        for n,inst in enumerate(watched):db.add(WatchItem(user_id=user_id,instrument_id=inst.id,position=n))
        claimed['watchlist_items']=len(watched)
    db.flush()
    return claimed


def delete_user(db,user,own=False):
    """Remove one account and everything it owns. Shared market data is untouched, and so is what the
    person recorded in a household that others still use. `own`: they do it themselves."""
    from . import spaces
    uid=user.id;p={'u':uid};rls.allow(db,uid);spaces.prepare_deletion(db,user,own)
    statements=[
        'DELETE FROM signal_outcomes WHERE signal_id IN (SELECT s.id FROM strategy_signals s JOIN strategies t ON t.id=s.strategy_id WHERE t.user_id=:u)',
        'DELETE FROM strategy_signals WHERE strategy_id IN (SELECT id FROM strategies WHERE user_id=:u)',
        'DELETE FROM screening_runs WHERE strategy_id IN (SELECT id FROM strategies WHERE user_id=:u)',
        'DELETE FROM strategy_versions WHERE strategy_id IN (SELECT id FROM strategies WHERE user_id=:u)',
        'DELETE FROM strategies WHERE user_id=:u',
        'DELETE FROM strategy_drafts WHERE user_id=:u',
        'DELETE FROM backtests WHERE user_id=:u',
        'DELETE FROM research_notes WHERE user_id=:u',
        'DELETE FROM alerts WHERE rule_id IN (SELECT id FROM alert_rules WHERE user_id=:u)',
        'DELETE FROM alert_rules WHERE user_id=:u',
        'DELETE FROM paper_orders WHERE account_id IN (SELECT id FROM paper_accounts WHERE user_id=:u)',
        'DELETE FROM positions WHERE account_id IN (SELECT id FROM paper_accounts WHERE user_id=:u)',
        'DELETE FROM cash_ledger WHERE account_id IN (SELECT id FROM paper_accounts WHERE user_id=:u)',
        'DELETE FROM paper_accounts WHERE user_id=:u',
        'DELETE FROM watchlist_items WHERE user_id=:u',
        'DELETE FROM wealth.advisor_questions WHERE user_id=:u',
        'DELETE FROM ledger.webhook_keys WHERE user_id=:u',
        'DELETE FROM notification_outbox WHERE user_id=:u',
        'DELETE FROM reports WHERE user_id=:u',
        "DELETE FROM jobs WHERE payload->>'user_id'=:u",
        "DELETE FROM app_settings WHERE key IN ('telegram:'||:u,'budget_alerts_sent:'||:u,'tg_setup:personal:'||:u,'tg_setup:alerts:'||:u,'tg_setup:join:'||:u,'tg_ask:'||:u,'tg_expect:'||:u,'tg_chats:'||:u)",
        "UPDATE app_settings SET value=value #- ARRAY['people',CAST(:u AS text)] WHERE key='telegram_alerts'",
    ]
    removed=spaces.purge_ledger(db,uid)
    for sql in statements:removed[sql.split()[2]]=removed.get(sql.split()[2],0)+db.execute(text(sql),p).rowcount
    from ..models import Instrument,WatchItem
    db.execute(update(Instrument).where(Instrument.watched.is_(True),~exists().where(WatchItem.instrument_id==Instrument.id)).values(watched=False))
    # Cost records stay for the site budget, without saying whose they were.
    db.execute(text('UPDATE llm_usage SET user_id=NULL WHERE user_id=:u'),p)
    db.execute(text('UPDATE core.mcp_calls SET user_id=NULL WHERE user_id=:u'),p)
    db.execute(delete(Space).where(Space.id==uid))
    db.execute(delete(UserSession).where(UserSession.user_id==uid));db.execute(delete(ApiToken).where(ApiToken.user_id==uid))
    db.delete(user);db.flush()
    return removed


def ensure_initial_admin(db):
    """First start: create the admin from INITIAL_ADMIN_USERNAME / INITIAL_ADMIN_PASSWORD (forced change on first login)."""
    s=settings()
    if not s.initial_admin_password or db.scalar(select(func.count()).select_from(User)):return None
    return create_user(db,s.initial_admin_username or 'admin',s.initial_admin_password,'admin','管理員',must_change=True)


def user_view(user):
    return {'id':user.id,'username':user.username,'display_name':user.display_name,'role':user.role,'disabled_scopes':user.disabled_scopes,'active':user.active,'must_change_password':user.must_change_password,'has_password':has_password(user),
            'ai_daily_calls':user.ai_daily_calls,'ai_monthly_usd':user.ai_monthly_usd,
            'locked':bool(user.locked_until and user.locked_until>now()),'locked_until':user.locked_until,'last_login_at':user.last_login_at,'password_changed_at':user.password_changed_at,'created_at':user.created_at}
