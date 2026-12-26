"""Exchange rates and multi-currency net worth, spending and imports."""
from datetime import date,datetime,timedelta,timezone
from decimal import Decimal
import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from app.main import app
from app.db import now
from app.modules.jobs import maintenance
from app.modules.ledger.models import Category,LedgerAccount,LedgerTransaction,OWNER
from app.modules.ledger.reconcile import import_statement
from app.modules.ledger.service import ingest
from app.modules.wealth import fx,queries
from app.modules.wealth.models import FxRate
from app.models import Job

client=TestClient(app)
TW=timezone(timedelta(hours=8))
TODAY=queries.today()


def rates(db,**values):
    for code,value in values.items():db.add(FxRate(currency=code,day=TODAY-timedelta(days=2),rate=Decimal(value),source='test'))
    db.flush()


def account(db,name,currency='TWD',kind='bank',opening=0):
    row=LedgerAccount(space_id=OWNER,name=name,kind=kind,currency=currency,opening_balance=Decimal(opening));db.add(row);db.flush();return row


def spend(db,amount,merchant,acct=None,**extra):
    when=max(datetime.combine(TODAY,datetime.min.time(),TW),now()-timedelta(minutes=5))
    return ingest(db,{'amount':amount,'merchant':merchant,'account_id':acct.id if acct else None,'occurred_at':when,**extra},source='manual',space_id=OWNER,user_id=OWNER,enqueue_job=False)[0]


def test_net_worth_converts_every_account_to_twd(db):
    with db.begin():
        rates(db,USD='32',JPY='0.2')
        account(db,'台幣',opening=10000);account(db,'美金','USD',opening=1000)
        card=account(db,'日幣卡','JPY','credit_card');spend(db,'5000','LAWSON',card)
        worth=queries.net_worth(db,space_id=OWNER)
        assert worth['cash']==10000+32000 and worth['liabilities']==1000 and worth['net_worth']==41000
        usd=next(x for x in worth['accounts'] if x['name']=='美金')
        assert usd['balance']==1000 and usd['balance_twd']==32000 and worth['fx']['USD']['rate']==32 and not worth['unconverted_accounts']
        saved=queries.save_snapshot(db,space_id=OWNER);assert saved['net_worth']==41000


def test_missing_rate_is_reported_and_never_counted_one_to_one(db):
    with db.begin():
        account(db,'台幣',opening=10000);eur=account(db,'歐元','EUR',opening=500);spend(db,'20','Café',eur)
        worth=queries.net_worth(db,space_id=OWNER)
        assert worth['net_worth']==10000 and worth['unconverted_accounts']==['歐元'] and worth['accounts'][-1]['balance_twd'] is None or worth['cash']==10000
        assert queries.spending_total(db,space_id=OWNER)['amount']==0
        start,end=queries.month_range();assert queries.unconverted_count(db,start,end,space_id=OWNER)==1
        rates(db,EUR='35');assert fx.fill_missing(db)==1
        assert queries.spending_total(db,space_id=OWNER)['amount']==700 and queries.unconverted_count(db,start,end,space_id=OWNER)==0
        assert queries.net_worth(db,space_id=OWNER)['net_worth']==10000+480*35


def test_transaction_currency_follows_account_and_spending_is_in_twd(db):
    with db.begin():
        rates(db,USD='32',JPY='0.2')
        food=db.scalar(select(Category).where(Category.name=='外食',Category.space_id==OWNER));food.monthly_budget=Decimal(1000)
        usd=account(db,'美金','USD',opening=100);card=account(db,'台幣卡',kind='credit_card')
        a=spend(db,'10','Diner',usd,category_id=food.id);b=spend(db,'US$5','Steam',card,category_id=food.id);c=spend(db,'100','便當',card,category_id=food.id)
        assert (a.currency,a.amount_twd)==('USD',Decimal('320.00')) and (b.currency,b.amount_twd)==('USD',Decimal('160.00')) and (c.currency,c.amount_twd)==('TWD',None)
        balance={x['name']:x['balance'] for x in queries.account_balances(db,space_id=OWNER)}
        assert balance=={'美金':90.0,'台幣卡':260.0}
        assert queries.spending_total(db,None,None,'外食',space_id=OWNER)['amount']==580
        assert queries.budget_status(db,space_id=OWNER)[0]['spent']==580
        listed={x['merchant']:(x['amount'],x['currency'],x['amount_twd']) for x in queries.list_transactions(db,space_id=OWNER)}
        assert listed['Diner']==(10.0,'USD',320.0) and listed['便當']==(100.0,'TWD',100.0)


def test_transfer_between_currencies_uses_the_days_rate(db):
    with db.begin():
        rates(db,USD='32');twd=account(db,'台幣',opening=50000);usd=account(db,'美金','USD')
        tx=spend(db,'32000','換匯',twd,direction='transfer');tx.counter_account_id=usd.id;db.flush()
        assert {x['name']:x['balance'] for x in queries.account_balances(db,space_id=OWNER)}=={'台幣':18000.0,'美金':1000.0}


def test_rate_lookup_prefers_latest_earlier_day(db):
    with db.begin():
        for day,value in ((date(2026,1,2),'31'),(date(2026,1,5),'32')):db.add(FxRate(currency='USD',day=day,rate=Decimal(value),source='t'))
        db.flush()
        assert fx.rate(db,'USD',date(2026,1,4))==(Decimal('31'),date(2026,1,2))
        assert fx.rate(db,'USD',date(2025,12,1))[1]==date(2026,1,2)   # older than history
        assert fx.rate(db,'USD',date(2026,3,1))[0]==32 and fx.used_rates(db,['USD'],date(2026,3,1))['USD']['stale'] is True
        assert fx.rate(db,'EUR',date(2026,1,4))==(None,None) and fx.rate(db,'TWD',date(2026,1,4))[0]==1


def test_sync_fetches_only_needed_currencies_and_survives_errors(db):
    seen=[]
    def handler(request):
        code=request.url.params['data_id'];seen.append((code,request.url.params['start_date']))
        if code=='KRW':return httpx.Response(500)
        day=TODAY.isoformat()
        return httpx.Response(200,json={'data':[{'date':day,'currency':code,'cash_buy':1,'cash_sell':1,'spot_buy':32.9,'spot_sell':33.1}]})
    with db.begin():
        account(db,'台幣');usd=account(db,'美金','USD');account(db,'韓元','KRW');tx=spend(db,'10','x',usd)
        http=httpx.Client(transport=httpx.MockTransport(handler));out=fx.sync(db,http)
        assert {c for c,_ in seen}=={'USD','KRW'} and out['currencies']['USD']=={'days':1} and 'HTTP 500' in out['currencies']['KRW']['error']
        db.flush();db.refresh(tx);assert out['converted_transactions']==1 and tx.amount_twd==Decimal('330.00')
        fx.sync(db,http);assert db.scalar(select(FxRate.rate).where(FxRate.currency=='USD'))==33


def test_parse_uses_cash_when_spot_is_not_quoted():
    row={'date':'2026-12-24','cash_buy':0.02298,'cash_sell':0.02688,'spot_buy':0,'spot_sell':0}
    assert fx.parse([row])=={date(2026,12,24):Decimal('0.02493')}
    assert fx.parse([{**row,'cash_buy':-99,'cash_sell':-99}])=={}


def test_statement_import_uses_account_currency_and_does_not_match_other_currencies(db):
    with db.begin():
        rates(db,USD='32');usd=account(db,'美金卡','USD','credit_card')
        spend(db,'NT$30','STARBUCKS',usd)
        day=now().astimezone(TW).strftime('%Y/%m/%d')
        _,results,_,errors=import_statement(db,usd.id,f'交易日,說明,金額\n{day},STARBUCKS,30\n',space_id=OWNER,user_id=OWNER)
        assert not errors and results[0]['status']=='created'
        assert db.get(LedgerTransaction,results[0]['transaction_id']).currency=='USD'


def test_account_api_validates_currency_and_locks_it_once_used(db):
    r=client.post('/api/v1/ledger/accounts',json={'name':'x','kind':'bank','currency':'XYZ'});assert r.status_code==422
    a=client.post('/api/v1/ledger/accounts',json={'name':'美金','kind':'bank','currency':'USD'}).json()
    assert db.scalar(select(Job.kind).where(Job.kind=='fx_sync'))=='fx_sync'
    tx=client.post('/api/v1/ledger/transactions',json={'amount':'10','merchant':'m','occurred_at':now().isoformat(),'account_id':a['id']}).json()
    assert tx['currency']=='USD'
    assert client.put('/api/v1/ledger/accounts/'+a['id'],json={'name':'美金','kind':'bank','currency':'JPY'}).status_code==422
    assert client.put('/api/v1/ledger/accounts/'+a['id'],json={'name':'改名','kind':'bank','currency':'USD'}).status_code==200
    assert client.get('/api/v1/ledger/summary').json()['unconverted']==1


def test_maintenance_requests_rates_only_when_needed(db):
    at=lambda h,m:datetime(2026,12,24,h,m,tzinfo=TW)
    kinds=lambda:db.scalars(select(Job.dedup_key).where(Job.kind=='fx_sync')).all()
    with db.begin():
        maintenance(db,at(17,30));assert kinds()==[]
        spend(db,'5','x',account(db,'美金','USD'))
        maintenance(db,at(17,30));maintenance(db,at(17,30));maintenance(db,at(18,10));assert len(kinds())==1
        maintenance(db,at(18,30));assert len(kinds())==2


def statement(db,acct,*lines):
    day=(now()-timedelta(minutes=5)).astimezone(TW).strftime('%Y/%m/%d')
    return import_statement(db,acct.id,'消費日,說明,新臺幣金額\n'+''.join(f'{day},{name},{amount}\n' for name,amount in lines),space_id=OWNER,user_id=OWNER)[1]


def test_transfer_between_currencies_with_what_really_arrived(db):
    with db.begin():rates(db,USD='32',JPY='0.2');twd=account(db,'台幣',opening=50000).id;usd=account(db,'美金','USD').id;yen=account(db,'日幣','JPY','cash').id
    def send(source,to,amount,arrived,status=201):
        r=client.post('/api/v1/ledger/transactions',json={'amount':amount,'merchant':'換匯','direction':'transfer','account_id':source,'counter_account_id':to,'counter_amount':arrived,'occurred_at':(now()-timedelta(minutes=5)).isoformat()})
        assert r.status_code==status,r.text;return r.json()
    assert send(twd,usd,'32150','1000')['counter_amount']==1000   # the bank's rate was 32.15, the board said 32
    send(usd,yen,'100','15800')
    balances=lambda:{x['name']:x['balance'] for x in client.get('/api/v1/ledger/accounts').json()}
    assert balances()=={'台幣':17850.0,'美金':900.0,'日幣':15800.0}
    send(twd,usd,'3200',None);assert balances()['美金']==1000.0   # not told: estimated as before
    # Only between accounts of different currencies: anything else would make money appear or vanish.
    with db.begin():other=account(db,'台幣二').id
    assert '兩邊幣別相同' in send(twd,other,'1000','900',422)['detail']
    r=client.post('/api/v1/ledger/transactions',json={'amount':'5','merchant':'x','counter_amount':'4','occurred_at':now().isoformat()});assert r.status_code==422


def test_foreign_purchase_is_matched_to_the_twd_bill_which_then_counts(db):
    with db.begin():
        rates(db,JPY='0.2',USD='32');card=account(db,'信用卡','TWD','credit_card')
        ramen=spend(db,'1200','一蘭拉麵 渋谷',card,currency='JPY');app_=spend(db,'9.99','Netflix.com',currency='USD');bag=spend(db,'50000','BIC CAMERA',card,currency='JPY')
        assert ramen.amount_twd==240 and queries.account_balances(db,space_id=OWNER)[0]['balance']==10240
        rows=statement(db,card,('一蘭拉麵 TOKYO',246),('NETFLIX.COM',325),('全聯',246),('BIC CAMERA',12000))
        assert [r['status'] for r in rows]==['matched','matched','created','created']   # 12,000 is not what ¥50,000 costs
        assert rows[0]['billed']=={'amount':'1200.00','currency':'JPY','estimated':'240.00'} and rows[2]['billed'] is None
        assert ramen.amount_twd==246 and ramen.amount==1200 and ramen.currency=='JPY' and ramen.is_reconciled and app_.account_id==card.id and not bag.is_reconciled
        assert queries.account_balances(db,space_id=OWNER)[0]['balance']==246+325+246+12000+10000
        assert [r['status'] for r in statement(db,card,('一蘭拉麵 TOKYO',246))]==['already_imported']
    listed={x['merchant_raw']:x['billed'] for x in client.get('/api/v1/ledger/transactions').json()};assert listed['一蘭拉麵 渋谷'] and not listed['BIC CAMERA']


def test_an_exact_twd_purchase_goes_before_a_similar_foreign_one(db):
    with db.begin():
        rates(db,JPY='0.2');card=account(db,'信用卡','TWD','credit_card');foreign=spend(db,'1200','STARBUCKS',card,currency='JPY');local=spend(db,'246','STARBUCKS',card)
        assert statement(db,card,('STARBUCKS',246))[0]['transaction_id']==local.id
        assert statement(db,card,('STARBUCKS COFFEE',245))[0]['transaction_id']==foreign.id
    with db.begin():   # without a rate there is nothing to compare with
        unknown=spend(db,'20','Café de Flore',card,currency='EUR');assert unknown.amount_twd is None and statement(db,card,('Café de Flore',705))[0]['status']=='created'
