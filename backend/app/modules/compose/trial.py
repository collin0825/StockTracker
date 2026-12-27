"""Trying out one block, or all steps of a flow one after the other, without anything of it counting.

Nothing is downloaded, sent or kept as a report; roles do not count as having worked, and the calls are those for trials
(llm.TRIAL_CALLS). Only a free model at home is asked. What was found is only in the result of the job, which only the
person who started it can read; the version and the role keep whether it passed, and how long it took. A trial gives way
to the flows: it does not start while one needs the model or is about to, and stops when one begins.

Everything is as it would be once the flow is put to use, drafts of prompts included: a draft that passes here has passed its
trial, like one that was tried on its own.
"""
from datetime import timedelta
from time import monotonic
from types import SimpleNamespace
from fastapi import HTTPException
from sqlalchemy import select
from ...core import rls
from ...db import now
from ...flow_steps import BY_ID,Handed,before,quality_result,screen_result,thinking,tokens
from ...llm import RULES,TRIAL_CALLS
from ...llm_routing import tries
from ...models import Agent,Job,Provider,StepResult
from ...step_output import readable
from ..prompts.catalogue import entry as entry_of
from ..prompts.models import PromptVersion
from ..prompts.progress import STOPPED,going_on,told,watch
from ..prompts.service import built,chosen,pending
from ..prompts.trial import NOT_REACHED,QUEUE,at_home,calls_left,in_the_way,outcome
from . import checks
from . import layout as L
from .models import FlowVersion,ResearchRole
from .questions import NothingNew,about_digest,about_role,about_summary,snapshot

KIND='flow_trial'
FRESH=timedelta(days=2)


def model_for(db,step,route):
    """The model at home a step would ask, or another free one there."""
    agent=db.get(Agent,step.agent);wanted=[(route or {}).get('local_provider_id'),agent.provider_id if agent else None]
    return next((p for pid in wanted if pid and at_home(p:=db.get(Provider,pid))),None) or next((p for p in db.scalars(select(Provider).where(Provider.kind=='ollama').order_by(Provider.daily_calls,Provider.name)) if at_home(p)),None)


def plan(db,flow,layout,only=None):
    """The AI steps a trial asks, with their model: [(step, layer, route, provider)]"""
    return [(s,n,route,model_for(db,s,route)) for s,n in L.steps(db,layout) if s.kind=='ai' and only in (None,s.id) for route in [L.route_of(db,flow,s,layout)]]


def outlook(db,flow,layout,only=None):
    """Whether it could start now, before somebody presses the button: how many calls, how long, and what is in the way."""
    asked=plan(db,flow,layout,only);left=calls_left(db);out={'calls':len(asked),'left':left,'typical':0,'slow':0,'model':None,'wait':None};no=lambda text:{**out,'wait':{'message':text,'until':None}}
    if not asked:return no('這裡沒有 AI 步驟，不需要試跑')
    if any(p is None for *_,p in asked):return no('試跑只用家裡的免費模型，目前沒有已啟用的')
    pace=checks.paces(db,{p.id for *_,p in asked});took=[pace[p.id,thinking(route,s)] for s,_,route,p in asked]
    out|={'model':asked[0][3].model,'typical':sum(x[0] for x in took),'slow':sum(x[1] for x in took)}
    if left<len(asked):return no(f'24 小時內最多試跑 {TRIAL_CALLS} 次模型呼叫，剩下 {left} 次，這次需要 {len(asked)} 次')
    if going_on(db):return no('已經有一個試跑正在進行，完成後再試')
    return {**out,'wait':in_the_way(db,asked[0][3],1,out['typical'])}


def start(db,flow,layout,user_id,only=None,version_id=None):
    look=outlook(db,flow,layout,only)
    if look['wait']:raise HTTPException(429 if look['left']<look['calls'] else 409,look['wait']['message'])
    from ...workflows import enqueue
    job=enqueue(db,KIND,{'user_id':user_id,'flow':flow.id,'layout':layout,'only':only,'version_id':version_id},queue=QUEUE,priority=5,deadline=now()+timedelta(minutes=20));job.max_attempts=1
    return job


# ---------- the trial itself ----------

def _row(step,name,output,evidence=(),model='',user_id=None):return SimpleNamespace(step=step,name=name,output=output,evidence=list(evidence),model=model,user_id=user_id,status=output['status'])


def _program(db,step,cutoff,user_id):
    """What the program itself would hand over: read, not worked out again."""
    from ...workflows import quality
    if step.id=='quality':return _row(step.id,step.name,quality_result(step.name,quality(db,cutoff)))
    if step.id=='screen':
        from ...strategy_reports import report_section
        return _row(step.id,step.name,screen_result(step.name,report_section(db,cutoff,user_id)[1]['strategies']),user_id=user_id)
    return None


def _earlier(db,flow_id,steps,user_id):
    """For one block alone: the newest results of the steps above it, from a trial of the same person or from a real run."""
    found={}
    for r in db.scalars(select(StepResult).join(Job,Job.id==StepResult.job_id).where(StepResult.step.in_(steps),StepResult.status=='ok',StepResult.created_at>=now()-FRESH,Job.payload['event_id'].astext==flow_id).order_by(StepResult.created_at)):
        if r.user_id in (None,user_id):found[r.step]=(r.created_at,_row(r.step,r.name,r.output,r.evidence,r.model,r.user_id))
    for job in db.scalars(select(Job).where(Job.kind==KIND,Job.payload['user_id'].astext==user_id,Job.payload['flow'].astext==flow_id,Job.updated_at>=now()-FRESH).order_by(Job.updated_at)):
        for x in (job.result or {}).get('steps',[]):
            if x['step'] in steps and x['status']=='passed' and (x['step'] not in found or found[x['step']][0]<job.updated_at):found[x['step']]=(job.updated_at,_row(x['step'],x['name'],x['output'],x.get('evidence',[]),x.get('model','')))
    return {k:v[1] for k,v in found.items()}


def _prompt(db,step,flow):
    """(what the step is told, the draft it comes from or None)"""
    row=pending(db,step.prompt,flow.id);return (built(entry_of(db,step.prompt),row),row) if row else (chosen(db,step.prompt,flow.id),None)


def _question(db,flow,step,layout,prompt,rows,lost,shape,cutoff,user_id):
    """The same as in a real run (workflows.py, run.py), about what is known right now."""
    from ...holiday_digest import gather_holiday,is_holiday_flow,news_window
    from ...workflows import gather
    above=[x for x in before(shape,step.id)];handed=Handed([rows[x['id']] for x in above if x['id'] in rows],[{'role':x['name'],'why':lost[x['id']]} for x in above if x['id'] in lost])
    holiday=is_holiday_flow(db,flow.id)
    if step.id=='digest':
        since,exclude,_,_=news_window(db,user_id,cutoff,skip_same_day_flow=flow.id) if holiday else (None,(),None,False)
        return about_digest(db,cutoff,step.name,prompt,since=since,exclude=exclude,holiday=holiday),handed
    if step.id=='report':
        if holiday:
            found=gather_holiday(db,cutoff,user_id,handed.results,manual=True,flow_id=flow.id)
            if not found.has_updates:raise NothingNew(step.name)
            return about_summary(found,user_id,handed,prompt,True),handed
        return about_summary(gather(db,cutoff,user_id),user_id,handed,prompt,True),handed
    return about_role(db,cutoff,user_id,snapshot(db.get(ResearchRole,step.id),step.name,layout),handed,prompt),handed


def ask(step,question,provider,think,stop):
    """One step: what came back, and whether the checks let it through."""
    seen={};began=monotonic();done=[]
    try:
        out,done=tries(step.agent,question.evidence,provider_id=provider.id,local_only=True,output_model=question.output,system_prompt=question.prompt,think=think,tokens=tokens(think),trace=seen,stop=stop);out=question.whole(out);result=question.result(out);status,why='passed',''
    except ValueError as exc:
        result=out=None;why=getattr(exc,'why',str(exc));done=getattr(exc,'done',[]);status='blocked' if seen.get('status') not in NOT_REACHED|{None} else 'unreachable'
    return {'status':status,'why':why,'output':result,'answer':out,'evidence':question.behind(result) if result else [],'text':'' if result else readable(seen.get('text','')),'rule':'' if result else RULES.get(seen.get('status'),''),'words':[] if result else seen.get('words',[]),'seconds':round(monotonic()-began,1),'model':provider.model,'think':think,'again':len(done)>1,
        'again_kind':('no_think' if len(done)>1 and done[-2].get('think') and done[-1].get('think') is False else 'rewrite') if len(done)>1 else '',
        'trimmed':seen.get('trimmed',[]) if result else [],
        'given':seen.get('given',0),'omitted':seen.get('omitted',0),'left_out':seen.get('left_out',{}),'shortened':seen.get('shortened',0),'version':question.prompt.ref['version']}


def run(db,job):
    """Never fails because of a model: that is what one wants to find out."""
    from ...models import WorkflowEvent
    p=job.payload;layout=p['layout'];only=p.get('only');user_id=p['user_id'];flow=db.get(WorkflowEvent,p['flow']);out={'status':'running','steps':[],'only':only};stop=watch(job.id);tried={}
    if not flow:return {**out,'status':'stopped','message':'這個流程已經刪除'}
    listed=L.steps(db,layout);shape=[{'id':s.id,'name':s.name,'kind':s.kind,'layer':n} for s,n in listed];asked={s.id:(route,provider) for s,_,route,provider in plan(db,flow,layout,only)};cutoff=now();rows={};lost={};order=[s for s,_ in listed if s.id in asked]
    if only:rows=_earlier(db,flow.id,[x['id'] for x in before(shape,only)],user_id)
    for step,layer in listed:
        if only and step.id!=only or step.kind in ('download','send'):continue
        base={'step':step.id,'name':step.name,'kind':step.kind,'layer':layer}
        if step.kind=='program':
            row=_program(db,step,cutoff,user_id)
            if row:rows[step.id]=row;out['steps'].append({**base,'status':'passed','why':'','output':row.output,'seconds':0})
            continue
        route,provider=asked[step.id]
        if wait:=in_the_way(db,provider,1):return finished(db,job,{**out,'status':'stopped','message':wait['message']},tried)
        told(job.id,out,step.id,step.name,order.index(step)+1,len(order));prompt,draft=_prompt(db,step,flow)
        if draft:tried[step.id]=(draft.id,draft.text)
        try:
            with rls.only(db,user_id):question,handed=_question(db,flow,step,layout,prompt,rows,lost,shape,cutoff,user_id)
        except NothingNew as exc:one={'status':'passed','why':str(exc),'output':exc.output,'evidence':[],'seconds':0};handed=Handed()
        except ValueError as exc:one={'status':'blocked','why':getattr(exc,'why',str(exc)),'output':None,'seconds':0};handed=Handed()
        else:one=ask(step,question,provider,thinking(route,step),stop)
        if stop():return finished(db,job,{**out,**STOPPED},tried)
        out['steps'].append({**base,**one,'draft':draft.id if draft else None,'read':[x.name for x in handed.results],'absent':[x['role'] for x in handed.absent]})
        if one['output']:rows[step.id]=_row(step.id,step.name,one['output'],one['evidence'],one.get('model',''),question.user_id if one.get('model') else None)
        else:lost[step.id]=one['why']
    return finished(db,job,{**out,'status':'done'},tried)


def finished(db,job,result,texts):
    """The version, or the role when only its block was tried, keeps how it went, and so does every draft of a prompt that was
    asked: nothing of what a model wrote. `texts`: {step: (draft, its text at that moment)}"""
    p=job.payload;tried=[x for x in result['steps'] if x['kind']=='ai'];passed=result['status']=='done' and all(x['status']=='passed' for x in tried)
    note={'status':'passed' if passed else 'blocked' if result['status']=='done' else result['status'],'at':now().isoformat(),'by':p['user_id'],'job_id':job.id,'steps':[{k:x.get(k) for k in ('step','name','status','why','seconds','model','think','again')} for x in tried]}
    if p.get('only') and (role:=db.get(ResearchRole,p['only'])):role.trial=note
    elif not p.get('only') and p.get('version_id'):
        row=db.scalar(select(FlowVersion).where(FlowVersion.id==p['version_id']).with_for_update().execution_options(populate_existing=True))
        if row and row.layout==p['layout']:row.trial=note
    for x in tried:
        if x['step'] not in texts or not x.get('model') or x['status']=='unreachable':continue   # the model never saw it
        vid,text=texts[x['step']];row=db.scalar(select(PromptVersion).where(PromptVersion.id==vid).with_for_update().execution_options(populate_existing=True))
        if row and row.status=='draft' and row.text==text:row.trial=outcome(entry_of(db,row.prompt),text,x,p['user_id'],job.id,model=x.get('model',''),flow=p['flow'])
    return {**result,'passed':passed}
