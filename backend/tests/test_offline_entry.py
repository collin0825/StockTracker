"""Entries kept on a phone without a network and sent later, perhaps more than once."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import uuid4
import pytest
from sqlalchemy import select
from app.db import now
from app.modules.ledger.models import LedgerTransaction
from test_auth import make_user,signed_in as login
from test_household import L,S,Person,family  # noqa: F401

pytestmark=pytest.mark.real_auth


def entry(who,amount='60',merchant='咖啡',**more):return {'amount':amount,'merchant':merchant,'occurred_at':(now()-timedelta(hours=3)).isoformat(),'client_ref':str(uuid4()),'recorded_by':who.id,**more}


def test_sending_again_records_once_and_equal_purchases_stay_two(db):
    make_user(db,'anna');anna=Person(login('anna'));one=entry(anna);first=anna.do('POST',L+'transactions',one);assert not first['duplicate']
    again=[anna.do('POST',L+'transactions',one) for _ in range(4)];assert {x['id'] for x in again}=={first['id']} and all(x['duplicate'] for x in again)
    assert not anna.do('POST',L+'transactions',entry(anna))['duplicate'] and len(anna.get(L+'transactions'))==2   # the same coffee, bought twice
    # Two tabs, or a retry while the first request is still on its way.
    late=entry(anna,'75');clients=[login('anna') for _ in range(4)]
    with ThreadPoolExecutor(4) as pool:ids={r.json()['id'] for r in pool.map(lambda c:c.post('/api/v1/ledger/transactions',json=late,headers={'X-Requested-With':'wos'}),clients)}
    assert len(ids)==1 and len(anna.get(L+'transactions'))==3
    row=db.get(LedgerTransaction,first['id']);assert row.client_ref=='web:'+one['client_ref'] and row.source=='manual' and row.occurred_at<now()-timedelta(hours=2)
    # Without a reference (older pages, scripts) an equal one within two minutes still counts as a repeat.
    plain={k:v for k,v in entry(anna,'9').items() if k not in ('client_ref','recorded_by')};assert not anna.do('POST',L+'transactions',plain)['duplicate'] and anna.do('POST',L+'transactions',plain)['duplicate']


def test_an_answer_that_got_lost_is_given_again_even_if_it_would_be_refused_now(db):
    make_user(db,'anna');anna=Person(login('anna'));account=anna.do('POST',L+'accounts',{'name':'現金','kind':'cash'});one=entry(anna,account_id=account['id']);tid=anna.do('POST',L+'transactions',one)['id']
    db.get(LedgerTransaction,tid).account_id=None;db.flush();db.execute(LedgerTransaction.__table__.metadata.tables['ledger.accounts'].delete().where(LedgerTransaction.__table__.metadata.tables['ledger.accounts'].c.id==account['id']));db.commit()
    assert anna.do('POST',L+'transactions',one)['id']==tid
    refused=entry(anna,account_id=account['id']);anna.do('POST',L+'transactions',refused,expect=422);assert anna.do('POST',L+'transactions',{**refused,'account_id':None})['duplicate'] is False   # corrected on the phone, same reference


def test_nobody_sends_what_somebody_else_recorded(db):
    for name in ('anna','bert'):make_user(db,name)
    anna,bert=Person(login('anna')),Person(login('bert'));one=entry(anna)
    refused=bert.do('POST',L+'transactions',one,expect=409);assert refused['detail']['code']=='other_account' and bert.get(L+'transactions')==[]
    anna.do('POST',L+'transactions',one);assert not bert.do('POST',L+'transactions',{**one,'recorded_by':bert.id})['duplicate']   # a reference says nothing about other ledgers
    for bad in ('x','web:1','A'*36):anna.do('POST',L+'transactions',{**one,'client_ref':bad},expect=422)


def test_a_household_entry_waits_for_membership(db,family):  # noqa: F811
    olga,cody=family['olga'],family['cody'];food=next(c['id'] for c in cody.get(L+'categories') if c['name']=='外食')
    one=entry(cody,'90','便當',category_id=food,split={'paid_by':cody.id,'method':'equal','parts':[{'user_id':x.id} for x in (olga,cody)]})
    first=cody.do('POST',L+'transactions',one);assert cody.do('POST',L+'transactions',one)['id']==first['id'];row,=olga.get(L+'transactions');assert row['created_by']==cody.id and len(row['shares'])==2
    olga.do('DELETE',f'{S}/{olga.home}/members/{cody.id}',confirm='true');later=entry(cody,'91','便當');cody.do('POST',L+'transactions',later,expect=404)
    assert cody.do('POST',L+'transactions',later,own=True)['duplicate'] is False and len(olga.get(L+'transactions'))==1   # moved to the own ledger by hand
    assert db.scalar(select(LedgerTransaction.space_id).where(LedgerTransaction.amount==91))==cody.id
