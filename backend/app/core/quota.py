"""Per-person AI limits, on top of the site-wide budget and per-model quotas in llm.py.

The worker runs a job "on behalf of" the user in its payload (`acting_for`), so every model
call is recorded in llm_usage with that user_id. Scheduled system work has no user and is
bound only by the site-wide limits.

* Interactive calls (advisor, filing Q&A, strategy drafts) count against `ai_daily_calls`.
* Automatic ledger classification (agent A9) has its own allowance, so a statement import
  cannot use up a person's questions; past it, transactions simply go to the review queue.
* `ai_monthly_usd` caps the paid spend of both.

Admins have no personal limit unless one is set on their account.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime,timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo
from fastapi import HTTPException
from pydantic import BaseModel,ConfigDict,Field
from sqlalchemy import select,func
from ..db import now
from ..models import AppSetting,Job,Usage
from .models import User

TZ=ZoneInfo('Asia/Taipei')
KEY='ai_quota'
CLASSIFY_AGENT='A9'
AI_JOBS=('wealth_ask','rag_ask','strategy_draft')
HISTORY_JOBS_PER_DAY=30
# Calls made to try out a prompt (modules/prompts/trial.py) are no calls of a person or of the reports.
TRIAL=Usage.detail['trial'].astext=='true'
REAL=Usage.detail['trial'].astext.is_(None)
_ACTING:ContextVar[str|None]=ContextVar('ai_acting_user',default=None)


class QuotaSettings(BaseModel):
    model_config=ConfigDict(extra='forbid')
    member_daily_calls:int=Field(20,ge=0,le=1000)
    member_classify_calls:int=Field(100,ge=0,le=5000)
    member_monthly_usd:Decimal=Field(Decimal('1'),ge=0,le=1000)


def load(db):
    row=db.get(AppSetting,KEY)
    return QuotaSettings.model_validate(row.value if row else {})


def save(db,data):
    value=data.model_dump(mode='json');row=db.get(AppSetting,KEY)
    if row:row.value=value
    else:db.add(AppSetting(key=KEY,value=value))
    return data


@contextmanager
def acting_for(user_id):
    token=_ACTING.set(user_id or None)
    try:yield
    finally:_ACTING.reset(token)


def acting_user():return _ACTING.get()


def limits(db,user):
    """{'daily_calls','classify_calls','monthly_usd'}; None means no personal limit."""
    base=load(db);member=user.role!='admin'
    return {'daily_calls':user.ai_daily_calls if user.ai_daily_calls is not None else base.member_daily_calls if member else None,
            'classify_calls':base.member_classify_calls if member else None,
            'monthly_usd':Decimal(user.ai_monthly_usd) if user.ai_monthly_usd is not None else base.member_monthly_usd if member else None}


def used(db,user_id):
    since=now()-timedelta(days=1);local=now().astimezone(TZ)
    month=datetime(local.year,local.month,1,tzinfo=TZ)
    classify=func.count().filter(Usage.agent_id==CLASSIFY_AGENT)
    total,classified=db.execute(select(func.count(),classify).where(Usage.user_id==user_id,Usage.created_at>=since,REAL)).one()
    spent=db.scalar(select(func.coalesce(func.sum(func.coalesce(Usage.actual_cost,Usage.reserved_cost)),0)).where(Usage.user_id==user_id,Usage.created_at>=month))
    return {'daily_calls':total-classified,'classify_calls':classified,'monthly_usd':Decimal(spent)}


def check_call(db,user_id,agent_id,projected):
    """Called by llm.reserve while it holds the global budget lock, so counts cannot race."""
    if not user_id:return
    user=db.get(User,user_id)
    if not user:raise ValueError('找不到發起此工作的使用者')
    limit,spent=limits(db,user),used(db,user_id)
    key='classify_calls' if agent_id==CLASSIFY_AGENT else 'daily_calls'
    if limit[key] is not None and spent[key]>=limit[key]:raise ValueError('已達個人 24 小時 AI 呼叫額度')
    if projected>0 and limit['monthly_usd'] is not None and spent['monthly_usd']+projected>limit['monthly_usd']:raise ValueError('已達個人本月 AI 費用上限')


def status(db,user):
    """For the UI. Admins without a personal limit get limit=None."""
    limit,spent=limits(db,user),used(db,user.id)
    waiting=db.scalar(select(func.count()).select_from(Job).where(Job.kind.in_(AI_JOBS),Job.status.in_(('pending','running')),Job.payload['user_id'].astext==user.id))
    return {**{k:{'used':spent[k],'limit':limit[k]} for k in limit},'waiting':waiting}


def ensure(db,user_id):
    """Refuse a new AI request up front (429) instead of queueing work that would fail."""
    user=db.get(User,user_id)
    state=status(db,user);daily=state['daily_calls']
    if daily['limit'] is not None and daily['used']+state['waiting']>=daily['limit']:
        raise HTTPException(429,f"已達個人 24 小時 AI 額度（{daily['used']}/{daily['limit']} 次"+(f"，另有 {state['waiting']} 項處理中" if state['waiting'] else '')+'），請稍後再試或請管理員調整')


def ensure_history(db,user):
    """History backfills hit shared free-tier sources; stop one member from queueing the whole market."""
    if user.is_admin:return
    count=db.scalar(select(func.count()).select_from(Job).where(Job.kind=='history_complete',Job.payload['user_id'].astext==user.id,Job.created_at>=now()-timedelta(days=1)))
    if count>=HISTORY_JOBS_PER_DAY:raise HTTPException(429,f'24 小時內最多補抓 {HISTORY_JOBS_PER_DAY} 檔歷史資料，請稍後再試')
