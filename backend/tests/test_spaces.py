"""Whose ledger a request works on: membership, roles, tokens, and that nothing changes for one person alone."""
from datetime import timedelta
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select,text
from app.main import app
from app.db import now
from app.core import auth as A,policy,spaces
from app.core.models import ApiToken,Space,SpaceMember,User
from app.modules.ledger.models import Category,LedgerAccount,LedgerTransaction
from app.modules.ledger.service import ingest,seed_ledger
from test_auth import H,make_user,signed_in as login
from test_policy import OWNER_LOGIN,bearer

real=pytest.mark.real_auth
ROLES=('owner','editor','contributor','viewer')


def handlers():
    """[(method, path, uses current_space)] of every ledger and wealth route, as the app really runs them."""
    found=set()
    def uses(dependant):return any(d.call is spaces.current_space or uses(d) for d in dependant.dependencies)
    def walk(routes):
        for r in routes:
            if getattr(r,'dependant',None) and getattr(r,'methods',None):found.update((m,r.path,uses(r.dependant)) for m in r.methods if m not in ('HEAD','OPTIONS'))
            elif getattr(r,'original_router',None):walk(r.original_router.routes)
    walk(app.routes);found={x for x in found if x[1].startswith(('/api/v1/ledger/','/api/v1/wealth/'))}
    documented={(m.upper(),path) for path,item in app.openapi()['paths'].items() for m in item if path.startswith(('/api/v1/ledger/','/api/v1/wealth/'))}
    assert documented=={x[:2] for x in found}  # nothing was missed
    return sorted(found)


def filled(path):return path.replace('{','x').replace('}','')


def test_every_ledger_route_says_what_it_needs_in_a_space():
    routes=handlers();assert len(routes)>35
    for method,path,uses_space in routes:
        named=policy._rule(method,filled(path))[3]
        assert named,f'say in core/policy.py what a member needs for {method} {path}'
        assert uses_space==(named!=policy.NO_SPACE),f'{method} {path}: the handler must use current_space exactly when the route is about a space'
    assert policy.capability('POST','/api/v1/ledger/something-new')=='own' and policy.capability('GET','/api/v1/instruments') is None
    assert [r for r in ROLES if 'own' in policy.SPACE_ROLES[r]]==['owner']
    # Reading never needs more than looking, writing always does.
    for method,path,uses_space in routes:
        if uses_space and not path.endswith(('/wealth/ask','/my-share')):assert (policy.capability(method,filled(path))=='view')==(method=='GET'),path


def household(db,**members):
    """A shared space with a ledger of its own; members by role."""
    space=Space(kind='household',name='我們家');db.add(space);db.flush();seed_ledger(db,space.id)
    for name,role in members.items():
        user=db.scalar(select(User).where(User.username==name)) or make_user(db,name)
        db.add(SpaceMember(space_id=space.id,user_id=user.id,role=role,display_name=name))
    db.commit();return space.id


@real
def test_who_may_do_what_on_every_route(db):
    home=household(db,olga='owner',eddy='editor',cody='contributor',vera='viewer',gone='owner')
    db.query(SpaceMember).filter_by(display_name='gone').update({'left_at':now()});db.commit()
    make_user(db,'stranger');people={n:login(n) for n in ('olga','eddy','cody','vera','gone','stranger')};admin=login(*OWNER_LOGIN)
    narrow=bearer(people['olga'],scopes=[s for s in policy.SCOPES if s!='admin'])[1]
    routes=[(m,p) for m,p,uses in handlers() if uses];assert len(routes)>20
    browser_only=[r for r in routes if policy.SESSION in policy.required(r[0],filled(r[1]))];assert sorted(browser_only)==[('PUT','/api/v1/ledger/accounts/{aid}/grants'),('PUT','/api/v1/ledger/accounts/{aid}/statement-password')]
    for method,path in routes:
        url=filled(path)+'?space='+home;ask=lambda client:client.request(method,url,json=None if method=='GET' else {},headers=H)
        # Not a member (any more), an administrator, or a token without this space: as if it did not exist.
        for name,client in (('stranger',people['stranger']),('gone',people['gone']),('administrator',admin),('token',narrow)):
            r=ask(client);assert r.status_code==403 if name=='token' and (method,path) in browser_only else r.status_code==404 and r.json()['detail']==spaces.NOT_FOUND,(name,method,path)
        for name,role in (('olga','owner'),('eddy','editor'),('cody','contributor'),('vera','viewer')):
            r=ask(people[name]);allowed=policy.capability(method,filled(path)) in policy.SPACE_ROLES[role]
            refused=r.status_code==403 and '我們家' in r.json()['detail']
            assert refused!=allowed and not (r.status_code==404 and r.json()['detail']==spaces.NOT_FOUND),(name,method,path,r.status_code,r.text[:200])
    for path in ('ledger/webhook-keys','wealth/questions','wealth/tools','instruments','auth/me'):assert people['olga'].get('/api/v1/'+path+'?space='+home).status_code==400,path


@real
def test_two_ledgers_do_not_mix(db):
    home=household(db,olga='owner');olga=login('olga');me=olga.get('/api/v1/auth/me').json()['id'];at='?space='+home
    new={'amount':'120','merchant':'全聯','occurred_at':now().isoformat()}
    ours=olga.post('/api/v1/ledger/transactions'+at,json=new,headers=H).json();mine=olga.post('/api/v1/ledger/transactions',json=new,headers=H).json()
    assert not ours['duplicate'] and not mine['duplicate'] and ours['space_id']==home and mine['space_id']==me  # equal, but in different ledgers
    listed=lambda q='':[x['id'] for x in olga.get('/api/v1/ledger/transactions'+q).json()]
    assert listed(at)==[ours['id']] and listed()==[mine['id']]==listed('?space='+me)
    assert olga.get('/api/v1/ledger/summary'+at).json()['counts']=={'pending':1}
    # Ids of one ledger are unknown in the other.
    theirs=db.scalar(select(Category.id).where(Category.space_id==home,Category.name=='外食'));account=olga.post('/api/v1/ledger/accounts'+at,json={'name':'共同帳戶','kind':'bank','opening_balance':'5000'},headers=H).json()
    assert olga.patch('/api/v1/ledger/transactions/'+ours['id'],json={'category_id':theirs},headers=H).status_code==404
    assert olga.patch('/api/v1/ledger/transactions/'+mine['id'],json={'category_id':theirs},headers=H).status_code==422
    assert olga.post('/api/v1/ledger/transactions',json={**new,'amount':'9','account_id':account['id']},headers=H).status_code==422
    assert olga.delete('/api/v1/ledger/transactions/'+ours['id'],headers=H).status_code==404
    worth=lambda q='':olga.get('/api/v1/wealth/overview'+q).json();assert worth(at)['net_worth']==5000 and worth()['net_worth']==0 and worth(at)['paper_accounts']==[]
    # A token reaches only the spaces chosen for it.
    _,api=bearer(olga,scopes=['ledger:read']);assert api.get('/api/v1/ledger/accounts').status_code==200 and api.get('/api/v1/ledger/accounts'+at).status_code==404
    db.query(ApiToken).update({'space_ids':[home]});db.commit();assert [x['name'] for x in api.get('/api/v1/ledger/accounts'+at).json()]==['共同帳戶']
    db.query(SpaceMember).filter_by(space_id=home).update({'left_at':now()});db.commit();assert api.get('/api/v1/ledger/accounts'+at).status_code==404
    db.query(SpaceMember).filter_by(space_id=home).update({'left_at':None});db.get(Space,home).archived_at=now();db.commit();assert olga.get('/api/v1/ledger/accounts'+at).status_code==404


@real
def test_personal_space_belongs_to_one_person_only(db):
    user=make_user(db,'paul');other=make_user(db,'rosa');space=db.get(Space,user.id);assert space.kind=='personal' and db.get(SpaceMember,(user.id,user.id)).role=='owner'
    # Even a membership row written by mistake opens nothing.
    db.add(SpaceMember(space_id=user.id,user_id=other.id,role='owner',display_name='x'));db.commit()
    assert login('rosa').get('/api/v1/ledger/accounts?space='+user.id).status_code==404
    ingest(db,{'amount':'10','merchant':'x'},space_id=user.id,user_id=user.id);home=household(db,paul='editor',rosa='owner')
    A.delete_user(db,db.get(User,user.id));db.commit();db.expire_all()
    assert not db.get(Space,user.id) and not db.scalar(select(LedgerTransaction.id).where(LedgerTransaction.space_id==user.id))
    left=db.get(SpaceMember,(home,user.id));assert left.left_at and left.display_name=='paul'  # the household keeps the name


def test_accounts_of_an_older_release_get_their_space(db):
    user=User(username='late',password_hash='x');db.add(user);db.commit();assert not db.get(Space,user.id)
    assert spaces.ensure_personal(db)>=1 and db.get(SpaceMember,(user.id,user.id)).display_name=='late' and spaces.ensure_personal(db)==0


def test_the_database_still_calls_it_user_id(db):
    """The previous release reads and writes the same rows after a rollback."""
    db.add(LedgerAccount(space_id='owner',name='活存',kind='bank'));db.commit()
    for table in ('ledger.accounts','ledger.categories','ledger.transactions','ledger.merchant_memory','ledger.statement_imports','wealth.holdings','wealth.net_worth_snapshots'):db.execute(text(f'select user_id from {table}'))
    assert db.scalar(text("select count(*) from ledger.accounts where user_id='owner'"))==1
