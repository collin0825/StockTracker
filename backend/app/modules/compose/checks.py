"""Before a flow is put to use: is there time for all its AI steps before the message goes out, and do the limits of the models
and of the roles allow as many calls as it needs in a day? Both are told beforehand, instead of a report that is missing half.

One model at home does one thing at a time, so the steps add up even inside a layer.
"""
from collections import Counter
from datetime import timedelta
from statistics import median
from sqlalchemy import select
from ...core import quota
from ...db import now
from ...flow_steps import thinking
from ...models import Agent,Provider,Schedule,Usage,WorkflowEvent
from ..prompts import service as P
from . import layout as L

TYPICAL,SLOW=90,180      # seconds, for a model that has no record yet
ENOUGH=3                 # records, before they are believed
PROGRAM=10               # a step without a model, and writing the report itself
ANSWERED=('ok','truncated','invalid_output','invalid_claims','invalid_evidence','timeout')
FLOW_AGENTS=('A3','A6')


def paces(db,provider_ids):
    """{(model, thinking): (typical, slow, records)} from what it really took lately."""
    out={}
    for pid in provider_ids:
        rows=db.execute(select(Usage.duration_ms,Usage.detail['thinking_enabled'].as_boolean()).where(Usage.provider_id==pid,Usage.status.in_(ANSWERED),Usage.agent_id.in_(FLOW_AGENTS)|Usage.agent_id.like('R%'),Usage.duration_ms>0,Usage.created_at>=now()-timedelta(days=60)).order_by(Usage.created_at.desc()).limit(60)).all()
        for think in (False,True):
            took=[ms/1000 for ms,t in rows if bool(t)==think][:20]
            typical=median(took) if len(took)>=ENOUGH else TYPICAL;out[pid,think]=(round(typical),round(max(*took,typical*1.5)) if len(took)>=ENOUGH else SLOW,len(took))
    return out


def asked(db,step,route):
    """The models a step asks in the worst case, in order: [(model, thinking)]. None when the role is off or has no model."""
    agent=db.get(Agent,step.agent)
    if not agent or not agent.enabled or not agent.llm_enabled:return []
    think=thinking(route,step);mode=(route or {}).get('llm_mode')
    models=[agent.provider_id] if not route else [route.get(k) for k,modes in (('local_provider_id',('local_only','local_then_cloud')),('cloud_provider_id',('cloud_only','local_then_cloud'))) if mode in modes]
    return [(pid,t) for pid in models if pid for t in ((True,False) if think else (False,))]   # thinking too long is tried again without


def time_of(db,flow,layout):
    chosen=[(s,asked(db,s,L.route_of(db,flow,s,layout))) for s,_ in L.steps(db,layout) if s.kind=='ai'];pace=paces(db,{pid for _,x in chosen for pid,_ in x});rows={}
    for step,models in chosen:
        first=pace[models[0]] if models else (0,0,0)
        rows[step.id]={'typical':first[0],'slow':sum(pace[x][1] for x in models),'records':first[2]}
    extra=PROGRAM*(sum(s.kind=='program' for s,_ in L.steps(db,layout))+int(layout['summary']));c=flow.config
    room=(c.get('delivery_minutes',40) if layout['send'] else c.get('deadline_minutes',50))-c.get('collection_minutes',10)
    slow=sum(x['slow'] for x in rows.values())+extra
    return {'steps':rows,'typical':sum(x['typical'] for x in rows.values())+extra,'slow':slow,'available':room*60,'enough':slow<=room*60,'summary':reserve(rows)}


def reserve(rows):
    """Seconds the summary needs for itself."""
    return max(45,rows.get('report',{}).get('slow',0)+PROGRAM*2)


def calls_of(db,flow,layout):
    """What one run of a flow asks for at most: (by model, by role)."""
    models,roles=Counter(),Counter()
    for step,_ in L.steps(db,layout):
        if step.kind!='ai':continue
        for pid,_ in asked(db,step,L.route_of(db,flow,step,layout)):models[pid]+=1;roles[step.agent]+=1
    return models,roles


def _others(db,pid):
    """The most calls in a day that something else made of this model lately."""
    days=Counter();since=now()-timedelta(days=7)
    for at,aid in db.execute(select(Usage.created_at,Usage.agent_id).where(Usage.provider_id==pid,Usage.created_at>=since,quota.REAL)):
        if aid not in FLOW_AGENTS and not aid.startswith('R'):days[at.astimezone(quota.TZ).date()]+=1
    return max(days.values(),default=0)


def limits(db,flow,layout):
    """Every limit this flow has a part in, with what all flows together need of it on their busiest day."""
    each={};mine=calls_of(db,flow,layout);days=[(Counter(),Counter()) for _ in range(7)]
    for s in db.scalars(select(Schedule).where(Schedule.enabled.is_(True),Schedule.event_id.is_not(None))):
        other=db.get(WorkflowEvent,s.event_id)
        if other.id!=flow.id and not other.enabled:continue
        if other.id not in each:each[other.id]=mine if other.id==flow.id else calls_of(db,other,L.current(db,other))
        for d in s.weekdays:
            for total,part in zip(days[d],each[other.id]):total.update(part)
    out=[]
    for kind,n,table in (('model',0,Provider),('role',1,Agent)):
        for key,one in mine[n].items():
            row=db.get(table,key);most=max(max(d[n][key] for d in days),one);others=_others(db,key) if kind=='model' else 0
            limit=row.daily_calls if kind=='model' else int(row.config.get('max_calls',4))
            # Room for one more run by hand on the same day.
            out.append({'kind':kind,'id':key,'name':row.name,'limit':limit,'needed':most+others,'enough':most+others<=limit,'raise_to':most+others+one,'can_raise':kind=='role' or row.is_free})
    return out


def raise_limits(db,rows):
    """As much as is needed. Of a model that costs money only an administrator can say how often it may be asked."""
    changed=[]
    for x in rows:
        if x['enough'] or not x['can_raise']:continue
        if x['kind']=='model':db.get(Provider,x['id']).daily_calls=x['raise_to']
        else:
            agent=db.get(Agent,x['id']);agent.config={**agent.config,'max_calls':x['raise_to']}
        changed.append(x)
    db.flush();return changed


def minutes(seconds):return f'{seconds/60:.0f}' if seconds>=600 else f'{seconds/60:.1f}'.removesuffix('.0')


def drafts(db,flow,layout):
    """New texts for the AI steps of a layout that are not in use yet, for one to be put to use together with it. `required`: a
    new role has nothing else to work with. `also`: other flows that would get the text as well."""
    out=[];others=[(x,{s.id for s,_ in L.steps(db,L.current(db,x))}) for x in db.scalars(select(WorkflowEvent).where(WorkflowEvent.id!=flow.id).order_by(WorkflowEvent.name))]
    for step,_ in L.steps(db,layout):
        if step.kind!='ai' or not (row:=P.pending(db,step.prompt,flow.id)):continue
        trial=row.trial or {};mark=P.fingerprint(P.entry_of(db,step.prompt),row.text)
        out.append({'step':step.id,'name':step.name,'prompt':step.prompt,'version_id':row.id,'version':row.version,'scope':row.scope,'note':row.note,'required':not P.begun(db,step.prompt,flow.id),'passed':P.passed(db,row),
            'trial':{**{k:trial.get(k) for k in ('status','at','why','seconds')},'outdated':trial.get('fingerprint')!=mark} if trial else None,
            'also':[] if row.scope else [{'id':x.id,'name':x.name} for x,steps in others if step.id in steps and not P.one(db,step.prompt,x.id,'active')]})
    return out


def check(db,flow,layout):
    """Everything somebody should know about a layout before it is used."""
    waiting=drafts(db,flow,layout);wrong=L.problems(db,layout)+['「'+s.name+'」沒有可以使用的 prompt，請先寫好草稿' for s,_ in L.steps(db,layout) if s.kind=='ai' and not P.begun(db,s.prompt,flow.id) and s.id not in {x['step'] for x in waiting}];notes=L.notices(db,layout);rows=time_of(db,flow,layout);calls=limits(db,flow,layout);ask=[]
    if not rows['enough']:ask.append(f"最慢需要 {minutes(rows['slow'])} 分鐘，但資料截止到{'寄出' if layout['send'] else '最後期限'}只有 {minutes(rows['available'])} 分鐘。來不及的角色會被跳過，彙整仍會準時開始")
    for x in calls:
        if not x['enough']:ask.append(('模型' if x['kind']=='model' else '角色')+f"「{x['name']}」一天需要 {x['needed']} 次呼叫，目前 24 小時上限是 {x['limit']} 次，超過的步驟不會執行"+('' if x['can_raise'] else '；這是付費模型，上限要到模型設定自己調整'))
    return {'problems':wrong,'notices':notes,'drafts':waiting,'time':rows,'limits':calls,'questions':ask,'can_raise':any(not x['enough'] and x['can_raise'] for x in calls),'ai_steps':len(rows['steps']),'max_ai':L.MAX_AI}
