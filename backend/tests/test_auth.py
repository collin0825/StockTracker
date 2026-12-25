"""Login, sessions, lockout, roles, per-user data isolation, tokens and account deletion."""
import json
from datetime import timedelta
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select,func
from app.main import app
from app.db import now
from app.config import settings
from app.data import upsert_instrument
from app.models import Instrument,WatchItem,Strategy,Note,PaperAccount
from app.core import auth as A
from app.core.models import User,UserSession,LoginEvent
from app.modules.ledger.models import LedgerAccount,LedgerTransaction,Category,OWNER

pytestmark=pytest.mark.real_auth
H={'X-Requested-With':'wos'}
PW='Correct-horse-9'


def make_user(db,name,role='member',pw=PW,must_change=False):
    user=A.create_user(db,name,pw,role,must_change=must_change);db.commit();return user


def signed_in(name,pw=PW,remember=False):
    c=TestClient(app)
    r=c.post('/api/v1/auth/login',json={'username':name,'password':pw,'remember':remember})
    assert r.status_code==200,r.text
    return c


def test_password_hash_and_policy():
    stored=A.hash_password('a-long-passphrase')
    assert stored.startswith('scrypt$') and A.verify_password('a-long-passphrase',stored) and not A.verify_password('wrong',stored)
    for bad in ('short','password123','aaaaaaaaaaaa','alice-is-me-123'):
        with pytest.raises(ValueError):A.check_password_policy(bad,'alice')
    with pytest.raises(ValueError):A.normalize_username('A b')


def test_login_cookie_csrf_and_logout(db):
    make_user(db,'alice')
    c=TestClient(app)
    assert c.get('/api/v1/dashboard').status_code==401
    assert c.get('/api/v1/auth/status').json()=={'authenticated':False,'setup_required':False,'user':None,'signup':'closed','tailscale':None}
    assert c.post('/api/v1/auth/login',json={'username':'alice','password':'nope'}).status_code==401
    r=c.post('/api/v1/auth/login',json={'username':'Alice','password':PW})
    assert r.status_code==200 and 'httponly' in r.headers['set-cookie'].lower() and 'samesite=strict' in r.headers['set-cookie'].lower()
    raw=c.cookies.get(A.COOKIE)
    assert raw.startswith('sess_') and db.scalar(select(UserSession).where(UserSession.token_hash==A.digest(raw)))  # stored hashed only
    assert db.scalar(select(func.count()).select_from(UserSession).where(UserSession.token_hash==raw))==0
    assert c.get('/api/v1/auth/me').json()['username']=='alice'
    # Cookie-authenticated writes need the CSRF header.
    assert c.post('/api/v1/ledger/accounts',json={'name':'錢包','kind':'cash'}).status_code==403
    assert c.post('/api/v1/ledger/accounts',json={'name':'錢包','kind':'cash'},headers=H).status_code==201
    assert c.post('/api/v1/auth/logout',headers=H).status_code==200
    c.cookies.set(A.COOKIE,raw)
    assert c.get('/api/v1/auth/me').status_code==401  # revoked server-side, not just cleared
    events=[e.reason or 'ok' for e in db.scalars(select(LoginEvent).where(LoginEvent.username=='alice',LoginEvent.event=='login').order_by(LoginEvent.created_at))]
    assert events==['bad_password','ok']


def test_lockout_and_admin_unlock(db):
    make_user(db,'bob')
    c=TestClient(app)
    for _ in range(A.MAX_FAILURES):assert c.post('/api/v1/auth/login',json={'username':'bob','password':'wrong-wrong'}).status_code==401
    r=c.post('/api/v1/auth/login',json={'username':'bob','password':PW})
    assert r.status_code==429 and '鎖定' in r.json()['detail']
    admin=signed_in('owner','owner-test-passphrase')
    uid=db.scalar(select(User.id).where(User.username=='bob'))
    assert admin.get('/api/v1/auth/users').json()[-1]['locked'] is True
    assert admin.patch('/api/v1/auth/users/'+uid,json={'unlock':True},headers=H).status_code==200
    signed_in('bob')


def test_forced_password_change_revokes_other_sessions(db):
    make_user(db,'carol',must_change=True)
    first=signed_in('carol');second=signed_in('carol')
    blocked=first.get('/api/v1/dashboard')
    assert blocked.status_code==403 and blocked.json()['detail']['code']=='password_change_required'
    assert first.post('/api/v1/auth/me/password',json={'current_password':PW,'new_password':PW},headers=H).status_code==422
    assert first.post('/api/v1/auth/me/password',json={'current_password':'bad','new_password':'Another-pass-77'},headers=H).status_code==400
    r=first.post('/api/v1/auth/me/password',json={'current_password':PW,'new_password':'Another-pass-77'},headers=H)
    assert r.status_code==200 and r.json()['other_sessions_revoked']==1
    assert first.get('/api/v1/dashboard').status_code==200
    assert second.get('/api/v1/auth/me').status_code==401
    assert TestClient(app).post('/api/v1/auth/login',json={'username':'carol','password':PW}).status_code==401


def test_member_cannot_change_shared_settings(db):
    make_user(db,'dave')
    c=signed_in('dave')
    assert c.put('/api/v1/settings/scheduler',json={'enabled':True},headers=H).status_code==403
    assert c.put('/api/v1/ledger/settings',json={},headers=H).status_code==403
    assert c.get('/api/v1/agents').status_code==403
    assert c.get('/api/v1/auth/users').status_code==403
    assert c.get('/api/v1/sources').status_code==403 and c.get('/api/v1/market/industries').status_code==200  # settings closed, market data shared
    assert c.post('/api/v1/ledger/accounts',json={'name':'錢包','kind':'cash'},headers=H).status_code==201


def test_each_user_has_separate_watchlist_strategies_and_ledger(db):
    iid=upsert_instrument(db,'2330','台積電','TWSE');db.commit()
    make_user(db,'erin');make_user(db,'frank')
    e=signed_in('erin');f=signed_in('frank')
    # Every account starts with its own categories and strategy templates.
    e_strategies=e.get('/api/v1/strategies').json();f_strategies=f.get('/api/v1/strategies').json()
    assert len(e_strategies)==len(f_strategies)==4 and not {x['id'] for x in e_strategies}&{x['id'] for x in f_strategies}
    assert f.put('/api/v1/strategies/'+e_strategies[0]['id'],json={**{k:e_strategies[0][k] for k in ('name','description','enabled','spec')},'expected_version':1},headers=H).status_code in (404,422)
    assert f.get('/api/v1/strategies/'+e_strategies[0]['id']+'/versions').status_code==404
    # Watchlist
    assert e.patch(f'/api/v1/instruments/{iid}/watch',json={'watched':True},headers=H).status_code==200
    assert db.get(Instrument,iid).watched is True  # shared collection flag
    assert [x['id'] for x in e.get('/api/v1/instruments?watched=true').json()]==[iid]
    assert f.get('/api/v1/instruments?watched=true').json()==[]
    assert next(x for x in f.get('/api/v1/instruments?q=2330').json() if x['id']==iid)['watched'] is False
    assert e.patch(f'/api/v1/instruments/{iid}/watch',json={'watched':False},headers=H).status_code==200
    db.expire_all();assert db.get(Instrument,iid).watched is False
    # Ledger
    acct=e.post('/api/v1/ledger/accounts',json={'name':'玉山','kind':'credit_card'},headers=H).json()
    food=next(x for x in e.get('/api/v1/ledger/categories').json() if x['name']=='外食')
    tx=e.post('/api/v1/ledger/transactions',json={'amount':'120','merchant':'麥當勞','occurred_at':now().isoformat(),'account_id':acct['id'],'category_id':food['id']},headers=H).json()
    frank_food=next(x for x in f.get('/api/v1/ledger/categories').json() if x['name']=='外食')
    assert frank_food['id']!=food['id']
    assert f.get('/api/v1/ledger/transactions').json()==[] and f.get('/api/v1/ledger/accounts').json()==[]
    assert f.patch('/api/v1/ledger/transactions/'+tx['id'],json={'note':'x'},headers=H).status_code==404
    assert f.delete('/api/v1/ledger/transactions/'+tx['id'],headers=H).status_code==404
    # Frank cannot attach Erin's account/category to his own records.
    r=f.post('/api/v1/ledger/transactions',json={'amount':'1','merchant':'x','occurred_at':now().isoformat(),'account_id':acct['id']},headers=H)
    assert r.status_code==422
    assert f.post('/api/v1/ledger/transactions',json={'amount':'1','merchant':'x','occurred_at':now().isoformat(),'category_id':food['id']},headers=H).status_code==422
    assert e.get('/api/v1/wealth/overview').json()['liabilities']==120 and f.get('/api/v1/wealth/overview').json()['liabilities']==0
    # Notes and paper accounts
    e.post('/api/v1/notes',json={'instrument_id':iid,'content':'erin only'},headers=H)
    assert f.get('/api/v1/notes?iid='+iid).json()==[]
    paper=e.post('/api/v1/paper/accounts',json={'name':'E','initial_cash':100000},headers=H).json()
    assert f.get('/api/v1/paper/accounts').json()==[]
    assert f.post(f'/api/v1/paper/accounts/{paper["id"]}/process',headers=H).status_code==404


def test_jobs_are_visible_only_to_their_owner(db):
    make_user(db,'gina');make_user(db,'hank')
    g=signed_in('gina');h=signed_in('hank')
    job=g.post('/api/v1/strategy-drafts',json={'prompt':'均線多頭','use_llm':False},headers=H).json()
    assert g.get('/api/v1/jobs/'+job['id']).status_code==200
    assert h.get('/api/v1/jobs/'+job['id']).status_code==404
    assert all(x['id']!=job['id'] for x in h.get('/api/v1/jobs').json())
    admin=signed_in('owner','owner-test-passphrase')
    assert admin.get('/api/v1/jobs/'+job['id']).status_code==200


def test_personal_access_token_and_app_token(db,monkeypatch):
    make_user(db,'ivy')
    c=signed_in('ivy')
    created=c.post('/api/v1/auth/me/tokens',json={'name':'script','expires_days':30,'scopes':['ledger:write']},headers=H).json()
    token=created['token']
    assert token.startswith('wpat_') and 'token_hash' not in created
    api=TestClient(app,headers={'Authorization':'Bearer '+token})
    assert api.get('/api/v1/auth/me').json()['username']=='ivy'
    assert api.post('/api/v1/ledger/accounts',json={'name':'現金','kind':'cash'}).status_code==201  # no CSRF header for bearer
    assert api.post('/api/v1/auth/me/tokens',json={'name':'x'}).status_code==403  # tokens cannot mint tokens
    c.delete('/api/v1/auth/me/tokens/'+created['id'],headers=H)
    assert api.get('/api/v1/auth/me').status_code==401
    monkeypatch.setattr(settings(),'app_token','machine-token')
    machine=TestClient(app,headers={'Authorization':'Bearer machine-token'})
    assert machine.get('/api/v1/auth/me').json()['username']=='owner'  # system owner


def test_admin_manages_users_and_deletion_purges_data(db):
    admin=signed_in('owner','owner-test-passphrase')
    r=admin.post('/api/v1/auth/users',json={'username':'june','password':PW,'role':'member'},headers=H)
    assert r.status_code==201 and r.json()['must_change_password'] is True
    uid=r.json()['id']
    assert admin.post('/api/v1/auth/users',json={'username':'june','password':PW},headers=H).status_code==422
    june=signed_in('june')
    june.post('/api/v1/auth/me/password',json={'current_password':PW,'new_password':'Fresh-pass-2026'},headers=H).raise_for_status()
    june.post('/api/v1/ledger/accounts',json={'name':'J','kind':'cash'},headers=H)
    assert db.scalar(select(func.count()).select_from(LedgerAccount).where(LedgerAccount.space_id==uid))==1
    me=db.scalar(select(User.id).where(User.username=='owner'))
    assert admin.patch('/api/v1/auth/users/'+me,json={'role':'member'},headers=H).status_code==422
    assert admin.delete('/api/v1/auth/users/'+me+'?confirm=owner',headers=H).status_code==422
    assert admin.delete('/api/v1/auth/users/'+uid+'?confirm=wrong',headers=H).status_code==422
    # Disabling revokes sessions immediately.
    assert admin.patch('/api/v1/auth/users/'+uid,json={'active':False},headers=H).status_code==200
    assert june.get('/api/v1/auth/me').status_code==401
    assert admin.post(f'/api/v1/auth/users/{uid}/password',json={'password':'Reset-pass-123'},headers=H).json()['must_change_password'] is True
    r=admin.delete('/api/v1/auth/users/'+uid+'?confirm=june',headers=H)
    assert r.status_code==200
    db.expire_all()
    for owner in (LedgerAccount.space_id,Category.space_id,Strategy.user_id):assert db.scalar(select(func.count()).select_from(owner.class_).where(owner==uid))==0
    assert db.get(User,uid) is None
    assert any(e['event']=='user_deleted' for e in admin.get('/api/v1/auth/events').json())


def test_webhook_key_stops_when_owner_disabled(db):
    user=make_user(db,'kim')
    c=signed_in('kim')
    key=c.post('/api/v1/ledger/webhook-keys',json={'name':'iPhone'},headers=H).json()['api_key']
    hook=TestClient(app)
    r=hook.post('/api/v1/webhooks/apple-pay',json={'amount':'85','merchant':'星巴克'},headers={'X-API-Key':key})
    assert r.status_code==202
    tx=db.get(LedgerTransaction,r.json()['id'])
    assert tx.space_id==user.id
    row=db.get(User,user.id);row.active=False;db.commit()
    assert hook.post('/api/v1/webhooks/apple-pay',json={'amount':'86','merchant':'星巴克'},headers={'X-API-Key':key}).status_code==401


def test_claim_legacy_assigns_unowned_rows_and_watchlist(db):
    iid=upsert_instrument(db,'2317','鴻海','TWSE',watched=True)
    db.add(Note(instrument_id=iid,content='legacy note'))
    db.add(LedgerAccount(space_id='owner',name='舊帳戶',kind='cash'))
    db.flush()
    claimed=A.claim_legacy(db,'new-admin-id')
    assert claimed['research_notes']==1 and claimed['ledger.accounts']>=1 and claimed['watchlist_items']>=1
    assert db.get(WatchItem,('new-admin-id',iid))


def test_session_expiry_and_status(db):
    make_user(db,'lee')
    c=signed_in('lee')
    status=c.get('/api/v1/auth/status').json()
    assert status['authenticated'] and status['user']['username']=='lee'
    row=db.scalar(select(UserSession).join(User,User.id==UserSession.user_id).where(User.username=='lee'))
    row.last_seen_at=now()-timedelta(hours=settings().session_hours+1);db.commit()
    assert c.get('/api/v1/auth/me').status_code==401


def test_mcp_personal_token_acts_as_its_owner(db,monkeypatch):
    from app import mcp_server
    monkeypatch.setattr(mcp_server.mcp,'_session_manager',None)
    make_user(db,'mia')
    c=signed_in('mia')
    c.post('/api/v1/ledger/accounts',json={'name':'Mia 現金','kind':'cash','opening_balance':500},headers=H)
    token=c.post('/api/v1/auth/me/tokens',json={'name':'claude'},headers=H).json()['token']
    with TestClient(mcp_server.http_app(),base_url='http://127.0.0.1') as guarded:
        headers={'Authorization':'Bearer '+token,'Accept':'application/json, text/event-stream','Content-Type':'application/json'}
        r=guarded.post('/mcp',headers=headers,json={'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':'net_worth','arguments':{}}})
        assert r.status_code==200,r.text
        result=json.loads(r.json()['result']['content'][0]['text'])
        assert result['cash']==500 and [a['name'] for a in result['accounts']]==['Mia 現金']
        assert guarded.post('/mcp',headers={**headers,'Authorization':'Bearer wpat_nope'},json={}).status_code==401
