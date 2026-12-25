"""The database's own border between ledgers (app/core/rls.py), with the program's checks taken away."""
import os
import subprocess
import sys
from datetime import date
from decimal import Decimal
import pytest
from sqlalchemy import select,text,true
from sqlalchemy.exc import DBAPIError
from app.core import rls,spaces
from app.core.models import SpaceEvent
from app.db import Base,Session,engine,now,owner_engine
from app.models import Instrument
from app.modules.ledger import router as ledger_router
from app.modules.ledger.models import AccountGrant,AccountOwner,Category,InvoiceSeller,LedgerAccount,LedgerTransaction,MerchantMemory,Settlement,StatementImport,StatementLine,StatementPassword,TransactionLink,TransactionShare
from app.modules.reminders.models import Reminder,ReminderEvent
from app.modules.wealth import queries
from app.modules.wealth.models import AdvisorQuestion,Holding,NetWorthSnapshot
from test_auth import make_user,signed_in as login
from test_household import L,W,Person,family  # noqa: F401

real=pytest.mark.real_auth


def fill(db,sid,uid):
    """One row in every protected table for a space; returns its account and transaction."""
    account=LedgerAccount(space_id=sid,name='帳戶',kind='bank');db.add(account);db.flush()
    tx=LedgerTransaction(space_id=sid,account_id=account.id,occurred_at=now(),amount=100,direction='expense',merchant_raw='店',merchant_norm='店',created_by=uid);db.add(tx);db.flush()
    bill=Reminder(user_id=sid,name='卡費',due_on=date(2026,1,1),cycle_on=date(2026,1,1),anchor_day=1);db.add(bill);db.flush();db.add(ReminderEvent(reminder_id=bill.id,due_on=date(2026,1,1),step='d0',result='queued'))
    copy=LedgerTransaction(space_id=sid,occurred_at=now(),amount=100,direction='expense',merchant_raw='店',created_by=uid);batch=StatementImport(space_id=sid,account_id=account.id);db.add_all([copy,batch]);db.flush()
    category=db.scalar(select(Category.id).where(Category.space_id==sid).limit(1))
    db.add_all([MerchantMemory(space_id=sid,merchant_norm='店',category_id=category,source='user'),StatementLine(import_id=batch.id,account_id=account.id,occurred_on=date(2026,1,1),amount=1,description='x',fingerprint=sid,status='unmatched'),
        Settlement(space_id=sid,from_user=uid,to_user='someone',amount=1,settled_on=date(2026,1,1),note='',created_by=uid),AccountGrant(account_id=account.id,grantee_kind='user',grantee_id='someone',level='none',granted_by=uid),
        AccountOwner(account_id=account.id,user_id='someone',percent=50),TransactionShare(transaction_id=tx.id,user_id=uid,amount=100),TransactionLink(origin_tx_id=tx.id,origin_space_id=sid,tx_id=copy.id,space_id=sid,own_amount=100),
        InvoiceSeller(user_id=sid,tax_id='12345678',name='店'),StatementPassword(account_id=account.id,space_id=sid,encrypted='x'),Holding(space_id=sid,instrument_id='TWSE:2330',quantity=1),NetWorthSnapshot(space_id=sid,day=date(2026,1,1),cash=0,securities=0,liabilities=0,net_worth=0),AdvisorQuestion(user_id=sid,question='？'),SpaceEvent(space_id=sid,actor_id=uid,action='x',summary='店 100')])
    db.commit();return account.id,tx.id


@pytest.fixture
def two(db):
    """Two people who have nothing to do with each other."""
    db.add(Instrument(id='TWSE:2330',code='2330',name='台積電',market='TWSE'));people=[make_user(db,name).id for name in ('anna','bert')]
    return [(uid,*fill(db,uid,uid)) for uid in people]


def count(db,table):return db.scalar(text(f'SELECT count(*) FROM {table}'))


def test_every_ledger_table_has_a_rule_or_a_reason():
    mine={f'{t.schema}.{t.name}' for t in Base.metadata.tables.values() if t.schema in ('ledger','wealth')}
    assert mine<=set(rls.POLICIES)|set(rls.WITHOUT) and not set(rls.POLICIES)&set(rls.WITHOUT) and (set(rls.POLICIES)|set(rls.WITHOUT))-mine=={'core.space_events'}


def test_the_program_signs_in_as_a_role_that_cannot_step_around_it(db):
    assert engine.url.username==rls.ROLE!=owner_engine.url.username
    with Session() as s:
        assert s.execute(text('SELECT rolsuper,rolbypassrls,rolcreaterole,rolcreatedb FROM pg_roles WHERE rolname=current_user')).one()==(False,)*4
        for statement in ('ALTER TABLE ledger.transactions DISABLE ROW LEVEL SECURITY','DROP POLICY own_space ON ledger.transactions','TRUNCATE ledger.settlements','CREATE TABLE ledger.mine(x int)',f'SET ROLE {owner_engine.url.username}'):
            with pytest.raises(DBAPIError):s.execute(text(statement))
            s.rollback()


def test_without_a_single_filter_nothing_of_anybody_else_is_found(two):
    (anna,*_),(bert,*_)=two
    for table in rls.POLICIES:
        with owner_engine.connect() as c:assert count(c,table)>=2,table   # there is something to find
        with Session() as s:
            assert count(s,table)==0,table   # nothing was checked
            rls.allow(s,anna);seen=count(s,table);assert seen>=1,table
            with rls.only(s,bert):other=count(s,table);assert other==seen,table
            with rls.only(s,bert,anna):assert count(s,table)==seen+other,table
            with rls.only(s):assert count(s,table)==0,table
            with rls.everything(s):assert count(s,table)>=seen+other,table
            assert count(s,table)==seen,table
    with Session() as s:   # rows, not only their number
        rls.allow(s,anna)
        for model in (LedgerAccount,LedgerTransaction,Category,MerchantMemory,StatementImport,Holding,NetWorthSnapshot):assert {x.space_id for x in s.scalars(select(model))}=={anna}


def test_what_belongs_to_others_cannot_be_written(two):
    (anna,account,tx),(bert,theirs,their_tx)=two
    refused=[LedgerTransaction(space_id=bert,occurred_at=now(),amount=1,direction='expense',merchant_raw='x',created_by=anna),Category(space_id=bert,name='x'),Settlement(space_id=bert,from_user=anna,to_user=bert,amount=1,settled_on=date(2026,1,1),note='',created_by=anna),
        AccountGrant(account_id=theirs,grantee_kind='space',grantee_id=anna,level='read',granted_by=anna),AccountOwner(account_id=theirs,user_id=anna,percent=100),   # nobody gives themselves a look at somebody else's account
        TransactionShare(transaction_id=their_tx,user_id=anna,amount=1),SpaceEvent(space_id=bert,actor_id=anna,action='x',summary='x')]
    for row in refused:
        with Session() as s:
            rls.allow(s,anna);s.add(row)
            with pytest.raises(DBAPIError,match='row-level security'):s.flush()
    with Session() as s:
        rls.allow(s,anna)
        assert s.execute(text('UPDATE ledger.transactions SET amount=1 WHERE id=:t'),{'t':their_tx}).rowcount==0 and s.execute(text('DELETE FROM ledger.accounts WHERE id=:a'),{'a':theirs}).rowcount==0
        with pytest.raises(DBAPIError,match='row-level security'):s.execute(text('UPDATE ledger.transactions SET user_id=:b WHERE id=:t'),{'b':bert,'t':tx})   # nor pushed over to them


def test_it_lasts_for_the_session_and_no_longer(two):
    (anna,*_),(bert,*_)=two
    with Session() as s:
        rls.allow(s,anna);assert count(s,'ledger.accounts')==1;s.commit();assert count(s,'ledger.accounts')==1;s.rollback();assert count(s,'ledger.accounts')==1
        with pytest.raises(ValueError):
            with rls.only(s,bert):raise ValueError('a job that failed')
        assert [x.space_id for x in s.scalars(select(LedgerAccount))]==[anna]
        with s.begin_nested() as step:rls.allow(s,bert);step.rollback()
        assert count(s,'ledger.accounts')==1;rls.allow(s,bert);assert count(s,'ledger.accounts')==2
        for bad in ('*',f'{anna},{bert}'):
            with pytest.raises(ValueError):rls.allow(s,bad)
    for _ in range(12):   # every pooled connection comes back without it
        with Session() as s:assert count(s,'ledger.accounts')==0


def test_a_shown_account_can_be_read_but_not_changed(db,two):
    (anna,account,tx),(bert,*_)=two;home=spaces.create_household(db,db.get(spaces.User,bert),'家').id;db.commit()
    def seen(*allowed):
        with Session() as s:rls.allow(s,*allowed);return {x.space_id for x in s.scalars(select(LedgerAccount))},{x.space_id for x in s.scalars(select(LedgerTransaction))},s.scalar(select(LedgerTransaction.id).where(LedgerTransaction.id==tx))
    assert seen(home)==(set(),set(),None)
    db.add(AccountGrant(account_id=account,grantee_kind='space',grantee_id=home,level='read',granted_by=anna));db.commit();assert seen(home)==({anna},{anna},tx) and seen(bert)[0]=={bert}
    with Session() as s:
        rls.allow(s,home);assert count(s,'ledger.transactions')==1 and count(s,'ledger.categories')==len(set(db.scalars(select(Category.id).where(Category.space_id==home))))   # only this account's, and nothing else of the person
        for change in ("UPDATE ledger.transactions SET note='x'","DELETE FROM ledger.transactions","UPDATE ledger.accounts SET name='x'","UPDATE ledger.account_grants SET level='none'"):assert s.execute(text(change)).rowcount==0,change
        assert s.execute(text('DELETE FROM ledger.account_grants')).rowcount==1;s.rollback()   # it can be given back, when somebody leaves
    db.query(AccountGrant).filter_by(grantee_id=home).update({'level':'none'});db.commit();assert seen(home)==(set(),set(),None)
    # The part of a household account that a person counts as their own.
    shared,_=fill(db,home,bert);db.add(AccountOwner(account_id=shared,user_id=anna,percent=Decimal(30)));db.commit();assert home in seen(anna)[0]&seen(anna)[1]


@real
def test_a_forgotten_check_in_the_program_shows_nothing(db,family,monkeypatch):  # noqa: F811
    """The same requests with the program's own filters switched off."""
    olga,vera=family['olga'],family['vera'];make_user(db,'stranger');stranger=Person(login('stranger'))
    olga.spend(100,'家用');mine=olga.spend(200,'私人',own=True);theirs=stranger.spend(300,'外人')
    account=stranger.do('POST',L+'accounts',{'name':'祕密','kind':'bank'})['id']
    monkeypatch.setattr(queries,'visible',lambda *_a,**_k:true())
    names=lambda rows:sorted(x['merchant_raw'] for x in rows)
    assert names(olga.get(L+'transactions'))==['家用'] and names(olga.get(L+'transactions',own=True))==['私人'] and names(stranger.get(L+'transactions'))==['外人'] and names(vera.get(L+'transactions',own=True))==[]
    assert olga.get(L+'summary')['by_category'][0]['amount']==100
    def unchecked(db,model,oid,space,message,lock=False):
        row=db.get(model,oid)
        if not row:raise ledger_router.HTTPException(404,message)
        return row
    monkeypatch.setattr(ledger_router,'owned',unchecked)
    for tid in (theirs['id'],mine['id']):vera.do('PATCH',f'{L}transactions/{tid}',{'note':'x'},own=True,expect=404);olga.do('DELETE',f'{L}transactions/{theirs["id"]}',own=True,expect=404)
    olga.do('PUT',f'{L}accounts/{account}',{'name':'x','kind':'bank'},own=True,expect=404)


def test_it_can_be_installed_again_taken_away_and_switched_off(db,two):
    (anna,*_),_=two;policies=lambda:count(db,"pg_policies WHERE schemaname IN ('core','ledger','wealth')")
    before=policies();db.rollback()
    with owner_engine.begin() as c:rls.install(c)
    assert policies()==before==sum(len(p) for p in rls.POLICIES.values());db.rollback()
    with owner_engine.begin() as c:rls.remove(c)   # what a migration needs; the running program keeps working
    with Session() as s:assert count(s,'ledger.accounts')==2
    assert policies()==0;db.rollback()
    with owner_engine.begin() as c:rls.install(c)
    with Session() as s:assert count(s,'ledger.accounts')==0
    shown=subprocess.run([sys.executable,'-c','from app.db import engine;print(engine.url.username)'],env={**os.environ,'DB_RLS':'off'},capture_output=True,text=True,check=True).stdout.strip()
    assert shown==owner_engine.url.username
