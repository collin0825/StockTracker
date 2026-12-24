"""Wealth dashboard, holdings, advisor Q&A and filing RAG endpoints."""
from datetime import date
from decimal import Decimal
from fastapi import APIRouter,Depends,HTTPException,Query
from pydantic import BaseModel,ConfigDict,Field
from sqlalchemy import select
from ...db import get_db
from ...data import public,json_value
from ...models import Instrument
from ...workflows import enqueue
from ...core.auth import current_user
from ...core import quota
from ..ledger import settings as ledger_settings
from ..ledger.models import LedgerAccount
from ..market import rag
from .models import Holding,AdvisorQuestion
from . import queries

router=APIRouter(prefix='/api/v1/wealth',tags=['wealth'])
market_router=APIRouter(prefix='/api/v1/market/rag',tags=['market-rag'])


class Strict(BaseModel):model_config=ConfigDict(extra='forbid')


@router.get('/overview')
def overview(days:int=Query(180,ge=7,le=1100),user=Depends(current_user),db=Depends(get_db)):
    from ..ledger.service import review_counts
    start,end=queries.month_range();u=user.id
    worth=queries.net_worth(db,user_id=u)
    return {**worth,'series':queries.net_worth_series(db,days,user_id=u),'month':{'start':start.isoformat(),'end':end.isoformat(),
            'spending':queries.spending_total(db,start,end,user_id=u)['amount'],'income':sum(x['amount'] for x in queries.spending_summary(db,start,end,'category',direction='income',user_id=u)),
            'by_parent':queries.spending_summary(db,start,end,'parent',user_id=u),'unconverted':queries.unconverted_count(db,start,end,user_id=u)},'budgets':queries.budget_status(db,user_id=u),'review':review_counts(db,u),'paper_accounts':queries.paper_portfolio(db,u)}


@router.post('/snapshots',status_code=201)
def snapshot(user=Depends(current_user),db=Depends(get_db)):
    value=queries.save_snapshot(db,user_id=user.id);db.commit();return value


class HoldingInput(Strict):
    instrument_id:str=Field(min_length=1,max_length=40)
    quantity:int=Field(ge=0,le=100_000_000)
    avg_cost:Decimal=Field(0,ge=0,le=10_000_000)
    account_id:str|None=None
    note:str=Field('',max_length=200)


@router.get('/holdings')
def holdings(user=Depends(current_user),db=Depends(get_db)):return queries.holdings_value(db,user_id=user.id)


@router.put('/holdings')
def holding_upsert(data:HoldingInput,user=Depends(current_user),db=Depends(get_db)):
    inst=db.get(Instrument,data.instrument_id) if ':' in data.instrument_id else None
    if not inst:
        try:inst=queries.find_instrument(db,data.instrument_id)
        except ValueError:raise ValueError('找不到商品，請輸入代號如 0050 或 TWSE:0050') from None
    account=db.get(LedgerAccount,data.account_id) if data.account_id else None
    if data.account_id and (not account or account.user_id!=user.id):raise ValueError('帳戶不存在')
    row=db.scalar(select(Holding).where(Holding.user_id==user.id,Holding.instrument_id==inst.id,Holding.account_id==data.account_id if data.account_id else Holding.account_id.is_(None)))
    if not row:row=Holding(user_id=user.id,instrument_id=inst.id,account_id=data.account_id,quantity=0);db.add(row)
    row.quantity=data.quantity;row.avg_cost=data.avg_cost;row.note=data.note
    db.commit();return json_value(public(row))


@router.delete('/holdings/{hid}')
def holding_delete(hid:str,user=Depends(current_user),db=Depends(get_db)):
    row=db.get(Holding,hid)
    if not row or row.user_id!=user.id:raise HTTPException(404,'找不到持股')
    db.delete(row);db.commit();return {'id':hid,'deleted':True}


@router.get('/what-if')
def what_if(category:str,cut_pct:float=Query(20,gt=0,le=100),months:int=Query(3,ge=1,le=24),symbol:str='0050',user=Depends(current_user),db=Depends(get_db)):
    return queries.what_if_cut(db,category,cut_pct,months,symbol,user_id=user.id)


@router.get('/affordability')
def affordability(amount:float=Query(gt=0,le=100_000_000),symbol:str='0050',db=Depends(get_db)):
    return queries.affordability(db,amount,symbol)


class AskInput(Strict):question:str=Field(min_length=2,max_length=500)


@router.post('/ask',status_code=202)
def ask(data:AskInput,user=Depends(current_user),db=Depends(get_db)):
    if not ledger_settings.route_dict(ledger_settings.load(db).advisor_route):raise HTTPException(409,'尚未設定 AI 財務顧問的模型路由；可先用 MCP 讓 Claude 呼叫同一組查詢工具')
    quota.ensure(db,user.id)
    row=AdvisorQuestion(user_id=user.id,question=data.question);db.add(row);db.flush()
    job=enqueue(db,'wealth_ask',{'question_id':row.id,'user_id':user.id},queue='ledger',priority=30)
    db.commit();return {'question_id':row.id,'job_id':job.id,'status':job.status}


@router.get('/questions')
def questions(user=Depends(current_user),db=Depends(get_db)):
    return json_value([public(x) for x in db.scalars(select(AdvisorQuestion).where(AdvisorQuestion.user_id==user.id).order_by(AdvisorQuestion.created_at.desc()).limit(30))])


@router.get('/questions/{qid}')
def question(qid:str,user=Depends(current_user),db=Depends(get_db)):
    row=db.get(AdvisorQuestion,qid)
    if not row or row.user_id!=user.id:raise HTTPException(404,'找不到問題')
    return json_value(public(row))


@router.get('/tools')
def tools():
    from .advisor import TOOLS
    return [{'name':k,'description':v} for k,v in TOOLS.items()]


# ---------- Filing / news RAG ----------

@market_router.get('/search')
def rag_search(q:str=Query(min_length=1,max_length=200),symbol:str|None=None,days:int|None=Query(None,ge=1,le=3650),limit:int=Query(8,ge=1,le=20),db=Depends(get_db)):
    iid=queries.find_instrument(db,symbol).id if symbol else None
    return rag.search(db,q,iid,limit,days)


@market_router.get('/stats')
def rag_stats(db=Depends(get_db)):return rag.stats(db)


@market_router.post('/index',status_code=202)
def rag_index(user=Depends(current_user),db=Depends(get_db)):
    job=enqueue(db,'rag_index',{'limit':500},queue='ledger',priority=70);db.commit();return public(job)


class RagAsk(Strict):
    question:str=Field(min_length=2,max_length=500)
    symbol:str|None=Field(None,max_length=20)


@market_router.post('/ask',status_code=202)
def rag_ask(data:RagAsk,user=Depends(current_user),db=Depends(get_db)):
    iid=queries.find_instrument(db,data.symbol).id if data.symbol else None
    quota.ensure(db,user.id)
    job=enqueue(db,'rag_ask',{'question':data.question,'instrument_id':iid,'user_id':user.id},queue='ledger',priority=30)
    db.commit();return public(job)
