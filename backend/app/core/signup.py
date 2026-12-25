"""Letting people make their own account, and signing in as the person Tailscale says they are (docs/auth.md).

Who may register is an administrator's choice: nobody (the default), people with a sign-up link, or anyone who can open
the site; people arriving through Tailscale can be let in separately. A new account is always a plain member. An open
invitation to a household counts as permission too, for one account, unless registration is closed.

Tailscale Serve adds who is calling to every request. That is read in a few places only: to say so on the login page,
to exchange it for a normal session when the person presses the button, and to prove who somebody is. All other
requests go by the session, so signing out, removing a device and disabling an account work as always.
Administrators never sign in this way.
"""
import re
import secrets
import unicodedata
from dataclasses import dataclass
from datetime import timedelta
from email.header import decode_header,make_header
from typing import Literal
from fastapi import HTTPException
from pydantic import BaseModel,ConfigDict,Field,field_validator,model_validator
from sqlalchemy import select,func,delete
from ..db import now
from ..models import AppSetting
from . import auth as A,net,policy
from .models import LoginEvent,SignupLink,Space,SpaceInvite,User,UserIdentity

KEY='signup'
TAILSCALE='tailscale'
LINK_PREFIX='reg_'
TRIES_PER_HOUR=10          # accounts made, and refusals, from one address
CONFIRM_FAILURES=10        # wrong passwords inside an open session, per account in 15 minutes
LOCK=7240815               # one registration at a time, so that limits hold
RESERVED={'admin','administrator','root','system','support','owner','wealthos','wealth-os'}   # names that could mislead others
CLOSED='這個網站目前沒有開放註冊，請向系統管理員要帳號'
ONLY_LINK='需要有效的註冊連結或家庭邀請連結才能註冊。連結可能已經過期、額滿或被撤銷，請向對方要一個新的'


class SignupSettings(BaseModel):
    model_config=ConfigDict(extra='forbid')
    mode:Literal['closed','link','open']='closed'
    tailscale_login:bool=False
    tailscale_signup:bool=False           # makes an account the first time, whatever `mode` says
    disabled_scopes:list[str]=Field(default_factory=list,max_length=20)   # what new accounts start without
    max_accounts:int=Field(20,ge=1,le=200)

    @field_validator('disabled_scopes')
    @classmethod
    def known(cls,v):return policy.switched_off(v)

    @model_validator(mode='after')
    def together(self):
        if not self.tailscale_login:self.tailscale_signup=False
        return self


def load(db):
    row=db.get(AppSetting,KEY);return SignupSettings.model_validate(row.value if row else {})


def save(db,data):
    value=data.model_dump(mode='json');row=db.get(AppSetting,KEY)
    if row:row.value=value
    else:db.add(AppSetting(key=KEY,value=value))
    return data


def refuse(db,event,status,reason,message,ip='',user_agent='',user=None,username='',detail=None):
    """Write down why, keep that, and say no."""
    A.record(db,event,False,user=user,username=username,reason=reason,ip=ip,user_agent=user_agent,detail=detail);db.commit()
    raise HTTPException(status,message)

# ---------- sign-up links ----------


def usable_link():return (SignupLink.revoked_at.is_(None),SignupLink.expires_at>now(),SignupLink.uses<SignupLink.max_uses)


def new_link(db,admin_id,note='',max_uses=5,days=7):
    raw=LINK_PREFIX+secrets.token_urlsafe(24)
    row=SignupLink(token_hash=A.digest(raw),note=note.strip()[:80],max_uses=max_uses,uses=0,expires_at=now()+timedelta(days=days),created_by=admin_id);db.add(row);db.flush()
    return raw,row


def find_link(db,raw):return db.scalar(select(SignupLink).where(SignupLink.token_hash==A.digest(raw.strip()),*usable_link())) if raw else None


def find_invite(db,raw):
    """An open invitation to a household that nobody has registered with yet."""
    if not raw:return None
    q=select(SpaceInvite).join(Space,Space.id==SpaceInvite.space_id).where(SpaceInvite.token_hash==A.digest(raw.strip()),SpaceInvite.used_at.is_(None),SpaceInvite.revoked_at.is_(None),SpaceInvite.expires_at>now(),Space.archived_at.is_(None))
    row=db.scalar(q)
    used=row and db.scalar(select(LoginEvent.id).where(LoginEvent.event=='register',LoginEvent.success.is_(True),LoginEvent.detail['invite_id'].astext==row.id).limit(1))
    return None if used else row


def permission(db,config,raw_link='',raw_invite='',tailscale=False):
    """What lets this person make an account: (how, the link or invitation), or None."""
    if config.mode!='closed':
        link=find_link(db,raw_link)
        if link:return 'link',link
        invite=find_invite(db,raw_invite)
        if invite:return 'invite',invite
        if config.mode=='open':return 'open',None
    return (TAILSCALE,None) if tailscale and config.tailscale_signup else None


def throttle(db,ip,user_agent):
    """Registering tells whether a name is taken and tries links, so it is limited like guessing a password."""
    tries=db.scalar(select(func.count()).select_from(LoginEvent).where(LoginEvent.ip==ip,LoginEvent.created_at>=now()-timedelta(hours=1),LoginEvent.reason!='ip_throttled',
        (LoginEvent.event=='register')|((LoginEvent.event=='signup_link')&LoginEvent.success.is_(False))))
    if tries>=TRIES_PER_HOUR:refuse(db,'register',429,'ip_throttled','註冊嘗試次數過多，請一小時後再試',ip,user_agent)


def check_link(db,raw_link,raw_invite,ip,user_agent):
    """For the page: may this link be used? The same answer for every reason."""
    throttle(db,ip,user_agent);config=load(db);found=permission(db,config,raw_link,raw_invite)
    if not found or found[0]=='open':refuse(db,'signup_link',403 if config.mode=='closed' else 404,'closed' if config.mode=='closed' else 'invalid',CLOSED if config.mode=='closed' else ONLY_LINK,ip,user_agent)
    return found

# ---------- making the account ----------


def derived_name(db,login):
    """A free account name from alice.wu@example.com."""
    base=re.sub(r'[^a-z0-9._-]+','-',login.split('@')[0]).strip('._-')[:34]
    if len(base)<3:base=('user-'+base).rstrip('-')
    taken=set(db.scalars(select(User.username).where(User.username.startswith(base,autoescape=True))))|RESERVED
    return next(name for name in (base,*(f'{base}-{n}' for n in range(2,10000))) if name not in taken)


def register(db,ip,user_agent,username='',password=None,display_name='',raw_link='',raw_invite='',identity=None):
    """A new member, or HTTPException. With `identity` the account belongs to that Tailscale person and has no password."""
    say=lambda status,reason,message:refuse(db,'register',status,reason,message,ip,user_agent,username=identity.login if identity else username,detail={'method':TAILSCALE} if identity else None)
    throttle(db,ip,user_agent);db.execute(select(func.pg_advisory_xact_lock(LOCK)));config=load(db)
    if identity and (row:=find_identity(db,identity)):return db.get(User,row.user_id)   # a second press while the first was being handled
    if not A.active_admins(db):say(403,'no_admin','這個網站還沒有系統管理員，目前不能註冊')   # the first account would become one
    allowed=permission(db,config,raw_link,raw_invite,tailscale=identity is not None)
    if not allowed:say(403,'closed' if config.mode=='closed' else 'invalid',CLOSED if config.mode=='closed' else ONLY_LINK)
    if db.scalar(select(func.count()).select_from(User))>=config.max_accounts:say(403,'full','這個網站的帳號數已經到上限，請聯絡系統管理員')
    if identity:name=derived_name(db,identity.login);display_name=display_name or identity.name
    else:
        name=A.normalize_username(username);A.check_password_policy(password,name)
        if name in RESERVED or db.scalar(select(User.id).where(User.username==name)):say(409,'name_taken','這個帳號名稱不能使用，請換一個')
    how,by=allowed;detail={'method':TAILSCALE if identity else 'password','how':how}
    if how=='link':by.uses+=1;detail|={'link_id':by.id,'link':by.note}
    if how=='invite':detail['invite_id']=by.id
    user=A.create_user(db,name,password,'member',display_name.strip(),must_change=False,disabled_scopes=config.disabled_scopes,by='signup')
    if identity:add_identity(db,user,identity)
    event=A.record(db,'register',True,user=user,ip=ip,user_agent=user_agent,detail=detail);db.flush()
    from ..workflows import enqueue
    enqueue(db,'signup_notice',{'event_id':event.id},queue='ledger',priority=10,dedup_key='signup_notice:'+event.id)
    return user


HOW={'link':'用註冊連結','invite':'用家庭邀請連結','open':'自行註冊（目前任何人都能註冊）',TAILSCALE:'從 Tailscale 第一次登入'}


def notice(db,event_id):
    """Job `signup_notice`: tell the administrators. Nobody connected to Telegram: the login record has it."""
    from ..telegram import TelegramError,send_text
    from ..telegram_setup import alert_recipients
    event=db.get(LoginEvent,event_id);user=db.get(User,event.user_id) if event and event.user_id else None
    if not user:return {'status':'gone'}
    total=db.scalar(select(func.count()).select_from(User));link=event.detail.get('link')
    text='\n'.join(['👤 有新帳號註冊',f'{user.display_name}（{user.username}）',HOW.get(event.detail.get('how'),'')+(f'「{link}」' if link else '')+('，沒有設密碼' if not A.has_password(user) else ''),f'目前共 {total} 個帳號。不認識這個人時，請到網站「使用者管理」停用或刪除。'])
    sent=0;people=alert_recipients(db)
    for _,config in people:
        try:send_text(config,text);sent+=1
        except (TelegramError,ValueError):pass   # one closed chat must not keep the message from the others
    if people and not sent:raise ValueError('註冊通知沒有送達任何管理員，請檢查告警 bot')
    return {'status':'sent' if sent else 'no_recipient','sent':sent}

# ---------- who Tailscale says it is ----------


@dataclass(frozen=True)
class Caller:
    login:str
    name:str


def _plain(value):
    """Tailscale writes other alphabets as RFC 2047 words: =?utf-8?q?...?="""
    try:text=str(make_header(decode_header(value)))
    except (ValueError,LookupError,TypeError):return ''
    return ' '.join(''.join(c if unicodedata.category(c)[0]!='C' else ' ' for c in unicodedata.normalize('NFC',text)).split())


def caller(request,config):
    """The Tailscale person behind this request, or None. The header counts only while the feature is on, and only
    on a request that came through the proxy on this machine from an address inside a tailnet."""
    if not config.tailscale_login:return None
    ip,proxy=net.source(request)
    if not proxy or not net.in_tailnet(ip) or request.headers.get('tailscale-funnel-request'):return None
    login=_plain(request.headers.get('tailscale-user-login','')).lower()
    if not re.fullmatch(r'[^\s,;"<>]{1,200}',login):return None
    return Caller(login,_plain(request.headers.get('tailscale-user-name',''))[:80] or login.split('@')[0][:80])


def find_identity(db,who):return db.scalar(select(UserIdentity).where(UserIdentity.provider==TAILSCALE,UserIdentity.subject==who.login)) if who else None


def identities(db,user_id):return list(db.scalars(select(UserIdentity).where(UserIdentity.user_id==user_id).order_by(UserIdentity.created_at)))


def add_identity(db,user,who):
    # Tailscale does not say that the login is a working mailbox, so the address is never marked as verified.
    domain=who.login.partition('@')[2];row=UserIdentity(user_id=user.id,provider=TAILSCALE,subject=who.login,email=who.login if '.' in domain else '',email_verified=False);db.add(row);db.flush()
    return row


def greeting(db,config,request):
    """What the login page may offer to the caller it recognises."""
    who=caller(request,config)
    if not who:return None
    row=find_identity(db,who);user=db.get(User,row.user_id) if row else None
    if user:state='ready' if user.active and user.role!='admin' else 'blocked'
    elif not A.active_admins(db):state='unlinked'
    else:state='new' if permission(db,config,tailscale=True) else 'needs_link' if config.mode=='link' else 'unlinked'
    return {'login':who.login,'name':who.name,'state':state}


def tailscale_sign_in(db,request,ip,user_agent,remember=False,raw_link='',raw_invite=''):
    """(raw session token, session row, user). Registers the person first when that is allowed."""
    how={'method':TAILSCALE};config=load(db);who=caller(request,config)
    say=lambda status,reason,message,user=None:refuse(db,'login',status,reason,message,ip,user_agent,user=user,username=who.login if who else '',detail=how)
    if not who:say(403,'no_identity','沒有收到 Tailscale 的身分。請確認這台裝置已連上 Tailscale，並用 Tailscale 的網址開啟本站')
    row=find_identity(db,who);user=db.scalar(select(User).where(User.id==row.user_id).with_for_update()) if row else None
    if user and not user.active:say(403,'inactive','這個帳號已停用，請聯絡系統管理員',user)
    if user and user.role=='admin':say(403,'admin_identity','系統管理員只能用帳號密碼登入',user)
    if not user:
        if not permission(db,config,raw_link,raw_invite,tailscale=True):say(403,'not_linked','這個 Tailscale 帳號還沒有連到這裡的帳號。已經有帳號時，請先用帳號密碼登入，再到「帳號與登入」綁定')
        user=register(db,ip,user_agent,raw_link=raw_link,raw_invite=raw_invite,identity=who);row=find_identity(db,who)
    row.last_used_at=user.last_login_at=now()
    raw,session=A.new_session(db,user,ip,user_agent,remember)
    A.record(db,'login',True,user=user,ip=ip,user_agent=user_agent,detail={**how,'session_id':session.id,'remember':remember})
    return raw,session,user


def link_identity(db,user,who):
    """Joins the caller's Tailscale login to an account whose owner is signed in and has just confirmed it."""
    if user.role=='admin':raise HTTPException(403,'系統管理員只能用帳號密碼登入，不能綁定 Tailscale')
    if not who:raise HTTPException(400,'沒有收到 Tailscale 的身分。請用 Tailscale 的網址開啟這一頁再綁定')
    taken=find_identity(db,who)
    if taken:raise HTTPException(409,'這個 Tailscale 帳號已經綁定'+('在你的帳號' if taken.user_id==user.id else '另一個帳號'))
    if any(x.provider==TAILSCALE for x in identities(db,user.id)):raise ValueError('你的帳號已經綁定另一個 Tailscale 帳號，請先解除')
    return add_identity(db,user,who)


def unlink_identity(db,user,iid):
    rows=identities(db,user.id);row=next((x for x in rows if x.id==iid),None)
    if not row:raise HTTPException(404,'找不到這個登入方式')
    if len(rows)==1 and not A.has_password(user):raise ValueError('這是你唯一的登入方式。請先設定密碼，再解除綁定')
    db.delete(row);db.flush();return row


def drop_identities(db,user):return db.execute(delete(UserIdentity).where(UserIdentity.user_id==user.id)).rowcount


def confirm_person(db,request,user,password):
    """Before something that cannot be taken back: the password, or for an account without one, the Tailscale person it
    belongs to. An open browser alone is not enough."""
    ip,agent=A.client_ip(request),request.headers.get('user-agent','')[:300]
    failures=db.scalar(select(func.count()).select_from(LoginEvent).where(LoginEvent.user_id==user.id,LoginEvent.event=='confirm',LoginEvent.success.is_(False),LoginEvent.created_at>=now()-timedelta(minutes=A.LOCK_MINUTES)))
    if failures>=CONFIRM_FAILURES:raise HTTPException(429,f'密碼錯誤次數過多，請 {A.LOCK_MINUTES} 分鐘後再試')
    if A.has_password(user):
        if A.verify_password(password or '',user.password_hash):return
        refuse(db,'confirm',400,'bad_current','目前密碼不正確',ip,agent,user=user)
    row=find_identity(db,caller(request,load(db)))
    if not row or row.user_id!=user.id:refuse(db,'confirm',400,'no_identity','你的帳號沒有密碼，要用綁定的 Tailscale 確認身分。請用 Tailscale 的網址開啟這一頁再試一次',ip,agent,user=user)
