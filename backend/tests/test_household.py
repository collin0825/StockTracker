"""Sharing a ledger with a household: invitations, roles, single accounts, and what stays private."""
from datetime import timedelta
from decimal import Decimal
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select,update
from app.main import app
from app.db import now
from app.core import auth as A,policy,spaces
from app.core.models import Space,SpaceEvent,SpaceInvite,SpaceMember,User
from app.models import Instrument,Job
from app.modules.jobs import budget_alert,handle,snapshot_all
from app.modules.ledger.models import AccountGrant,AccountOwner,Category,LedgerAccount,LedgerTransaction,WebhookKey
from app.modules.wealth import queries
from app.modules.wealth.models import AdvisorQuestion,Holding,NetWorthSnapshot
from test_auth import H,make_user,signed_in as login
from test_policy import OWNER_LOGIN,bearer

pytestmark=pytest.mark.real_auth
L,W,S='/api/v1/ledger/','/api/v1/wealth/','/api/v1/spaces'


class Person:
    """A signed-in person; `at` is the household the request is about."""
    def __init__(self,client):self.c=client;self.id=client.get('/api/v1/auth/me').json()['id'];self.home=None

    def ask(self,method,path,body=None,own=False,**params):
        if self.home and not own and path.startswith((L,W)):params['space']=self.home
        return self.c.request(method,path,json=body,params=params or None,headers=H)

    def get(self,path,own=False,**params):r=self.ask('GET',path,own=own,**params);assert r.status_code==200,r.text;return r.json()

    def do(self,method,path,body=None,own=False,expect=(200,201),**params):
        r=self.ask(method,path,body,own,**params);assert r.status_code in ((expect,) if isinstance(expect,int) else expect),(r.status_code,r.text);return r.json()

    def spend(self,amount,merchant,own=False,**more):return self.do('POST',L+'transactions',{'amount':str(amount),'merchant':merchant,'occurred_at':now().isoformat(),**more},own=own)


@pytest.fixture
def family(db):
    """An owner who made the household, and people who joined with a link."""
    make_user(db,'olga');olga=Person(login('olga'));olga.home=olga.do('POST',S,{'name':'我們家'})['id'];people={'olga':olga}
    for name,role in (('eddy','editor'),('cody','contributor'),('vera','viewer')):
        make_user(db,name);people[name]=who=Person(login(name));link=olga.do('POST',f'{S}/{olga.home}/invites',{'role':role})
        assert who.do('POST',S+'/invites/accept',{'token':link['token']})['role']==role;who.home=olga.home
    return people


def test_an_invitation_works_once_and_every_refusal_looks_the_same(db):
    make_user(db,'olga');olga=Person(login('olga'));home=olga.do('POST',S,{'name':' 我們家 '});assert home['name']=='我們家' and home['role']=='owner'
    assert olga.get(L+'categories',space=home['id']);invites=f'{S}/{home["id"]}/invites'
    make_user(db,'cody');make_user(db,'late');cody=Person(login('cody'));late=Person(login('late'))
    link=olga.do('POST',invites,{'role':'contributor'});assert link['token'].startswith('join_') and [x.get('token') for x in olga.get(invites)]==[None]
    assert not db.scalar(select(SpaceInvite.id).where(SpaceInvite.token_hash==link['token']))  # only a hash is kept
    seen=cody.do('POST',S+'/invites/preview',{'token':link['token']});assert (seen['name'],seen['role'],seen['invited_by'],seen['member'])==('我們家','contributor','olga',False)
    assert len(cody.get(S))==1  # looking is not joining
    assert olga.do('POST',S+'/invites/accept',{'token':link['token']},expect=422)['detail']=='你已經是「我們家」的成員'
    cody.do('POST',S+'/invites/accept',{'token':link['token']});assert [x['name'] for x in cody.get(S)]==['個人','我們家']
    expired,revoked=(olga.do('POST',invites,{'role':'owner'}) for _ in range(2));olga.do('DELETE',f'{invites}/{revoked["id"]}')
    db.get(SpaceInvite,expired['id']).expires_at=now()-timedelta(seconds=1);db.commit()
    for raw in (link['token'],expired['token'],revoked['token'],'join_guess'):
        for step in ('preview','accept'):assert late.do('POST',f'{S}/invites/{step}',{'token':raw},expect=404)['detail']==spaces.INVITE_REFUSED
    assert olga.get(invites)==[] and len(late.get(S))==1
    for _ in range(A.IP_MAX_FAILURES-8):late.do('POST',S+'/invites/preview',{'token':'join_x'},expect=404)
    waiting=olga.do('POST',invites,{'role':'viewer'});late.do('POST',S+'/invites/accept',{'token':waiting['token']},expect=429)


def test_outsiders_administrators_and_tokens_cannot_reach_a_household(db,family):
    home=family['olga'].home;make_user(db,'stranger');outsiders=[Person(login('stranger')),Person(login(*OWNER_LOGIN))];cody=family['cody']
    calls=[('GET','/events',None),('GET','/invites',None),('POST','/invites',{'role':'owner'}),('PATCH','',{'name':'x'}),('DELETE','?confirm=我們家',None),
           ('PATCH','/members/'+cody.id,{'role':'owner'}),('DELETE','/members/'+cody.id,None),('DELETE','/invites/x',None)]
    for method,path,body in calls:
        for who in outsiders:assert who.do(method,f'{S}/{home}{path}',body,expect=404)['detail']==spaces.NOT_FOUND
        for name in ('eddy','cody','vera'):
            if path!='/events':family[name].do(method,f'{S}/{home}{path}'.replace(cody.id,family['olga'].id),body,expect=403)
    assert all(home not in x.c.get(S).text for x in outsiders)
    _,api=bearer(family['olga'].c,scopes=['ledger:write'],space_ids=[home])   # even a token for this household cannot let people in
    for method,path in (('POST',S),('GET',f'{S}/{home}/events'),('POST',f'{S}/{home}/invites')):assert api.request(method,path,json={'role':'owner'}).status_code==403
    row=outsiders[1].get('/api/v1/auth/users');mine=next(x for x in row if x['username']=='olga');assert mine['households']==1 and '我們家' not in str(row)


def test_there_is_always_an_owner(db,family):
    olga,eddy=family['olga'],family['eddy'];members=f'{S}/{olga.home}/members/'
    for call in (('DELETE',members+olga.id,None),('PATCH',members+olga.id,{'role':'viewer'})):assert '擁有者' in olga.do(*call,expect=422)['detail']
    olga.do('PATCH',members+eddy.id,{'role':'owner'});assert olga.do('PATCH',members+olga.id,{'role':'viewer'})['role']=='viewer'
    olga.do('PATCH',members+olga.id,{'role':'owner'},expect=403);olga.do('POST',L+'transactions',{'amount':'10','merchant':'x','occurred_at':now().isoformat()},expect=403)
    # The last owner's account cannot be deleted either; an administrator reads why, without the name.
    admin=Person(login(*OWNER_LOGIN));refused=admin.do('DELETE','/api/v1/auth/users/'+eddy.id,expect=422,confirm='eddy');assert '唯一擁有者' in refused['detail'] and '我們家' not in refused['detail']
    eddy.do('PATCH',members+olga.id,{'role':'owner'});eddy.do('DELETE',members+eddy.id);eddy.do('GET',L+'accounts',expect=404)
    names={x['display_name']:x['left'] for x in olga.get(S)[1]['members']};assert names=={'olga':False,'eddy':True,'cody':False,'vera':False}
    assert [x['summary'] for x in olga.get(f'{S}/{olga.home}/events',limit=1)]==['eddy 離開了']


def test_contributors_change_only_what_they_recorded(db,family):
    olga,eddy,cody,vera=(family[n] for n in ('olga','eddy','cody','vera'));theirs=eddy.spend(300,'家樂福');mine=cody.spend(80,'早餐店')
    assert (theirs['created_by'],mine['created_by'])==(eddy.id,cody.id)
    flags=lambda who:{x['merchant_raw']:x['editable'] for x in who.get(L+'transactions')}
    assert flags(cody)=={'家樂福':False,'早餐店':True} and flags(eddy)=={'家樂福':True,'早餐店':True} and flags(vera)=={'家樂福':False,'早餐店':False}
    food=next(c['id'] for c in cody.get(L+'categories') if c['name']=='外食');change={'category_id':food,'version':1}
    for call in (('PATCH','transactions/'+theirs['id'],change),('POST',f'transactions/{theirs["id"]}/classify',None)):assert '其他人記的' in cody.do(call[0],L+call[1],call[2],expect=403)['detail']
    cody.do('DELETE',L+'transactions/'+theirs['id'],expect=403,version=1)
    # "The same shop" reaches only the rows this person may change.
    other=eddy.spend(90,'早餐店');again=cody.spend(95,'早餐店');assert cody.do('PATCH',L+'transactions/'+mine['id'],change)['learning']['also_updated']==1
    assert {x['id']:x['category_id'] for x in eddy.get(L+'transactions')}=={theirs['id']:None,mine['id']:food,other['id']:None,again['id']:food}
    cody.do('PUT',L+'categories/'+food,{'name':'外食','version':1},expect=403);vera.do('POST',L+'transactions',{'amount':'1','merchant':'x','occurred_at':now().isoformat()},expect=403)
    assert cody.do('DELETE',L+'transactions/'+mine['id'],version=2)['deleted'] and eddy.do('DELETE',L+'transactions/'+again['id'],version=2)['deleted']
    log=[(x['actor'],x['summary']) for x in vera.get(f'{S}/{vera.home}/events',limit=8)];assert ('cody','刪除 早餐店 NT$80') in log and ('eddy','刪除 早餐店 NT$95') in log and ('cody','早餐店 NT$80：分類 未分類 → 餐飲／外食') in log


def test_nobody_overwrites_a_newer_change(db,family):
    olga,eddy=family['olga'],family['eddy'];tx=olga.spend(100,'房東');path=L+'transactions/'+tx['id'];assert tx['version']==1
    assert '版本' in eddy.do('PATCH',path,{'note':'九月'},expect=422)['detail'] and eddy.do('PATCH',path,{'note':'九月','version':1})['version']==2
    stale=olga.do('PATCH',path,{'note':'十月','version':1},expect=409)['detail'];assert stale['code']=='conflict' and stale['current']['note']=='九月' and stale['current']['version']==2
    olga.do('DELETE',path,expect=409,version=1);assert olga.do('PATCH',path,{'note':'十月','version':2})['note']=='十月'
    a=olga.do('POST',L+'accounts',{'name':'共同戶','kind':'bank'});c=olga.get(L+'categories')[0]
    for path,body in ((f'accounts/{a["id"]}',{'name':'共同戶2','kind':'bank'}),(f'categories/{c["id"]}',{'name':'吃','kind':c['kind']})):
        eddy.do('PUT',L+path,body,expect=422);assert eddy.do('PUT',L+path,{**body,'version':1})['version']==2 and olga.do('PUT',L+path,{**body,'version':1},expect=409)
    # Alone in a personal ledger, nothing asks for a version.
    own=olga.spend(5,'糖果',own=True);assert olga.do('PATCH',L+'transactions/'+own['id'],{'note':'a'},own=True)['note']=='a';olga.do('PATCH',L+'transactions/'+own['id'],{'note':'b','version':1},own=True,expect=409)


def test_showing_a_personal_account_to_the_household(db,family):
    olga,eddy,cody=family['olga'],family['eddy'],family['cody'];make_user(db,'stranger')
    bank=eddy.do('POST',L+'accounts',{'name':'薪轉戶','kind':'bank','opening_balance':'50000','card_aliases':['末四碼 1234']},own=True);aid=bank['id'];secret=eddy.spend(700,'禮物店',own=True,account_id=aid)
    grant=lambda level,expect=200,who=eddy,own=True,**more:who.do('PUT',f'{L}accounts/{aid}/grants',{'kind':'space','id':eddy.home,'level':level,**more},own=own,expect=expect)
    seen=lambda who:next((x for x in who.get(L+'accounts') if x['id']==aid),None)
    assert seen(olga) is None and olga.get(W+'overview')['net_worth']==0
    grant('balance');x=seen(cody);assert (x['balance'],x['access'],x['shared_by_name'])==(49300,'balance','eddy') and not {'card_aliases','opening_balance','grants'}&set(x)
    assert '1234' not in str(cody.get(L+'accounts'))
    olga.do('GET',L+'transactions',expect=404,account_id=aid);assert '禮物店' not in str(olga.get(L+'transactions'))+str(olga.get(L+'summary'))+str(olga.get(f'{S}/{olga.home}/events'))
    grant('read');rows=olga.get(L+'transactions',account_id=aid);assert [(r['merchant_raw'],r['editable']) for r in rows]==[('禮物店',False)]
    # Looking only: even the household's owner changes nothing, and its spending is not the household's.
    for method,path,body in (('PATCH','transactions/'+secret['id'],{'note':'x','version':1}),('DELETE','transactions/'+secret['id'],None),('PUT','accounts/'+aid,{'name':'x','kind':'bank','version':1}),('PUT',f'accounts/{aid}/my-share',{'percent':100}),('PUT',f'accounts/{aid}/grants',{'kind':'user','id':cody.id,'level':'none'})):
        olga.do(method,L+path,body,expect=404)
    olga.do('POST',L+'transactions',{'amount':'1','merchant':'x','occurred_at':now().isoformat(),'account_id':aid},expect=422)
    assert olga.get(L+'transactions')==[] and olga.get(L+'summary')['by_category']==[]
    assert olga.get(W+'overview')['net_worth']==49300 and eddy.get(W+'overview',own=True)['net_worth']==49300
    # Only one's own accounts, only to one's own household, and never for changing.
    grant('full',422);make=Person(login('stranger'));make.do('PUT',f'{L}accounts/{aid}/grants',{'kind':'space','id':eddy.home,'level':'read'},expect=404)
    other=make.do('POST',S,{'name':'別人家'})['id'];grant('read',422,id=other)
    assert eddy.get(L+'accounts',own=True)[0]['grants']==[{'kind':'space','id':eddy.home,'level':'read'}]
    assert [x['summary'] for x in cody.get(f'{S}/{cody.home}/events',limit=2)]==['eddy 分享帳戶「薪轉戶」（可以看交易）','eddy 分享帳戶「薪轉戶」（只看餘額）']
    grant('none');assert seen(olga) is None;grant('read');assert seen(olga)
    eddy.do('DELETE',f'{S}/{eddy.home}/members/{eddy.id}');assert seen(olga) is None and not db.scalar(select(AccountGrant.account_id))


def test_showing_a_member_less_of_one_account(db,family):
    olga,eddy,cody=family['olga'],family['eddy'],family['cody'];aid=olga.do('POST',L+'accounts',{'name':'驚喜基金','kind':'bank','opening_balance':'9000','card_aliases':['祕密卡']})['id'];shared=olga.do('POST',L+'accounts',{'name':'生活費','kind':'bank','opening_balance':'1000'})['id']
    food=next(c for c in olga.get(L+'categories') if c['name']=='外食');olga.do('PUT',L+'categories/'+food['id'],{'name':'外食','parent_id':food['parent_id'],'monthly_budget':'1000','version':1})
    hidden=olga.spend(600,'求婚餐廳',account_id=aid,category_id=food['id']);plain=olga.spend(50,'麵店',account_id=shared,category_id=food['id'])
    moved=olga.spend(70,'搬錢',account_id=shared,counter_account_id=aid,direction='transfer')
    db.add(Instrument(id='i1',code='0050',name='台灣50',market='TWSE'));db.add(Holding(space_id=olga.home,instrument_id='i1',account_id=aid,quantity=10,avg_cost=Decimal(1)));db.commit()
    db.add(LedgerTransaction(space_id=olga.home,account_id=aid,occurred_at=now(),amount=5,direction='expense',merchant_raw='珠寶',merchant_norm='珠寶',source='manual',status='needs_review',dedupe_hash='h',created_by=olga.id));db.commit()
    limit=lambda level,who=cody,expect=200:olga.do('PUT',f'{L}accounts/{aid}/grants',{'kind':'user','id':who.id,'level':level},expect=expect)
    everything=lambda who:' '.join(str(who.get(x)) for x in (L+'accounts',L+'transactions',L+'review',L+'summary',L+'imports',L+'memory',W+'overview',W+'holdings',f'{S}/{who.home}/events'))
    for word in ('驚喜基金','求婚餐廳','珠寶','搬錢','0050'):assert word in everything(cody),word
    snapshot_all(db);db.commit()
    limit('balance');text=everything(cody);assert '驚喜基金' in text and '祕密卡' not in text and not any(w in text for w in ('求婚餐廳','珠寶','搬錢','0050'))
    totals=cody.get(L+'summary');budget=next(b for b in totals['budgets'] if b['category_id']==food['id']);assert totals['hidden']=={'amount':605.0,'count':2} and budget['spent']==50 and totals['counts']=={'classified':1}
    assert eddy.get(L+'summary')['hidden'] is None and cody.get(W+'overview')['month']['hidden']==totals['hidden']
    for method,path,body in (('PATCH','transactions/'+hidden['id'],{'note':'x','version':1}),('DELETE','transactions/'+moved['id'],None),('GET','transactions',None)):
        r=cody.ask(method,L+path,body,**({'account_id':aid} if method=='GET' else {}));assert r.status_code==404 or r.json()==[],r.text
    cody.do('POST',L+'transactions',{'amount':'1','merchant':'x','occurred_at':now().isoformat(),'account_id':aid},expect=422)
    same=cody.spend(600,'求婚餐廳');assert not same['duplicate'] and same['id']!=hidden['id']  # recording the same thing gives nothing away
    # An editor who may only read it cannot change it, although the role could.
    limit('read',eddy);assert '求婚餐廳' in everything(eddy) and next(x for x in eddy.get(L+'transactions') if x['id']==hidden['id'])['editable'] is False
    eddy.do('PATCH',L+'transactions/'+hidden['id'],{'note':'x','version':1},expect=403);eddy.do('PUT',L+'accounts/'+aid,{'name':'x','kind':'bank','version':1},expect=403)
    eddy.do('POST',L+'imports',{'account_id':aid,'csv_text':'日期,說明,金額\n2026-01-01,x,1\n'},expect=403)
    limit('none');text=everything(cody);assert '驚喜基金' not in text and aid not in text
    db.execute(update(NetWorthSnapshot).values(day=queries.today()-timedelta(days=1)));db.commit();worth=lambda who:[x['net_worth'] for x in who.get(W+'overview')['series']]
    assert worth(olga)==[9345,9345] and worth(cody)==[880,880]  # the past follows today's rules too: 1000-50-70
    limit('none',olga,422);limit('full');assert '求婚餐廳' in everything(cody) and not db.scalar(select(AccountGrant.account_id).where(AccountGrant.grantee_id==cody.id))
    cody.do('PUT',f'{L}accounts/{aid}/grants',{'kind':'user','id':eddy.id,'level':'none'},expect=403)
    assert 'grants' not in str(cody.get(L+'accounts'))


def test_my_part_of_a_household_account(db,family):
    olga,eddy=family['olga'],family['eddy'];aid=olga.do('POST',L+'accounts',{'name':'共同戶','kind':'bank','opening_balance':'10000'})['id'];path=f'{L}accounts/{aid}/my-share'
    own=lambda who:who.get(W+'overview',own=True)['net_worth'];assert own(olga)==own(eddy)==0
    olga.do('PUT',path,{'percent':60});assert own(olga)==6000 and '60%' in eddy.do('PUT',path,{'percent':50},expect=422)['detail'];eddy.do('PUT',path,{'percent':40});assert own(eddy)==4000
    assert eddy.get(L+'accounts')[0]['my_percent']==40 and olga.get(W+'overview')['net_worth']==10000
    part=next(x for x in eddy.get(W+'overview',own=True)['accounts'] if x['id']==aid);assert (part['access'],part['percent'],part['space_name'],part['balance'])==('share',40,'我們家',4000)
    olga.do('DELETE',f'{S}/{olga.home}/members/{eddy.id}');assert own(eddy)==0 and [x.user_id for x in db.scalars(select(AccountOwner))]==[olga.id]


def test_closing_and_deleting(db,family):
    olga,eddy=family['olga'],family['eddy'];home=f'{S}/{olga.home}';olga.spend(5,'x');kept=olga.spend(6,'mine',own=True)
    olga.do('DELETE',home,expect=422,confirm='我們家');olga.do('PATCH',home,{'archived':True});assert len(eddy.get(S))==1 and olga.get(S)[1]['archived'];olga.do('GET',L+'accounts',expect=404)
    olga.do('PATCH',home,{'archived':False});assert olga.get(L+'transactions');olga.do('PATCH',home,{'archived':True})
    olga.do('DELETE',home,expect=422,confirm='別的');assert olga.do('DELETE',home,confirm='我們家')['removed']['ledger.transactions']==1
    assert [x.id for x in db.scalars(select(LedgerTransaction))]==[kept['id']] and not db.get(Space,olga.home) and not db.scalar(select(SpaceMember.user_id).where(SpaceMember.space_id==olga.home)) and not db.scalar(select(SpaceEvent.id))


def test_deleting_an_account_keeps_what_it_recorded_for_the_others(db,family):
    olga,cody=family['olga'],family['cody'];tx=cody.spend(80,'早餐店');alone=cody.do('POST',S,{'name':'我一個人的'})['id']
    A.delete_user(db,db.get(User,cody.id));db.commit();db.expire_all()
    row=olga.get(L+'transactions')[0];assert row['id']==tx['id'] and row['created_by']==cody.id and {m['user_id']:m['display_name'] for m in olga.get(S)[1]['members']}[cody.id]=='cody'
    assert not db.get(Space,alone) and db.get(SpaceMember,(olga.home,cody.id)).left_at


def test_payments_go_to_the_ledger_chosen_for_the_phone(db,family):
    olga,cody,vera=family['olga'],family['cody'],family['vera'];aid=olga.do('POST',L+'accounts',{'name':'家用卡','kind':'credit_card'})['id'];keys=L+'webhook-keys'
    vera.do('POST',keys,{'name':'x','space_id':vera.home},own=True,expect=422);cody.do('POST',keys,{'name':'x','account_id':aid},own=True,expect=422)
    made=cody.do('POST',keys,{'name':'手機','space_id':cody.home,'account_id':aid},own=True);raw=next(v for v in made.values() if isinstance(v,str) and v.startswith(made.get('prefix','wos')) and len(v)>20)
    def pay(amount):
        r=TestClient(app).post('/api/v1/webhooks/apple-pay',json={'amount':str(amount),'merchant':'全家'},headers={'X-API-Key':raw});assert r.status_code==202,r.text
        db.expire_all();tx=db.scalar(select(LedgerTransaction).where(LedgerTransaction.amount==amount));return tx.space_id,tx.account_id,tx.created_by
    assert pay(11)==(cody.home,aid,cody.id)
    olga.do('PUT',f'{L}accounts/{aid}/grants',{'kind':'user','id':cody.id,'level':'balance'});assert pay(12)==(cody.home,None,cody.id)
    # No longer allowed to add: the payment is kept, in their own ledger.
    olga.do('PATCH',f'{S}/{olga.home}/members/{cody.id}',{'role':'viewer'});assert pay(13)==(cody.id,None,cody.id)
    olga.do('DELETE',f'{S}/{olga.home}/members/{cody.id}');assert pay(14)==(cody.id,None,cody.id) and db.scalar(select(WebhookKey.space_id)) is None


def test_background_work_respects_membership(db,family,monkeypatch):
    from app.modules.wealth import advisor
    olga,cody=family['olga'],family['cody'];aid=olga.do('POST',L+'accounts',{'name':'驚喜基金','kind':'bank'})['id'];food=next(c for c in olga.get(L+'categories') if c['name']=='外食')
    olga.do('PUT',L+'categories/'+food['id'],{'name':'外食','parent_id':food['parent_id'],'monthly_budget':'100','version':1});olga.spend(95,'求婚餐廳',account_id=aid,category_id=food['id'])
    assert [x.split('｜')[0] for x in budget_alert(db,cody.id)['alerts']]==['▸ 我們家・餐飲／外食']
    olga.do('PUT',f'{L}accounts/{aid}/grants',{'kind':'user','id':cody.id,'level':'none'});assert budget_alert(db,cody.id)=={'status':'no_alert'} and budget_alert(db,olga.id)['alerts']
    seen=[];monkeypatch.setattr(advisor,'ask',lambda db,question,route,*,view,user_id:(seen.append((view.space_id,view.unseen,user_id)),{'plan':{},'results':[],'answer':'ok'})[1])
    def question():
        q=AdvisorQuestion(user_id=cody.id,space_id=cody.home,question='花多少');db.add(q);db.flush();job=Job(kind='wealth_ask',queue='ledger',payload={'question_id':q.id,'user_id':cody.id});db.add(job);db.commit();return handle(db,job),q
    assert question()[0]['status']=='answered' and seen==[(cody.home,frozenset({aid}),cody.id)]
    olga.do('DELETE',f'{S}/{olga.home}/members/{cody.id}');out,q=question();assert out['status']=='failed' and len(seen)==1 and not q.answer


def test_tokens_and_mcp_reach_only_chosen_households(db,family,monkeypatch):
    from app import mcp_server
    monkeypatch.setattr(mcp_server.mcp,'_session_manager',None)
    olga,cody=family['olga'],family['cody'];make_user(db,'stranger');stranger=Person(login('stranger'));row=olga.spend(300,'家樂福');mine=cody.spend(80,'早餐店')
    assert stranger.do('POST','/api/v1/auth/me/tokens',{'name':'t','space_ids':[olga.home]},expect=422)
    narrow,_=bearer(cody.c,scopes=['ledger:write','wealth:read']);wide,_=bearer(cody.c,scopes=['ledger:write','wealth:read'],space_ids=[cody.home]);assert wide['space_ids']==[cody.home]
    with TestClient(mcp_server.http_app(),base_url='http://127.0.0.1') as mcp:
        def call(token,name,**args):
            r=mcp.post('/mcp',headers={'Authorization':'Bearer '+token['token'],'Accept':'application/json, text/event-stream','Content-Type':'application/json'},json={'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':name,'arguments':args}})
            out=r.json()['result'];return bool(out.get('isError')),' '.join(c['text'] for c in out['content'])
        assert '我們家' in call(wide,'spaces')[1] and '我們家' not in call(narrow,'spaces')[1]
        assert '家樂福' in call(wide,'list_transactions',space=cody.home)[1] and '家樂福' not in call(wide,'list_transactions')[1]
        for name in ('net_worth','net_worth_history','portfolio','spending_total','spending_breakdown','budget_status','list_transactions','review_queue','categories'):
            assert not call(wide,name,space=cody.home)[0],name;failed,text=call(narrow,name,space=cody.home);assert failed and '找不到這本帳' in text,name
        failed,text=call(wide,'set_category',transaction_id=row['id'],category='外食',space=cody.home);assert failed and '其他人記的' in text
        assert not call(wide,'set_category',transaction_id=mine['id'],category='外食',space=cody.home)[0] and cody.get(L+'transactions',status='classified')[0]['id']==mine['id']
        olga.do('PATCH',f'{S}/{olga.home}/members/{cody.id}',{'role':'viewer'});assert call(wide,'set_category',transaction_id=mine['id'],category='外食',space=cody.home)[0]


def test_roles_are_a_ladder():
    order=['viewer','contributor','editor','owner']
    for low,high in zip(order,order[1:]):assert policy.SPACE_ROLES[low]<policy.SPACE_ROLES[high]
    assert set(spaces.ROLE_NAMES)==set(policy.SPACE_ROLES)
