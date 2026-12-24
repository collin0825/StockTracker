"""Ledger invariants: amount cleaning, sliding-window de-dup, webhook auth, classification stages."""
import time
from datetime import datetime,timedelta,timezone
from decimal import Decimal
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select,func
from app.modules.ledger.models import OWNER
from app.main import app
from app.db import now
from app.models import Job,Provider,Agent
from app.core import embeddings
from app.modules.ledger.models import LedgerTransaction,MerchantMemory,Category,LedgerAccount
from app.modules.ledger.normalize import parse_amount,normalize_merchant
from app.modules.ledger.service import ingest
from app.modules.ledger.classify import classify_transaction,correct,ClassificationOutput
from app.modules.ledger import settings as ledger_settings
from app.modules.ledger.reconcile import import_statement,parse_date
from app.modules.jobs import handle

client=TestClient(app)


def unit(*values):
    v=[float(x) for x in values]+[0.0]*(1024-len(values))
    n=sum(x*x for x in v)**.5
    return [x/n for x in v]


def key():
    r=client.post('/api/v1/ledger/webhook-keys',json={'name':'iPhone'})
    assert r.status_code==201
    return r.json()['api_key']


def category(db,name):return db.scalar(select(Category).where(Category.name==name))


@pytest.mark.parametrize('raw,amount,currency,negative',[
    ('NT$1,234',Decimal('1234.00'),'TWD',False),('$1,234.00',Decimal('1234.00'),'TWD',False),('－１２０元',Decimal('120.00'),'TWD',True),
    (85,Decimal('85.00'),'TWD',False),('US$12.5',Decimal('12.50'),'USD',False),('(50)',Decimal('50.00'),'TWD',True),('NT$ 99.9',Decimal('99.90'),'TWD',False)])
def test_parse_amount(raw,amount,currency,negative):
    assert parse_amount(raw)==(amount,currency,negative)


@pytest.mark.parametrize('raw',['','abc','NT$','1.234.5','0','12.345',True,None,'1'*41])
def test_parse_amount_rejects(raw):
    with pytest.raises(ValueError):parse_amount(raw)


@pytest.mark.parametrize('raw,norm',[('全家便利商店 南京店','全家便利商店'),('LINE Pay*星巴克(信義店)','星巴克'),('麥當勞台北南京門市','麥當勞'),('星巴克忠孝分店','星巴克'),
    ('統一超商 #12345','統一超商'),('ＣＯＳＴＣＯ 好市多 內湖店','costco 好市多'),('7-11','7-11'),('誠品書店','誠品書店'),('家樂福分店','家樂福分店')])
def test_normalize_merchant(raw,norm):
    assert normalize_merchant(raw)==norm


def test_roc_dates():
    assert parse_date('115/12/03').isoformat()=='2026-12-03'
    assert parse_date('2026-12-03').isoformat()=='2026-12-03'


def test_webhook_requires_key_and_accepts_quickly(db):
    assert client.post('/api/v1/webhooks/apple-pay',json={'amount':'NT$80','merchant':'全家'}).status_code==401
    assert client.post('/api/v1/webhooks/apple-pay',json={'amount':'NT$80','merchant':'全家'},headers={'X-API-Key':'wos_wrong'}).status_code==401
    k=key()
    started=time.perf_counter()
    r=client.post('/api/v1/webhooks/apple-pay',json={'amount':'NT$80','merchant':'全家便利商店 南京店','card':'玉山 Pi 卡','occurred_at':now().isoformat()},headers={'X-API-Key':k})
    elapsed=time.perf_counter()-started
    assert r.status_code==202 and r.json()['status']=='accepted'
    assert elapsed<1.5  # generous for CI; P95 < 150ms is tracked in Grafana
    with db.begin():
        tx=db.get(LedgerTransaction,r.json()['id'])
        assert tx.amount==Decimal('80.00') and tx.merchant_norm=='全家便利商店' and tx.status=='pending'
        assert db.scalar(select(func.count()).select_from(Job).where(Job.kind=='ledger_classify',Job.queue=='ledger'))==1
    revoked=client.get('/api/v1/ledger/webhook-keys').json()[0]['id']
    client.delete('/api/v1/ledger/webhook-keys/'+revoked)
    assert client.post('/api/v1/webhooks/apple-pay',json={'amount':'1','merchant':'x'},headers={'X-API-Key':k}).status_code==401


def test_sliding_window_dedupe_crosses_bucket_boundaries(db):
    k=key();base=datetime(2026,12,24,1,59,30,tzinfo=timezone.utc)
    send=lambda t,**kw:client.post('/api/v1/webhooks/apple-pay',json={'amount':'120','merchant':'星巴克','card':'Pi','occurred_at':t.isoformat(),**kw},headers={'X-API-Key':k}).json()
    first=send(base)
    assert first['status']=='accepted'
    assert send(base+timedelta(seconds=61))['status']=='duplicate'     # 01:59:30 vs 02:00:31 — different 2-min buckets
    assert send(base-timedelta(seconds=110))['status']=='duplicate'
    assert send(base+timedelta(minutes=3))['status']=='accepted'       # genuinely a second coffee
    assert send(base,card='Other card')['status']=='accepted'          # different card ⇒ different payment
    assert send(base+timedelta(hours=1),client_id='abc')['status']=='accepted'
    assert send(base+timedelta(hours=5),client_id='abc')['status']=='duplicate'  # replayed offline backlog
    with db.begin():assert db.scalar(select(func.count()).select_from(LedgerTransaction))==4


def test_batch_backlog_accepts_jsonl_and_reports_invalid(db):
    k=key()
    body='\n'.join(['{"amount":"NT$50","merchant":"全聯","client_id":"a1","occurred_at":"2026-12-20T09:00:00+08:00"}','{"amount":"oops","merchant":"x"}','{"amount":"NT$50","merchant":"全聯","client_id":"a1","occurred_at":"2026-12-20T09:00:00+08:00"}'])
    r=client.post('/api/v1/webhooks/apple-pay/batch',content=body,headers={'X-API-Key':k,'Content-Type':'text/plain'})
    assert r.status_code==202
    assert (r.json()['accepted'],r.json()['duplicates'],r.json()['invalid'])==(1,1,1)


def test_classification_stages_and_feedback_loop(db,monkeypatch):
    monkeypatch.setattr(embeddings,'configured',lambda:True)
    vectors={'全家便利商店':unit(1,0),'全家 familymart':unit(.97,.24),'中油':unit(0,1),'台灣中油':unit(0,1,.05)}
    fake=lambda text,**kw:vectors[text]
    with db.begin():
        food=category(db,'生鮮雜貨');fuel=category(db,'油資停車')
        t1,_=ingest(db,{'amount':'80','merchant':'全家便利商店 南京店'},space_id=OWNER,user_id=OWNER,enqueue_job=False)
        t2,_=ingest(db,{'amount':'45','merchant':'全家 FamilyMart'},space_id=OWNER,user_id=OWNER,enqueue_job=False)
        t3,_=ingest(db,{'amount':'1200','merchant':'中油'},space_id=OWNER,user_id=OWNER,enqueue_job=False)
        t4,_=ingest(db,{'amount':'60','merchant':'全家便利商店 民生店'},space_id=OWNER,user_id=OWNER,enqueue_job=False)
    with db.begin():
        # LLM off and no memory ⇒ review queue, nothing guessed.
        assert classify_transaction(db,t1.id,embed=fake)['status']=='needs_review'
        assert correct(db,db.get(LedgerTransaction,t1.id),food.id,apply_to_same_merchant=False)['also_updated']==0
        db.get(MerchantMemory,db.scalar(select(MerchantMemory.id))).embedding=vectors['全家便利商店']
    with db.begin():
        assert classify_transaction(db,t4.id,embed=fake)['source']=='memory_exact'      # same normalised name
        r=classify_transaction(db,t2.id,embed=fake)
        assert r['source']=='memory_vector' and r['similarity']>=.85
        assert db.get(LedgerTransaction,t2.id).category_id==food.id
        assert classify_transaction(db,t3.id,embed=fake)['status']=='needs_review'      # far from every memory
    # Stage 2 with a fake routed model, then an override is counted and learned.
    calls=[]
    def llm(agent,evidence,route,output_model,system_prompt):
        calls.append(evidence);assert agent=='A9' and output_model is ClassificationOutput
        return {'category_id':fuel.id,'confidence':.93,'reason':'加油站'},[{'location':'local','status':'ok'}]
    with db.begin():
        provider=db.scalar(select(Provider).where(Provider.kind=='ollama'))
        ledger_settings.save(db,ledger_settings.LedgerSettings(classify_route={'llm_mode':'local_only','local_provider_id':provider.id}))
        assert db.get(Agent,'A9').llm_enabled
        tx=db.get(LedgerTransaction,t3.id);tx.status='pending'
        r=classify_transaction(db,t3.id,embed=fake,llm=llm)
        assert r['source']=='llm_local' and db.get(LedgerTransaction,t3.id).category_id==fuel.id
        assert {x['id'] for x in calls[0]['items']}>={food.id,fuel.id}
        assert not any(x['name']=='餐飲' for x in calls[0]['items'])   # parents are groups, not choices
    with db.begin():
        t5,_=ingest(db,{'amount':'900','merchant':'中油'},space_id=OWNER,user_id=OWNER,enqueue_job=False)
        assert classify_transaction(db,t5.id,embed=fake)['source']=='memory_exact'   # LLM answer was memorised
        out=correct(db,db.get(LedgerTransaction,t5.id),food.id)
        assert out['overridden']=='memory_exact'
        mem=db.scalar(select(MerchantMemory).where(MerchantMemory.merchant_norm=='中油'))
        assert mem.source=='user' and mem.category_id==food.id


def test_low_confidence_llm_goes_to_review_with_suggestion(db,monkeypatch):
    monkeypatch.setattr(embeddings,'configured',lambda:False)
    with db.begin():
        provider=db.scalar(select(Provider).where(Provider.kind=='ollama'))
        ledger_settings.save(db,ledger_settings.LedgerSettings(classify_route={'llm_mode':'local_only','local_provider_id':provider.id}))
        cat=category(db,'外食')
        tx,_=ingest(db,{'amount':'150','merchant':'阿明小吃'},space_id=OWNER,user_id=OWNER,enqueue_job=False)
        r=classify_transaction(db,tx.id,llm=lambda *a,**k:({'category_id':cat.id,'confidence':.4,'reason':'不確定'},[{'location':'local'}]))
        assert r['status']=='needs_review'
        assert db.get(LedgerTransaction,tx.id).classify_detail['suggested_category_id']==cat.id
    ids=[x['id'] for x in client.get('/api/v1/ledger/review').json()['items']]
    assert client.post('/api/v1/ledger/review/confirm-suggestions',json={'ids':ids}).json()['confirmed']==1


def test_hallucinated_category_is_rejected(db,monkeypatch):
    monkeypatch.setattr(embeddings,'configured',lambda:False)
    with db.begin():
        provider=db.scalar(select(Provider).where(Provider.kind=='ollama'))
        ledger_settings.save(db,ledger_settings.LedgerSettings(classify_route={'llm_mode':'local_only','local_provider_id':provider.id}))
        tx,_=ingest(db,{'amount':'150','merchant':'謎樣商店'},space_id=OWNER,user_id=OWNER,enqueue_job=False)
        r=classify_transaction(db,tx.id,llm=lambda *a,**k:({'category_id':'not-a-category','confidence':.99,'reason':'x'},[{'location':'local'}]))
        assert r['status']=='needs_review'


def test_embedding_outage_degrades_without_losing_transactions(db,monkeypatch):
    monkeypatch.setattr(embeddings,'configured',lambda:True)
    def down(*a,**k):raise embeddings.EmbeddingUnavailable('無法連線 embedding server')
    with db.begin():
        tx,_=ingest(db,{'amount':'30','merchant':'路易莎咖啡'},space_id=OWNER,user_id=OWNER,enqueue_job=False)
        r=classify_transaction(db,tx.id,embed=down)
        assert r['status']=='needs_review' and 'memory_vector:unavailable' in r['stages']


def test_embedding_client_checks_dimensions(monkeypatch):
    import httpx
    monkeypatch.setattr(embeddings,'endpoint',lambda:'http://embed.test/v1/embeddings')
    ok=httpx.Client(transport=httpx.MockTransport(lambda r:httpx.Response(200,json={'data':[{'index':0,'embedding':[0.1]*1024}]})))
    assert len(embeddings.embed_one('全家',http=ok))==1024
    wrong=httpx.Client(transport=httpx.MockTransport(lambda r:httpx.Response(200,json={'data':[{'index':0,'embedding':[0.1]*768}]})))
    with pytest.raises(embeddings.EmbeddingUnavailable,match='1024'):embeddings.embed_one('全家',http=wrong)
    broken=httpx.Client(transport=httpx.MockTransport(lambda r:httpx.Response(404,json={'error':'model not found'})))
    assert embeddings.probe(http=broken)['ok'] is False


def test_statement_reconciliation(db):
    with db.begin():
        card=LedgerAccount(space_id=OWNER,name='玉山 Pi',kind='credit_card',card_aliases=['Pi']);db.add(card);db.flush()
        tw=timezone(timedelta(hours=8))
        a,_=ingest(db,{'amount':'120','merchant':'7-ELEVEN','card':'Pi','occurred_at':datetime(2026,12,3,8,0,tzinfo=tw)},space_id=OWNER,user_id=OWNER,enqueue_job=False)
        b,_=ingest(db,{'amount':'1490','merchant':'Uber Eats','card':'Pi','occurred_at':datetime(2026,12,5,20,0,tzinfo=tw)},space_id=OWNER,user_id=OWNER,enqueue_job=False)
        assert a.account_id==card.id
        csv_text='玉山銀行信用卡帳單\n消費日,入帳日,消費明細,新臺幣金額\n115/12/04,115/12/05,統一超商－台北市,120\n2026/12/06,2026/12/07,UBER EATS 台北,"1,490"\n2026/12/06,2026/12/07,誠品書店,350\n2026/12/10,2026/12/10,感謝您繳款,-5000\n'
        batch,results,created,errors=import_statement(db,card.id,csv_text,'dec.csv',space_id=OWNER,user_id=OWNER)
        assert [r['status'] for r in results]==['matched','matched','created','payment'] and not errors
        assert db.get(LedgerTransaction,a.id).is_reconciled and db.get(LedgerTransaction,b.id).is_reconciled
        assert len(created)==1
        again,results2,_,_=import_statement(db,card.id,csv_text,'dec.csv',space_id=OWNER,user_id=OWNER)
        assert all(r['status']=='already_imported' for r in results2)
    from app.modules.wealth.queries import account_balances
    with db.begin():
        balance=next(x for x in account_balances(db,space_id=OWNER) if x['id']==card.id)['balance']
        assert balance==120+1490+350-5000


def test_job_dispatch_classifies_from_queue(db):
    with db.begin():
        tx,_=ingest(db,{'amount':'99','merchant':'Netflix'},space_id=OWNER,user_id=OWNER)
        job=db.scalar(select(Job).where(Job.kind=='ledger_classify'))
        assert handle(db,job)['status']=='needs_review'
        assert handle(db,type('J',(),{'kind':'unrelated','payload':{}})()) is None


def test_transactions_by_several_categories_and_direction(db):
    ids={c.name:c.id for c in db.query(Category).filter_by(space_id='owner')};when=now()
    for merchant,name,direction in (('便當','外食','expense'),('超市','生鮮雜貨','expense'),('捷運','大眾運輸','expense'),('薪水','薪資','income'),('不明',None,'expense')):
        ingest(db,{'amount':'100','merchant':merchant,'occurred_at':when,'category_id':ids.get(name),'direction':direction},source='manual',space_id='owner',user_id='owner',enqueue_job=False)
    db.commit();client=TestClient(app);get=lambda **q:{x['merchant_raw'] for x in client.get('/api/v1/ledger/transactions',params=q).json()}
    assert get(category_id=ids['外食'])=={'便當'} and get(category_id=ids['外食']+','+ids['生鮮雜貨'])=={'便當','超市'} and get(category_id='none')=={'不明'} and get(category_id='none,'+ids['大眾運輸'])=={'不明','捷運'}
    assert get(direction='income')=={'薪水'} and '薪水' not in get(direction='expense') and client.get('/api/v1/ledger/transactions?direction=x').status_code==422
