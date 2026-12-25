"""Making one's own account, signing in as the person Tailscale names, and deleting one's own account."""
from datetime import timedelta
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select,func
from app.main import app
from app.config import settings
from app.db import now
from app.core import auth as A,net,signup as S
from app.core.models import LoginEvent,SignupLink,SpaceInvite,User,UserIdentity,UserSession
from app.models import Job
from test_auth import H,PW,make_user
from test_policy import OWNER_LOGIN

pytestmark=pytest.mark.real_auth
API='/api/v1/auth'


def tail(login='wulin@example.com',name='Wu',ip='100.101.102.103',**more):
    """The headers nginx passes on for somebody who came through Tailscale Serve."""
    return {**H,'X-Real-IP':'127.0.0.1','X-Forwarded-For':ip+', 127.0.0.1','Tailscale-User-Login':login,'Tailscale-User-Name':name,**more}


def browser(**headers):return TestClient(app,headers={**H,**headers})


def login(name,pw=PW,c=None):
    c=c or browser();r=c.post(API+'/login',json={'username':name,'password':pw});assert r.status_code==200,r.text;return c


@pytest.fixture
def admin(db):return login(*OWNER_LOGIN)


def allow(admin,**changes):
    now_=admin.get(API+'/signup').json();keys=('mode','tailscale_login','tailscale_signup','disabled_scopes','max_accounts')
    r=admin.put(API+'/signup',json={**{k:now_[k] for k in keys},**changes});assert r.status_code==200,r.text;return r.json()


def register(name,expect=201,c=None,**body):
    c=c or browser();r=c.post(API+'/register',json={'username':name,'password':PW,**body});assert r.status_code==expect,r.text;return c if expect==201 else r.json()['detail']


def new_link(admin,**body):
    r=admin.post(API+'/signup/links',json=body);assert r.status_code==201,r.text;return r.json()


def reasons(db,event):db.expire_all();return [e.reason or 'ok' for e in db.scalars(select(LoginEvent).where(LoginEvent.event==event).order_by(LoginEvent.created_at,LoginEvent.id))]

# ---------- where a request comes from ----------


class Asked:
    def __init__(self,peer='',**headers):self.headers={k.replace('_','-'):v for k,v in headers.items()};self.client=type('Peer',(),{'host':peer})()


@pytest.mark.parametrize('peer,forwarded,found',[
    ('127.0.0.1','100.64.1.2, 127.0.0.1',('100.64.1.2','127.0.0.1')),            # Tailscale Serve, then nginx adding its own caller
    ('192.168.127.1','fd7a:115c:a1e0::1, 192.168.127.1',('fd7a:115c:a1e0::1','192.168.127.1')),
    ('127.0.0.1','127.0.0.1',('127.0.0.1','')),                                  # this computer itself
    ('127.0.0.1','',('127.0.0.1','')),
    ('127.0.0.1','8.8.8.8, 100.64.1.2, 127.0.0.1',('100.64.1.2','127.0.0.1')),   # what the caller wrote is on the left
    ('127.0.0.1','8.8.8.8, not-an-address',('127.0.0.1','')),
    ('203.0.113.9','100.64.1.2, 203.0.113.9',('203.0.113.9','')),                # anybody may write the header
    ('::ffff:127.0.0.1','100.64.1.2',('100.64.1.2','::ffff:127.0.0.1')),
    ('testclient','100.64.1.2',('testclient','')),
])
def test_forwarded_addresses_count_only_from_a_local_proxy(peer,forwarded,found):
    assert net.source(Asked(x_real_ip=peer,x_forwarded_for=forwarded))==found
    assert net.source(Asked(peer,x_forwarded_for=forwarded))==found


def test_another_proxy_can_be_named(monkeypatch):
    asked=Asked(x_real_ip='10.200.0.7',x_forwarded_for='203.0.113.5')
    assert net.source(asked)[0]=='10.200.0.7'
    monkeypatch.setattr(settings(),'trusted_proxies',' 10.200.0.0/24, nonsense');assert net.source(asked)==('203.0.113.5','10.200.0.7')


def test_one_person_guessing_does_not_lock_everybody_out(db,monkeypatch):
    monkeypatch.setattr(A,'IP_MAX_FAILURES',3);make_user(db,'bob')
    one=browser(**{'X-Real-IP':'127.0.0.1','X-Forwarded-For':'100.64.0.1, 127.0.0.1'})
    for _ in range(3):assert one.post(API+'/login',json={'username':'nobody','password':'x'}).status_code==401
    assert one.post(API+'/login',json={'username':'bob','password':PW}).status_code==429
    login('bob',c=browser(**{'X-Real-IP':'127.0.0.1','X-Forwarded-For':'100.64.0.2, 127.0.0.1'}))
    assert {e.ip for e in db.scalars(select(LoginEvent).where(LoginEvent.event=='login'))}=={'100.64.0.1','100.64.0.2'}
    # From outside the machine, writing another address each time does not help.
    for n in range(3):browser(**{'X-Real-IP':'203.0.113.9','X-Forwarded-For':f'100.64.9.{n}'}).post(API+'/login',json={'username':'nobody','password':'x'})
    assert browser(**{'X-Real-IP':'203.0.113.9','X-Forwarded-For':'100.64.9.9'}).post(API+'/login',json={'username':'bob','password':PW}).status_code==429

# ---------- registering ----------


def test_closed_is_the_default_and_stays_closed(db,admin):
    assert browser().get(API+'/status').json()['signup']=='closed'
    assert '沒有開放' in register('mei',403)
    link=new_link(admin)['token'];assert '沒有開放' in register('mei',403,link=link)
    home=admin.post('/api/v1/spaces',json={'name':'家'}).json()['id'];invite=admin.post(f'/api/v1/spaces/{home}/invites',json={'role':'editor'}).json()['token']
    register('mei',403,invite=invite);assert browser().post(API+'/signup/check',json={'link':link}).status_code==403
    assert db.scalar(select(func.count()).select_from(User))==1


def test_a_link_lets_in_as_many_as_it_says(db,admin):
    allow(admin,mode='link',disabled_scopes=['ai:use','wealth:write']);made=new_link(admin,note='家人',max_uses=2,days=3);token=made['token']
    assert token.startswith('reg_') and not db.scalar(select(SignupLink).where(SignupLink.token_hash==token)) and db.scalar(select(SignupLink)).token_hash==A.digest(token)
    assert '註冊連結' in register('mei',403) and '註冊連結' in register('mei',403,link='reg_guess')
    assert browser().post(API+'/signup/check',json={'link':token}).json()['how']=='link'
    mei=register('mei',link=token,display_name='小美');me=mei.get(API+'/me').json()
    assert me['role']=='member' and me['display_name']=='小美' and me['disabled_scopes']==['wealth:write','ai:use'] and not me['must_change_password'] and 'admin' not in me['scopes']
    # A plain account: its own categories, nobody else's data, the site's AI limits.
    assert mei.get('/api/v1/ledger/categories').json() and mei.get('/api/v1/agents').status_code==403 and mei.get('/api/v1/ai/quota').json()['daily_calls']['limit']==20
    register('jun',link=token);register('kai',403,link=token)   # full
    assert [(x['uses'],x['state'],x['note']) for x in admin.get(API+'/signup').json()['links']]==[(2,'full','家人')]
    for change in ({'revoked_at':now()},{'expires_at':now()-timedelta(minutes=1)}):
        one=new_link(admin);row=db.get(SignupLink,one['id']);[setattr(row,k,v) for k,v in change.items()];db.commit();register('kai',403,link=one['token'])
    one=new_link(admin);assert admin.delete(API+'/signup/links/'+one['id']).json()['state']=='revoked';assert browser(**{'X-Real-IP':'203.0.113.1'}).post(API+'/signup/check',json={'link':one['token']}).status_code==404
    events=admin.get(API+'/events').json();assert next(e for e in events if e['event']=='register' and e['success'])['method']=='password'


def test_nobody_can_ask_for_more_than_a_member(db,admin):
    allow(admin,mode='open')
    for extra in ({'role':'admin'},{'disabled_scopes':[]},{'must_change':False},{'id':'x'}):assert browser().post(API+'/register',json={'username':'mei','password':PW,**extra}).status_code==422
    r=TestClient(app).post(API+'/register',json={'username':'mei','password':PW});assert r.status_code==403 and 'X-Requested-With' in r.json()['detail']
    for bad in ('短','x'):assert browser().post(API+'/register',json={'username':bad,'password':PW}).status_code==422
    assert browser().post(API+'/register',json={'username':'mei','password':'mei-mei-mei-1'}).status_code==422
    register('mei')


def test_without_an_administrator_nobody_registers(db,admin):
    allow(admin,mode='open',tailscale_login=True,tailscale_signup=True);db.expire_all();owner=db.get(User,'owner');owner.active=False;db.commit()
    assert '還沒有系統管理員' in register('mei',403);r=browser(**tail()).post(API+'/tailscale',json={});assert r.status_code==403 and '還沒有系統管理員' in r.json()['detail']
    db.expire_all();assert db.scalar(select(func.count()).select_from(User))==1 and browser(**tail()).get(API+'/status').json()['tailscale']['state']=='unlinked'


def test_an_empty_site_makes_no_administrator_through_registration(db):
    db.query(User).delete();S.save(db,S.SignupSettings(mode='open'));db.commit()
    register('mei',403);assert db.scalar(select(func.count()).select_from(User))==0


def test_probing_names_and_links_is_limited(db,admin,monkeypatch):
    monkeypatch.setattr(S,'TRIES_PER_HOUR',4);allow(admin,mode='open');make_user(db,'anna')
    c=browser(**{'X-Real-IP':'203.0.113.9'});said=c.post(API+'/register',json={'username':'anna','password':PW});reserved=c.post(API+'/register',json={'username':'admin','password':PW})
    assert said.status_code==reserved.status_code==409 and said.json()==reserved.json() and '已存在' not in said.text
    allow(admin,mode='link');assert [c.post(API+'/signup/check',json={'link':'reg_x'}).status_code for _ in range(3)]==[404,404,429]
    assert c.post(API+'/register',json={'username':'mei','password':PW}).status_code==429
    register('mei',c=browser(**{'X-Real-IP':'203.0.113.10'}),link=new_link(admin)['token'])   # others are not affected


def test_the_number_of_accounts_is_limited(db,admin):
    allow(admin,mode='open',max_accounts=2);register('mei');assert '上限' in register('jun',403)
    admin.post(API+'/users',json={'username':'jun','password':PW});assert db.scalar(select(func.count()).select_from(User))==3   # an administrator still can


def test_a_household_invitation_is_enough_for_one_account(db,admin):
    allow(admin,mode='link');home=admin.post('/api/v1/spaces',json={'name':'我們家'}).json()['id']
    token=admin.post(f'/api/v1/spaces/{home}/invites',json={'role':'contributor'}).json()['token']
    assert browser().post(API+'/signup/check',json={'invite':token}).json()['how']=='invite'
    mei=register('mei',invite=token);register('mei2',403,invite=token)
    assert mei.post('/api/v1/spaces/invites/accept',json={'token':token}).json()['name']=='我們家'
    old=admin.post(f'/api/v1/spaces/{home}/invites',json={'role':'viewer'}).json();db.get(SpaceInvite,old['id']).expires_at=now()-timedelta(seconds=1);db.commit();register('jun',403,invite=old['token'])


def test_administrators_are_told(db,admin,monkeypatch):
    allow(admin,mode='link');mei=register('mei',link=new_link(admin,note='家人')['token'],display_name='小美')
    job=db.scalar(select(Job).where(Job.kind=='signup_notice'));assert job.queue=='ledger'
    assert all(x['kind']!='signup_notice' for x in mei.get('/api/v1/jobs').json())
    said=[];monkeypatch.setattr('app.telegram_setup.alert_recipients',lambda db:[('owner',{'token':'t','chat_id':'1'})]);monkeypatch.setattr('app.telegram.send_text',lambda c,t:said.append(t) or {'message_id':1})
    from app.modules.jobs import handle
    assert handle(db,job)=={'status':'sent','sent':1} and '小美（mei）' in said[0] and '註冊連結「家人」' in said[0] and '共 2 個帳號' in said[0]

# ---------- Tailscale ----------


def test_forged_headers_do_nothing_while_the_feature_is_off(db,admin):
    make_user(db,'wulin');db.add(UserIdentity(user_id=db.scalar(select(User.id).where(User.username=='wulin')),provider='tailscale',subject='wulin@example.com'));db.commit()
    assert browser(**tail()).get(API+'/status').json()['tailscale'] is None
    assert browser(**tail()).post(API+'/tailscale',json={}).status_code==403 and browser().get(API+'/tailscale/enabled').headers['x-tailscale-login']=='off'
    allow(admin,tailscale_login=True);assert browser().get(API+'/tailscale/enabled').headers['x-tailscale-login']=='on'
    # On: only through the proxy on this machine, from an address of a tailnet, and never from the public internet.
    for headers in (tail(ip='203.0.113.9'),tail(**{'X-Real-IP':'203.0.113.9'}),tail(**{'Tailscale-Funnel-Request':'?1'}),tail(login='wulin@example.com, owner@example.com'),tail(login=''),tail(login='=?utf-8?q?=FF?=')):
        assert browser(**headers).get(API+'/status').json()['tailscale'] is None and browser(**headers).post(API+'/tailscale',json={}).status_code==403,headers
    # The header signs nobody in by itself, not even where it is known.
    assert browser(**tail()).get(API+'/me').status_code==401 and browser(**tail()).get('/api/v1/ledger/accounts').status_code==401
    c=TestClient(app,headers={k:v for k,v in tail().items() if k!='X-Requested-With'});assert c.post(API+'/tailscale',json={}).status_code==403   # another website cannot press the button
    assert browser(**tail(login='WULIN@Example.com')).post(API+'/tailscale',json={}).json()['user']['username']=='wulin'


def test_first_visit_makes_a_member_only_when_that_is_allowed(db,admin):
    allow(admin,tailscale_login=True);c=browser(**tail(login='Mei.Lin@example.com',name='=?utf-8?q?=E6=9E=97=E7=BE=8E?='))
    assert c.get(API+'/status').json()['tailscale']=={'login':'mei.lin@example.com','name':'林美','state':'unlinked'}
    r=c.post(API+'/tailscale',json={});assert r.status_code==403 and '綁定' in r.json()['detail'] and reasons(db,'login')[-1]=='not_linked'
    allow(admin,mode='link');assert c.get(API+'/status').json()['tailscale']['state']=='needs_link' and c.post(API+'/tailscale',json={}).status_code==403
    assert c.post(API+'/tailscale',json={'link':new_link(admin)['token']}).json()['user']['username']=='mei.lin'
    allow(admin,mode='closed',tailscale_signup=True);b=browser(**tail(login='mei.lin@other.example'));assert b.get(API+'/status').json()['tailscale']['state']=='new'
    me=b.post(API+'/tailscale',json={'remember':True}).json()['user'];assert (me['username'],me['role'],me['has_password'],me['display_name'])==('mei.lin-2','member',False,'Wu')
    row=db.scalar(select(UserIdentity).where(UserIdentity.user_id==me['id']));assert (row.subject,row.email,row.email_verified)==('mei.lin@other.example','mei.lin@other.example',False) and row.last_used_at
    for odd,name in (('=?utf-8?q?=E7=8E=8B=E5=B0=8F=E6=98=8E@example.com?=','user'),('x@github','user-x'),('admin@example.com','admin-2')):assert browser(**tail(login=odd,ip='100.64.7.7')).post(API+'/tailscale',json={}).json()['user']['username']==name
    # Not a password anywhere: neither guessing nor the stored value gets in.
    for guess in ('!','x'):assert browser().post(API+'/login',json={'username':'mei.lin','password':guess}).status_code==401
    assert reasons(db,'login')[-1]=='no_password' and next(e for e in admin.get(API+'/events').json() if e['event']=='login' and e['success'] and e['username']=='mei.lin')['method']=='tailscale'


def test_the_same_address_is_not_the_same_person(db,admin):
    make_user(db,'wulin');allow(admin,tailscale_login=True,tailscale_signup=True);c=browser(**tail(login='wulin@example.com'))
    assert c.post(API+'/tailscale',json={}).json()['user']['username']=='wulin-2'


def test_pressing_twice_makes_one_account(db,admin):
    allow(admin,tailscale_login=True,tailscale_signup=True);who=S.Caller('wulin@example.com','Wu');first=S.register(db,'','',identity=who);assert S.register(db,'','',identity=who).id==first.id
    db.commit();assert db.scalar(select(func.count()).select_from(User))==2 and db.scalar(select(func.count()).select_from(UserIdentity))==1


def test_signing_out_and_disabling_still_work(db,admin):
    allow(admin,tailscale_login=True,tailscale_signup=True);c=browser(**tail());me=c.post(API+'/tailscale',json={}).json()['user'];assert c.get(API+'/me').status_code==200
    assert c.post(API+'/logout').status_code==200 and c.get(API+'/me').status_code==401
    seen=c.get(API+'/status').json();assert not seen['authenticated'] and seen['tailscale']['state']=='ready'   # offered, not done
    c.post(API+'/tailscale',json={});admin.patch(API+'/users/'+me['id'],json={'active':False})
    assert c.get(API+'/me').status_code==401 and c.get(API+'/status').json()['tailscale']['state']=='blocked'
    r=c.post(API+'/tailscale',json={});assert r.status_code==403 and '停用' in r.json()['detail']
    admin.patch(API+'/users/'+me['id'],json={'active':True});assert c.post(API+'/tailscale',json={}).status_code==200
    allow(admin,tailscale_login=False);assert c.get(API+'/me').status_code==200 and c.post(API+'/tailscale',json={}).status_code==403   # the session goes on, the button is gone
    assert admin.get(API+'/signup').json()['only_tailscale']==1


def test_linking_and_unlinking(db,admin):
    make_user(db,'anna');allow(admin,tailscale_login=True);c=login('anna',c=browser(**tail(login='anna@example.com')))
    assert c.get(API+'/me/identities').json()=={'has_password':True,'items':[],'enabled':True,'here':{'login':'anna@example.com','name':'Wu','taken':False}}
    assert c.post(API+'/me/identities',json={}).status_code==400 and c.post(API+'/me/identities',json={'password':'wrong'}).status_code==400
    row=c.post(API+'/me/identities',json={'password':PW}).json()['items'][0];assert row['subject']=='anna@example.com'
    assert c.post(API+'/me/identities',json={'password':PW}).status_code==409
    other=browser(**tail(login='anna@example.com'));assert other.post(API+'/tailscale',json={}).json()['user']['username']=='anna'
    make_user(db,'bert');b=login('bert',c=browser(**tail(login='anna@example.com')));assert '另一個帳號' in b.post(API+'/me/identities',json={'password':PW}).json()['detail']
    assert b.delete(API+'/me/identities/'+row['id']).status_code==404
    plain=login('bert');assert '沒有收到' in plain.post(API+'/me/identities',json={'password':PW}).json()['detail']
    assert c.delete(API+'/me/identities/'+row['id']).json()['items']==[] and other.post(API+'/tailscale',json={}).status_code==403
    assert [e['event'] for e in c.get(API+'/me/events').json()][:2]==['login','identity_removed'] or 'identity_removed' in [e['event'] for e in c.get(API+'/me/events').json()]


def test_the_last_way_in_cannot_be_removed(db,admin):
    allow(admin,tailscale_login=True,tailscale_signup=True);c=browser(**tail());me=c.post(API+'/tailscale',json={}).json()['user'];iid=c.get(API+'/me/identities').json()['items'][0]['id']
    r=c.delete(API+'/me/identities/'+iid);assert r.status_code==422 and '唯一' in r.json()['detail']
    # A first password needs the person, not only the open browser.
    stolen=browser();stolen.cookies=c.cookies;assert stolen.post(API+'/me/password',json={'new_password':'Another-pass-77'}).status_code==400
    stolen=browser(**tail(login='eve@example.com'));stolen.cookies=c.cookies;assert stolen.post(API+'/me/password',json={'new_password':'Another-pass-77'}).status_code==400
    assert c.post(API+'/me/password',json={'new_password':'Another-pass-77'}).status_code==200 and c.delete(API+'/me/identities/'+iid).status_code==200
    login(me['username'],'Another-pass-77')


def test_administrators_use_a_password(db,admin):
    allow(admin,tailscale_login=True,tailscale_signup=True);boss=login(*OWNER_LOGIN,c=browser(**tail(login='boss@example.com')))
    assert boss.post(API+'/me/identities',json={'password':OWNER_LOGIN[1]}).status_code==403 and boss.get(API+'/me/identities').json()['enabled'] is False
    c=browser(**tail());me=c.post(API+'/tailscale',json={}).json()['user'];r=admin.patch(API+'/users/'+me['id'],json={'role':'admin'});assert r.status_code==422 and '密碼' in r.json()['detail']
    c.post(API+'/me/password',json={'new_password':'Another-pass-77'});assert admin.patch(API+'/users/'+me['id'],json={'role':'admin'}).status_code==200
    db.expire_all();assert not db.scalar(select(UserIdentity)) and c.get(API+'/me').status_code==401 and 'identity_removed' in [e['event'] for e in admin.get(API+'/events').json()]
    db.add(UserIdentity(user_id=me['id'],provider='tailscale',subject='wulin@example.com'));db.commit()   # even if one were there
    r=c.post(API+'/tailscale',json={});assert r.status_code==403 and '密碼' in r.json()['detail'] and c.get(API+'/status').json()['tailscale']['state']=='blocked'


def test_only_administrators_change_the_rules(db,admin):
    allow(admin,mode='open');mei=register('mei')
    for method,path,body in (('get','/signup',None),('put','/signup',{'mode':'open'}),('post','/signup/links',{}),('delete','/signup/links/x',None)):assert mei.request(method,API+path,json=body).status_code==403
    assert admin.put(API+'/signup',json={'mode':'open','disabled_scopes':['admin']}).status_code==422
    assert admin.put(API+'/signup',json={'mode':'link','tailscale_login':False,'tailscale_signup':True}).json()['tailscale_signup'] is False
    here=login(*OWNER_LOGIN,c=browser(**{'X-Real-IP':'10.200.0.7','X-Forwarded-For':'203.0.113.5, 10.200.0.7'})).get(API+'/signup').json()['connection']
    assert here=={'ip':'10.200.0.7','proxy':'','tailnet':False,'login':'','untrusted_proxy':'10.200.0.7'}
    allow(admin,tailscale_login=True);boss=login(*OWNER_LOGIN,c=browser(**tail(login='boss@example.com')));assert boss.get(API+'/signup').json()['connection']=={'ip':'100.101.102.103','proxy':'127.0.0.1','tailnet':True,'login':'boss@example.com','untrusted_proxy':''}

# ---------- leaving ----------


def test_deleting_ones_own_account(db,admin):
    make_user(db,'mei');make_user(db,'jun');mei=login('mei');jun=login('jun')
    own=mei.post('/api/v1/spaces',json={'name':'只有我'}).json()['id'];home=mei.post('/api/v1/spaces',json={'name':'我們家'}).json()['id']
    token=mei.post(f'/api/v1/spaces/{home}/invites',json={'role':'editor'}).json()['token'];jun.post('/api/v1/spaces/invites/accept',json={'token':token})
    mei.post('/api/v1/ledger/transactions',json={'amount':'50','merchant':'早餐店','occurred_at':now().isoformat()})
    seen=mei.get(API+'/me/deletion').json();assert seen['transactions']==1 and seen['households_deleted']==['只有我'] and [x['name'] for x in seen['households_left']]==['我們家'] and '我們家' in seen['blocked'][0]
    body={'confirm':'mei','password':PW};r=mei.post(API+'/me/delete',json=body);assert r.status_code==422 and '我們家' in r.json()['detail']
    uid=db.scalar(select(User.id).where(User.username=='jun'));assert mei.patch(f'/api/v1/spaces/{home}/members/{uid}',json={'role':'owner'}).status_code==200
    assert mei.post(API+'/me/delete',json={**body,'confirm':'jun'}).status_code==422 and mei.post(API+'/me/delete',json={**body,'password':'nope'}).status_code==400
    assert mei.post(API+'/me/delete',json=body).json()=={'deleted':True} and mei.get(API+'/me').status_code==401
    assert browser().post(API+'/login',json={'username':'mei','password':PW}).status_code==401
    assert [s['name'] for s in jun.get('/api/v1/spaces').json()]==['個人','我們家'] and jun.get(f'/api/v1/spaces/{own}/events').status_code==404
    assert '唯一的系統管理員' in admin.get(API+'/me/deletion').json()['blocked'][0] and admin.post(API+'/me/delete',json={'confirm':'owner','password':OWNER_LOGIN[1]}).status_code==422
    assert next(e for e in admin.get(API+'/events').json() if e['event']=='user_deleted')['username']=='mei'


def test_deleting_an_account_without_a_password(db,admin):
    allow(admin,tailscale_login=True,tailscale_signup=True);c=browser(**tail());name=c.post(API+'/tailscale',json={}).json()['user']['username']
    elsewhere=browser();elsewhere.cookies=c.cookies;assert elsewhere.post(API+'/me/delete',json={'confirm':name}).status_code==400
    assert c.post(API+'/me/delete',json={'confirm':name}).status_code==200;db.expire_all()
    assert not db.scalar(select(UserIdentity)) and db.scalar(select(func.count()).select_from(User))==1
    assert not db.scalars(select(UserSession).where(UserSession.user_id!='owner')).all()


def test_passwords_inside_an_open_session_cannot_be_guessed(db,monkeypatch):
    monkeypatch.setattr(S,'CONFIRM_FAILURES',2);make_user(db,'mei');c=login('mei');body={'current_password':'guess','new_password':'Another-pass-77'}
    assert [c.post(API+'/me/password',json=body).status_code for _ in range(3)]==[400,400,429]
