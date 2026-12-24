"""Net worth, spending what-ifs, advisor tool loop, RAG, metrics and the MCP surface."""
import asyncio
import json
from datetime import date,datetime,timedelta,timezone
from decimal import Decimal
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from app.modules.ledger.access import View
from app.modules.ledger.models import OWNER
from app.main import app
from app.db import now
from app.data import upsert_instrument,save_bar
from app.models import Event,Provider
from app.core import embeddings
from app.modules.ledger.models import LedgerAccount,Category,LedgerTransaction
from app.modules.ledger.service import ingest
from app.modules.ledger import settings as ledger_settings
from app.modules.wealth import queries,advisor
from app.modules.wealth.models import Holding
from app.modules.market import rag

client=TestClient(app)
TW=timezone(timedelta(hours=8))


def setup_book(db):
    bank=LedgerAccount(space_id=OWNER,name='台新 Richart',kind='bank',opening_balance=Decimal('100000'))
    card=LedgerAccount(space_id=OWNER,name='玉山 Pi',kind='credit_card',card_aliases=['Pi'])
    db.add_all([bank,card]);db.flush()
    iid=upsert_instrument(db,'0050','元大台灣50','TWSE')
    for i,px in enumerate([180,182,185]):save_bar(db,iid,date(2026,12,18)+timedelta(days=i),px,px,px,px,1000,'fixture')
    db.add(Holding(space_id=OWNER,instrument_id=iid,quantity=1000,avg_cost=Decimal('150')))
    food=db.scalar(select(Category).where(Category.name=='外食'))
    month_start=queries.today().replace(day=1)
    for m in range(1,4):
        day=(month_start-timedelta(days=1)).replace(day=10)
        for _ in range(m-1):day=(day.replace(day=1)-timedelta(days=1)).replace(day=10)
        tx,_=ingest(db,{'amount':'3000','merchant':f'餐廳{m}','card':'Pi','occurred_at':datetime.combine(day,datetime.min.time(),TW).replace(hour=12),'category_id':food.id},source='manual',space_id=OWNER,user_id=OWNER,enqueue_job=False)
    db.flush()
    return bank,card,iid,food


def test_net_worth_and_what_if(db):
    with db.begin():
        bank,card,iid,food=setup_book(db)
        worth=queries.net_worth(db,space_id=OWNER)
        assert worth['cash']==100000 and worth['liabilities']==9000 and worth['securities']==185000
        assert worth['net_worth']==100000+185000-9000
        r=queries.what_if_cut(db,'外食',20,3,'0050',space_id=OWNER)
        assert r['monthly_average']==3000 and r['monthly_saving']==600
        assert r['affordability']['shares']==3 and r['affordability']['price']==185.0   # 3×185 + 20 fee = 575 ≤ 600
        a=queries.affordability(db,100000,'0050')
        assert a['board_lots']==0 and a['shares']==539 and a['leftover']>=0
        assert queries.spending_total(db,None,None,'餐飲',space_id=OWNER)['amount']==0  # nothing this month
        assert queries.save_snapshot(db,space_id=OWNER)['net_worth']==276000
    r=client.get('/api/v1/wealth/overview')
    assert r.status_code==200 and r.json()['series'][-1]['net_worth']==276000


def test_advisor_runs_tools_and_returns_evidence(db):
    with db.begin():setup_book(db)
    seen=[]
    def llm(agent,evidence,route,output_model,system_prompt):
        seen.append(evidence['task'])
        if output_model is advisor.Plan:
            empty={k:None for k in advisor.ToolCall.model_fields if k!='tool'}
            return {'calls':[{**empty,'tool':'what_if_cut','category':'外食','cut_pct':20,'months':3,'symbol':'0050'},{**empty,'tool':'quote','symbol':'9999'}]},[{'location':'local'}]
        assert evidence['items'][0]['result']['monthly_saving']==600 and 'error' in evidence['items'][1]
        return {'answer':'過去三個月外食平均每月 3000 元，刪減兩成每月可省 600 元，約可買 3 股 0050。非投資建議。','used_calls':[0,7]},[{'location':'local'}]
    with db.begin():
        out=advisor.ask(db,'我這三個月外食花了多少？如果下個月砍掉 20%，多出來的預算能買幾股 0050？',{'llm_mode':'local_only'},llm=llm,view=View(OWNER),user_id=OWNER)
    assert seen==['plan','answer'] and out['answer']['used_calls']==[0]
    assert out['results'][0]['result']['affordability']['shares']==3


def test_ask_endpoint_requires_a_route(db):
    assert client.post('/api/v1/wealth/ask',json={'question':'本月花多少'}).status_code==409


def test_rag_index_chunks_and_keyword_fallback(db,monkeypatch):
    monkeypatch.setattr(embeddings,'configured',lambda:False)
    with db.begin():
        iid=upsert_instrument(db,'2330','台積電','TWSE')
        long='\n'.join(f'第{i}點：董事會決議資本支出與先進製程擴產計畫，預計於下半年完成。' for i in range(40))
        db.add(Event(source='twse_announcements',external_key='e1',title='2330 董事會決議資本預算',summary='{"公司代號":"2330","說明":"'+long.replace('\n','；')+'"}',url='https://mops.twse.com.tw/',published_at=now(),tags=[iid]))
        db.add(Event(source='cna_finance',external_key='e2',title='Fed 維持利率不變',summary='聯準會宣布維持利率。',url='https://www.cna.com.tw/x',published_at=now()))
        db.flush()
        r=rag.index_events(db)
        assert r['events']==2 and r['chunks']>=3
        assert rag.index_events(db)['events']==0          # idempotent
        hits=rag.search(db,'資本預算',iid)
        assert hits and all(h['instrument_id']==iid for h in hits) and hits[0]['mode']=='keyword'
        assert rag.answer(db,'台積電資本支出',iid,route=None)['mode']=='retrieval_only'
        bad=lambda *a,**k:({'answer':'x','citations':['made-up'],'missing':[]},[])
        with pytest.raises(ValueError,match='未提供'):rag.answer(db,'資本預算',iid,route={'llm_mode':'local_only'},llm=bad)


def test_chunker_overlaps_and_keeps_title():
    pieces=rag.chunks_for('標題','。'.join(['句子內容'*10]*40))
    assert len(pieces)>2 and all(p.startswith('標題') for p in pieces)
    assert all(len(p)<=rag.CHUNK_CHARS+20 for p in pieces)


def test_metrics_endpoint_and_route_labels(db):
    client.get('/api/v1/ledger/categories')
    body=client.get('/metrics').text
    assert 'http_request_duration_seconds_bucket' in body and 'route="/api/v1/ledger/categories"' in body
    assert 'jobs_queue_depth' in body or 'wealth_os_database_up 1.0' in body
    assert 'market_source_sync_status' in body


@pytest.mark.real_auth
def test_metrics_and_webhook_bypass_app_token(db,monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings(),'app_token','secret-token')
    assert client.get('/api/v1/ledger/categories').status_code==401
    assert client.get('/metrics').status_code==200
    assert client.post('/api/v1/webhooks/apple-pay',json={'amount':'1','merchant':'x'}).status_code==401  # key, not token


def test_mcp_tools_are_listed_and_callable(db):
    from app import mcp_server
    with db.begin():setup_book(db)
    from app.core.policy import SCOPES
    mcp_server.CALLER.set(mcp_server.Caller(OWNER,frozenset(SCOPES)))
    tools={t.name:t for t in asyncio.run(mcp_server.mcp.list_tools())}
    assert {'net_worth','spending_total','what_if_cut','search_filings','set_category'}<=set(tools)
    assert tools['net_worth'].annotations.readOnlyHint and not tools['set_category'].annotations.readOnlyHint
    result=asyncio.run(mcp_server.mcp.call_tool('what_if_cut',{'category':'外食'}))
    content=result[0] if isinstance(result,tuple) else result
    assert json.loads(content[0].text)['monthly_saving']==600


def test_mcp_http_requires_bearer(db,monkeypatch):
    from app import mcp_server
    from app.config import settings
    monkeypatch.setattr(settings(),'mcp_token','m-token')
    guarded=TestClient(mcp_server.http_app())
    assert guarded.post('/mcp',json={}).status_code==401
    assert guarded.post('/mcp',json={},headers={'Authorization':'Bearer nope'}).status_code==401
