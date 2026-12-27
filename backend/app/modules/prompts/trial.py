"""Trying out a prompt: the version in use and the draft answer the same question, next to each other.

Nothing of it stays but how it went: no report, no fact, no step result, no message, and the roles do not count as having
worked. Only a free model at home is asked. The calls have a limit of their own (llm.TRIAL_CALLS), and a trial gives
way to the flows: it does not start while one needs the model or is about to, and stops halfway when one begins.

Any step that asks a model can be tried: `CASES` says for a prompt which question to ask. What the model wrote is only in the
result of the job, which only the person who started it can read; the version keeps whether it passed.
"""
import re
import time
from datetime import timedelta
from typing import Callable,NamedTuple
from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy import func,select
from ...core import quota,rls,spaces
from ...db import now
from ...flow_steps import BY_ID as STEPS,Handed,thinking,tokens
from ...llm import RULES,TRIAL_CALLS,analyze
from ...llm_routing import tries
from ...models import Agent,Job,Provider,StepResult,Usage,WorkflowEvent
from ...schemas import ResearchOutput
from ...step_output import as_text,readable
from ...strategy_schema import StrategyInput
from .catalogue import MADE,entry as entry_of,fingerprint
from .models import PromptVersion
from .progress import STOPPED,going_on,told,watch
from .service import begun,built,chosen,editable,typed

KIND='prompt_trial'
QUEUE='backtest'   # not the one of the flows, which has a single worker
NOT_REACHED={'timeout','connection_error','http_error','failed_or_unknown','cancelled'}


class Case(NamedTuple):
    evidence:dict
    output:type[BaseModel]=ResearchOutput
    show:Callable=str                      # the answer as text
    check:Callable=lambda result:None      # what the program itself still refuses
    dress:Callable=lambda prompt:prompt    # with the rules only this question needs


# ---------- the questions ----------

def latest_results(db,flow,user_id):
    """For a step that reads what others found: the newest result of each, as there is no run to belong to."""
    row=db.scalar(select(StepResult).where(StepResult.step=='digest',StepResult.status=='ok',StepResult.user_id.is_(None),StepResult.created_at>=now()-timedelta(days=2)).order_by(StepResult.created_at.desc()).limit(1))
    return Handed([row] if row else [])


def digest(db,flow,sample,user_id,ask):
    from ...holiday_digest import HOLIDAY_FLOW_ID,is_holiday_flow,news_window
    from ..compose.questions import about_digest
    cutoff=now();holiday=is_holiday_flow(db,flow);since,exclude,_,_=news_window(db,user_id,cutoff,skip_same_day_flow=flow or HOLIDAY_FLOW_ID) if holiday else (None,(),None,False)
    one=about_digest(db,cutoff,'事件整理',chosen(db,'digest',flow),since=since,exclude=exclude,holiday=holiday);return Case(one.evidence,one.output,as_text)


def report(db,flow,sample,user_id,ask):
    from ...holiday_digest import gather_holiday,is_holiday_flow
    from ...workflows import gather
    from ..compose import layout as L
    from ..compose.questions import NothingNew,about_summary
    cutoff=now();handed=latest_results(db,flow,user_id);layered=bool(flow and L.in_use(db,flow))
    if is_holiday_flow(db,flow):
        found=gather_holiday(db,cutoff,user_id,handed.results,manual=True,flow_id=flow)
        if not found.has_updates:raise NothingNew('綜合研判')
    else:found=gather(db,cutoff,user_id)
    ask_=lambda prompt:about_summary(found,user_id,handed,prompt,layered);one=ask_(chosen(db,'report',flow));return Case(one.evidence,one.output,lambda out:as_text(one.whole(out)),dress=lambda p:ask_(p).prompt)


def role(db,flow,sample,user_id,ask,pid):
    """With what the steps above it found lately, in the flow it is tried for or in any other that has it."""
    from ..compose import layout as L,questions as Q,roles as R,trial as T
    from ..compose.models import ResearchRole
    rid=pid.removeprefix(MADE);row=db.get(ResearchRole,rid);name=db.get(Agent,rid).name;handed=Handed();shape={}
    for fid in ([flow] if flow else [f.id for f,_ in R.used_in(db,rid)]):
        shape=R.layout_with(db,fid,rid);above=[x['id'] for x in T.before([{'id':s.id,'name':s.name,'kind':s.kind,'layer':n} for s,n in L.steps(db,shape)],rid)];found=T._earlier(db,fid,above,user_id);handed=Handed([found[x] for x in above if x in found])
        if handed.results:break
    one=Q.about_role(db,now(),user_id,Q.snapshot(row,name,shape),handed,chosen(db,pid,flow));return Case(one.evidence,one.output,lambda out:as_text(one.whole(out)))


def strategy(db,flow,sample,user_id,ask):
    from ...strategy_api import constrain_draft,draft_question,rules_draft
    def show(x):return '\n'.join([x.get('name',''),x.get('description',''),'條件：'+'、'.join(f"{f.get('factor')}（{f.get('weight')}%）" for f in x.get('spec',{}).get('factors',[]))])
    return Case(draft_question(sample,rules_draft(sample)),StrategyInput,show,lambda x:constrain_draft(x,sample))


def classify(db,flow,sample,user_id,ask):
    from ..ledger import classify as c,quick_entry
    from ..ledger.normalize import normalize_merchant
    entry=next(iter(quick_entry.parse(sample,now().astimezone(c.TZ).date())),None);merchant=entry.item if entry and entry.item else sample
    categories=c.category_paths(db,user_id);names={x['id']:x['name'] for x in categories}
    if not categories:raise ValueError('你的帳本沒有分類，沒有東西可以選')
    def check(x):
        if x['category_id'] not in names:raise ValueError('回傳了不存在的分類')
    question=c.question(categories,merchant=merchant,normalized=normalize_merchant(merchant),amount=entry.amount if entry else '',currency=(entry.currency if entry else '') or 'TWD',direction=entry.direction if entry else 'expense',card='',local_time=now().astimezone(c.TZ).strftime('%Y-%m-%d %H:%M %a'))
    return Case(question,c.ClassificationOutput,lambda x:f"{names.get(x.get('category_id'),'不存在的分類')}（把握 {x.get('confidence')}）\n理由：{x.get('reason','')}",check)


def answer(db,flow,sample,user_id,ask):
    """The figures are looked up once, with the prompt that picks the tools as it is; no tool of an external service."""
    from ..ledger import access
    from ..wealth import advisor as a
    from .service import Prompt
    plan=a.Plan.model_validate(ask('A10',a.asked('plan',sample,a.own_tools()),a.Plan,Prompt(a.PLAN_SYSTEM,{'id':'plan','version':0,'scope':''})))
    results=a.look_up(db,plan.calls,access.view(db,spaces.personal(user_id)),user_id)
    if not results:raise ValueError('這個問題不需要查資料，請換一個和記帳、淨值或持股有關的問題')
    return Case(a.asked('answer',sample,results),a.Answer,lambda x:x.get('answer',''))


def filings(db,flow,sample,user_id,ask):
    from ..market import rag
    hits=rag.search(db,sample,limit=8);titles={h['id']:h['title'] for h in hits}
    if not hits:raise ValueError('找不到相關的公告或新聞，請換一個問題')
    return Case(rag.asked(sample,hits),rag.RagAnswer,lambda x:x.get('answer','')+''.join('\n• '+titles.get(i,'沒有這個段落') for i in x.get('citations',[])),lambda x:rag.check(rag.RagAnswer.model_validate(x),hits))


CASES={f.__name__:f for f in (digest,report,strategy,classify,answer,filings)}
CALLS={'answer':3}   # the others ask twice


# ---------- may it run ----------

def at_home(p):return bool(p and p.enabled and p.model and p.kind=='ollama' and p.is_free and not re.search(r'[:-]cloud$',p.model.lower()))


def routes(db,entry,events):
    """What each flow says about the step that uses a prompt."""
    from ..compose import layout as L
    from ..compose.models import ResearchRole
    if entry.id.startswith(MADE):
        role=db.get(ResearchRole,entry.agent);mine=L.step_of(role,db.get(Agent,entry.agent))
    else:mine=STEPS.get(entry.id)
    return [L.route_of(db,e,mine) for e in events if e] or [L.own_route(db,entry.agent)] if mine else []


def thinks(db,entry,flow):
    """Whether the step may think first, or None for work outside of a flow: that follows the setting of the model."""
    if not entry.flows:return None
    events=[db.get(WorkflowEvent,flow)] if flow else list(db.scalars(select(WorkflowEvent).where(WorkflowEvent.enabled.is_(True)).order_by(WorkflowEvent.id)))
    return thinking(next(iter(routes(db,entry,events)),None),STEPS.get(entry.id))


def home_model(db,entry,flow=None):
    """The model that the step uses at home, or another free one there. Never one in the cloud."""
    fits=at_home
    events=[db.get(WorkflowEvent,flow)] if flow else list(db.scalars(select(WorkflowEvent).where(WorkflowEvent.enabled.is_(True)).order_by(WorkflowEvent.id))) if entry.flows else []
    wanted=[(r or {}).get('local_provider_id') for r in routes(db,entry,events)]
    if entry.agent in ('A9','A10') or entry.id=='strategy':
        from ..ledger import settings as ledger_settings
        config=ledger_settings.load(db);wanted.append((config.classify_route if entry.agent=='A9' else config.advisor_route).local_provider_id)
    agent=db.get(Agent,entry.agent);wanted.append(agent.provider_id if agent else None)
    for pid in wanted:
        if pid and fits(row:=db.get(Provider,pid)):return row
    return next((p for p in db.scalars(select(Provider).where(Provider.kind=='ollama').order_by(Provider.daily_calls,Provider.name)) if fits(p)),None)


def calls_left(db):return max(0,TRIAL_CALLS-db.scalar(select(func.count()).select_from(Usage).where(quota.TRIAL,Usage.created_at>=now()-timedelta(days=1))))


def in_the_way(db,provider,calls,seconds=0):
    from ...research_runs import in_the_way as look
    return look(db,timedelta(seconds=max(provider.timeout_seconds*calls,seconds)+60))


def calls_of(db,pid,scope):
    """Both texts are asked, or only the new one when there is no other."""
    return CALLS.get(pid,2) if begun(db,pid,scope) else 1


def start(db,pid,scope,sample,user_id):
    """Queues it. Refuses with the reason, and when it can be done instead."""
    from ...workflows import enqueue
    entry=editable(db,pid);sample=typed(sample);calls=calls_of(db,pid,scope)
    draft=db.scalar(select(PromptVersion).where(PromptVersion.prompt==pid,PromptVersion.scope==scope,PromptVersion.status=='draft'))
    if not draft:raise HTTPException(409,'請先儲存草稿，再用草稿試跑')
    if entry.sample and len(sample)<2:raise ValueError('請輸入'+entry.sample)
    if going_on(db):raise HTTPException(409,'已經有一個試跑正在進行，完成後再試')
    provider=home_model(db,entry,scope)
    if not provider:raise HTTPException(409,'試跑只用家裡的免費模型，目前沒有已啟用的')
    if calls_left(db)<calls:raise HTTPException(429,f'24 小時內最多試跑 {TRIAL_CALLS} 次模型呼叫，剩下的不夠跑一次，請晚點再試')
    if wait:=in_the_way(db,provider,calls):raise HTTPException(409,wait['message'])
    job=enqueue(db,KIND,{'user_id':user_id,'version_id':draft.id,'prompt':pid,'flow':scope,'sample':sample[:500]},queue=QUEUE,priority=5,deadline=now()+timedelta(minutes=20))
    job.max_attempts=1;return job


# ---------- the trial itself ----------

def side(case,entry,provider,prompt,think,stop):
    seen={}
    try:
        result,_=tries(entry.agent,case.evidence,provider_id=provider.id,local_only=True,output_model=case.output,system_prompt=case.dress(prompt),think=think,tokens=tokens(think) if think is not None else 0,trace=seen,stop=stop);case.check(result);status,why='passed',''
    except ValueError as exc:
        why=getattr(exc,'why',str(exc));status='blocked' if seen.get('status') not in NOT_REACHED|{None} else 'unreachable'
    return {'version':prompt.ref['version'],'scope':prompt.ref['scope'],'status':status,'why':why,'rule':RULES.get(seen.get('status'),''),'words':seen.get('words',[]),'text':readable(seen.get('text',''),case.show),'seconds':seen.get('seconds',0),'omitted':seen.get('omitted',0),'left_out':seen.get('left_out',{}),'given':seen.get('given',0)}


def outcome(entry,text,one,user_id,job_id,**more):
    """How a trial went, for the version it was about: never what the model wrote. It counts for exactly this text."""
    return {'status':one['status'],'fingerprint':fingerprint(entry,text),'at':now().isoformat(),'by':user_id,'job_id':job_id,'why':one['why'],'seconds':one['seconds'],'omitted':one.get('omitted',0),**more}


def run(db,job):
    """Never fails because of a model or a prompt: that is what one wants to find out."""
    p=job.payload;row=db.get(PromptVersion,p['version_id']);stopped=lambda why:{'status':'stopped','message':why};stop=watch(job.id)
    if not row or row.status!='draft':return stopped('草稿已經啟用或刪除，沒有試跑')
    entry=entry_of(db,row.prompt);provider=home_model(db,entry,p.get('flow'));user_id=p['user_id'];calls=calls_of(db,entry.id,row.scope)
    if not provider:return stopped('家裡的免費模型已經停用')
    if wait:=in_the_way(db,provider,calls):return stopped(wait['message'])
    draft=built(entry,row);text=row.text   # it may be changed while the model is busy
    def ask(aid,evidence,output,prompt):return analyze(aid,evidence,provider_id=provider.id,local_only=True,output_model=output,system_prompt=prompt,trace={},stop=stop)
    try:
        with rls.only(db,user_id):case=CASES[entry.id](db,p.get('flow') or None,p.get('sample',''),user_id,ask) if entry.id in CASES else role(db,p.get('flow') or None,'',user_id,ask,entry.id)
    except ValueError as exc:return STOPPED if stop() else stopped(getattr(exc,'why',str(exc)))
    # The draft first: it is what the trial is for, should a flow begin in between.
    both=begun(db,entry.id,row.scope);told(job.id,{'status':'running'},'draft','修改後的版本',1,1+both)
    think=thinks(db,entry,p.get('flow'));new=side(case,entry,provider,draft,think,stop);old=None
    if stop():return STOPPED
    if both:
        told(job.id,{'status':'running','model':provider.model,'draft':new},'active','使用中的版本',2,2);wait=in_the_way(db,provider,1)
        old={'status':'stopped','why':wait['message']} if wait else side(case,entry,provider,chosen(db,entry.id,p.get('flow') or None),think,stop)
        if stop():old={'status':'stopped','why':'已取消'}
    trial=outcome(entry,text,new,user_id,job.id,model=provider.model,before={k:old.get(k) for k in ('version','scope','status','why','seconds','omitted')} if old else None)
    row=db.scalar(select(PromptVersion).where(PromptVersion.id==p['version_id']).with_for_update().execution_options(populate_existing=True))
    if row and row.status=='draft':row.trial=trial
    return {'status':'done','model':provider.model,'draft':new,'active':old,'evidence':len(case.evidence.get('items',[]))}
