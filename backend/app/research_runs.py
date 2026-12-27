"""The daily research as a person sees it: flows with their steps, what each run did, and when the next one is.

A run is one start of a flow. Its number, its steps and the step each job belongs to are in the payload of the jobs
(agent_schedule.py), so all of this is worked out from what the jobs really did. Jobs from before that have no number;
they are not listed as runs, but still count for when a role last worked.
"""
from collections import Counter
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from sqlalchemy import String,and_,func,literal_column,or_,select
from .agent_schedule import collects
from .config import settings
from .connectors import HISTORY,api_key,config_adapter
from .core.catchup import TZ
from .db import now
from .flow_steps import AI_OFF,BY_ID,OF_ROLE,thinking
from .llm import RULES,claim_tags,strip_markers
from .modules.compose import layout as L
from .models import Agent,AppSetting,Job,Provider,Report,Schedule,Source,StepResult,WorkflowEvent
from .runtime import llm_flags
from .scheduler import planned_times
from .step_output import readable
from .workflows import report_owner

RUNS=30             # listed at most
RUN=literal_column("(jobs.payload ->> 'run_id')",String)   # as the index has it
LOOK_AHEAD=timedelta(days=15)   # over the longest holidays
FINISHED=('succeeded','failed','expired','cancelled')
# The more to the left, the more it says about several steps together.
WEIGHT=('running','waiting','failed','expired','cancelled','partial','fallback','ok','skipped','never')
EXPIRED='超過最後期限還沒輪到，所以沒有執行'
NO_TIME='前面的步驟用掉了時間，還沒輪到就要彙整，所以沒有執行'
ERRORS={'工作租約到期且已達重試上限':'執行到一半中斷（程式重新啟動或等太久），重試後仍沒有完成','依賴工作不存在':'前面的步驟不見了，所以沒有執行'}


def iso(value):return value.isoformat() if value else None


def clock(value):return value.astimezone(TZ).strftime('%H:%M')


# ---------- one step of one run ----------

def reason(job):
    """Why a job did not do its work, for somebody who does not read logs."""
    if job.status=='expired':return NO_TIME if job.payload.get('finish_by') and job.kind!='report' else EXPIRED
    if job.status=='cancelled':return '有人取消了這個工作'
    if job.error.startswith('工作失敗：'):return '程式發生沒有預期的錯誤（'+job.error.removeprefix('工作失敗：')+'）'
    return ERRORS.get(job.error,job.error)


def state_of(jobs,stamp):
    """(state, notes) of the jobs that make up one step."""
    count=Counter(j.status for j in jobs);open_=[j for j in jobs if j.status in ('pending','running')];good=count['succeeded']
    if open_:
        # A source that is only allowed to be asked again later does not keep the flow waiting.
        later=[j for j in open_ if j.status=='pending' and j.error and j.scheduled_at>stamp+timedelta(minutes=1)]
        if later and len(later)==len(open_) and len(open_)<len(jobs):return 'partial',[{'what':'','why':f'{len(later)} 個來源要等到 {clock(max(j.scheduled_at for j in later))} 才能再下載，這次先用已有的資料'}]
        return ('running' if count['running'] or len(open_)<len(jobs) else 'waiting'),[]
    if good==len(jobs):
        why=next((j.result.get('why') for j in jobs if j.result.get('why')),'')
        return ('fallback',[{'what':'','why':why}]) if why else ('ok',[])
    return ('partial' if good else next(s for s in ('failed','expired','cancelled') if count[s])),[{'what':j.payload.get('source_id',''),'why':reason(j)} for j in jobs if j.status!='succeeded']


def started(job):
    value=job.payload.get('started_at');return datetime.fromisoformat(value) if value else None


NO_WORK={'news':'這個流程沒有選新聞來源，只整理已經收到的新聞'}


def nothing_done(step,run,jobs):
    """Why a step of the flow has no job at all."""
    if step.get('off'):return '這個角色已經關閉'
    if step['kind']=='send':
        if run['trigger']=='manual':return '手動執行只整理，不會寄出'
        if run.get('quiet'):return '補跑時已經收盤，報告只留在網站'
        return '沒有人開啟 Telegram 的報告通知'
    return NO_WORK.get(step['id'],'這次沒有要做的事')


def attempt_view(x,mine):
    """One time a model was asked. What it wrote, when that was refused, is told like any other result: not to somebody else
    when it is about a watchlist."""
    ranks,has_num=claim_tags(x.get('words')) if x.get('check')=='invalid_claims' else ([],False)
    return {**{k:x.get(k) for k in ('location','think','status','error','why','seconds','given','shortened')},
        'left_out':[{'name':k,'count':n} for k,n in sorted((x.get('left_out') or {}).items(),key=lambda x:-x[1])],
        **({'check':x['check'],'rule':RULES[x['check']]} if x.get('check') else {}),
        **({'claim_ranks':ranks,'claim_numbers':has_num} if x.get('check')=='invalid_claims' else {}),
        **({'trimmed':x['trimmed']} if x.get('trimmed') else {}),
        **({'removed_words':x['removed_words']} if mine and x.get('removed_words') else {}),
        **({'said':strip_markers(readable(x['said'])),'words':x.get('words',[])} if mine and x.get('said') else {})}


def step_view(step,run,jobs,stamp,names,kept=None,user_id=None):
    view={'id':step['id'],'name':step['name'],'kind':step['kind'],'agent':step['agent'],'layer':step.get('layer'),'ai':step['kind']=='ai'}
    if not jobs:return {**view,'state':'skipped','notes':[{'what':'','why':nothing_done(step,run,jobs)}],'started_at':None,'ended_at':None,'seconds':None,'jobs':{}}
    # The job that adds up the downloads always succeeds and says nothing about them.
    work=[j for j in jobs if j.kind!='agent_run'] if step['kind']=='download' else jobs
    state,notes=state_of(work or jobs,stamp)
    if step['kind']=='download' and not work and state=='ok':notes=[{'what':'','why':'沒有要下載的來源'}]
    for x in notes:x['what']=names.get(x['what'],x['what'])
    begun=[t for j in jobs if (t:=started(j))];ended=max(j.updated_at for j in jobs) if begun and all(j.status in FINISHED for j in jobs) else None
    result={**view,'state':state,'notes':notes[:12],'started_at':iso(min(begun)) if begun else None,'ended_at':iso(ended),'seconds':round((ended-min(begun)).total_seconds(),1) if ended else None,'jobs':dict(Counter(j.status for j in work))}
    if not kept:return result
    if kept.status in ('failed','skipped') and state!='running':result|={'state':kept.status,'notes':[{'what':'','why':kept.why}]}
    # A second try succeeded (without thinking, or after rewriting on validation failure): worth knowing.
    if len(kept.attempts)>1 and kept.attempts[-1].get('status')=='ok':
        prev=kept.attempts[-2]
        result['again']=prev.get('why','')
        result['again_kind']='no_think' if (prev.get('think') and kept.attempts[-1].get('think') is False) else 'rewrite'
    if kept.attempts and kept.attempts[-1].get('trimmed'):result['trimmed']=kept.attempts[-1]['trimmed']
    mine=kept.user_id in (None,user_id)
    if view['ai']:result|={'model':kept.model,'prompt':kept.prompt,'model_seconds':float(kept.seconds),'attempts':[attempt_view(x,mine) for x in kept.attempts]}
    return {**result,'output':kept.output} if mine else result


# ---------- runs ----------

def overall(steps):
    states={s['state'] for s in steps if s['state']!='skipped'}
    if states&{'running','waiting'}:return 'waiting' if states=={'waiting'} else 'running'
    lost={'failed','expired'}
    if not states or states=={'ok'}:return 'ok'
    if states=={'cancelled'}:return 'cancelled'
    main=[s['state'] for s in steps if s['id'] in ('report','send') and s['state']!='skipped'] or list(states)
    if set(main)&lost and not set(main)&{'ok','fallback'}:return 'failed'
    return 'partial' if states&(lost|{'partial','cancelled'}) else 'fallback'


def report_of(db,jobs,user_id):
    """The report of the run, for the person it was written for."""
    for job in jobs:
        if job.payload.get('user_id') or job.kind not in ('report','send_report'):continue
        row=db.get(Report,job.result.get('report_id') or job.id)   # a message that came first wrote its own (workflows.py)
        if row and report_owner(db,row)==user_id:return {'id':row.id,'title':row.title,'status':row.status}
    return None


def run_view(db,run_id,jobs,user_id,stamp,names):
    run=next((j.payload['run'] for j in jobs if j.payload.get('run')),None) or {'name':'','trigger':'manual','planned':iso(jobs[0].created_at),'steps':[]}
    kept={x.step:x for x in db.scalars(select(StepResult).where(StepResult.run_id==run_id))}
    steps=[step_view(s,run,[j for j in jobs if j.payload.get('step')==s['id']],stamp,names,kept.get(s['id']),user_id) for s in run['steps']]
    ended=max((s['ended_at'] for s in steps if s['ended_at']),default=None);state=overall(steps)
    return {'id':run_id,'flow_id':next((j.payload.get('event_id') for j in jobs if j.payload.get('event_id')),None),'name':run['name'],'version':run.get('version'),'trigger':run['trigger'],'planned_at':run['planned'],
        'started_at':iso(min(j.created_at for j in jobs)),'ended_at':None if state in ('running','waiting') else ended,'state':state,'steps':steps,'report':report_of(db,jobs,user_id)}


def source_names(db):return dict(db.execute(select(Source.id,Source.name)).all())


def jobs_of(db,*run_ids):
    found={x:[] for x in run_ids}
    for job in db.scalars(select(Job).where(RUN.in_(run_ids)).order_by(Job.created_at,Job.id)):found[job.payload['run_id']].append(job)
    return found


def runs(db,user_id,flow=None,limit=RUNS,stamp=None):
    """The newest first."""
    q=select(RUN).select_from(Job).where(RUN.is_not(None))
    if flow:q=q.where(Job.payload['event_id'].astext==flow)
    ids=list(db.scalars(q.group_by(RUN).order_by(func.max(Job.created_at).desc()).limit(limit)));found=jobs_of(db,*ids);names=source_names(db)
    return [run_view(db,rid,found[rid],user_id,stamp or now(),names) for rid in ids]


def one_run(db,run_id,user_id,stamp=None):
    jobs=jobs_of(db,run_id)[run_id]
    return run_view(db,run_id,jobs,user_id,stamp or now(),source_names(db)) if jobs else None


def last_sent(db,flow,user_id):
    """Whether a model had a part in the last message of a flow, or what kept it from that. For the owner of the reports: everybody
    else always gets the version of the program."""
    job=db.scalar(select(Job).where(Job.kind=='send_report',Job.status=='succeeded',RUN.is_not(None),Job.payload['event_id'].astext==flow.id,Job.payload['user_id'].astext.is_(None)).order_by(Job.updated_at.desc()).limit(1))
    if not job:return None
    rid=job.payload['run_id'];jobs=jobs_of(db,rid)[rid];asked=next((j for j in jobs if j.kind=='report' and not j.payload.get('user_id')),None);kept=db.scalar(select(StepResult).where(StepResult.run_id==rid,StepResult.step=='report'))
    row=db.get(Report,job.id) or asked and db.get(Report,(asked.result or {}).get('report_id') or asked.id);ai=bool(row and row.status=='ai_reviewed');why='';last={}
    if not ai:
        name=BY_ID['report'].name
        if not asked:why=f'這個流程沒有「{name}」' if not any(s['id']=='report' for s in job.payload['run']['steps']) else f'「{name}」的角色已經關閉'
        elif row and row.id==job.id:why=f'寄出的時候「{name}」還沒有完成'+('：'+reason(asked) if asked.status in ('failed','expired','cancelled') else '')
        elif kept:why=kept.why;last=next((x for x in reversed(kept.attempts) if x.get('check')),{})
        why=why or '沒有問模型'
    mine=kept is not None and kept.user_id in (None,user_id)
    return {'at':iso(job.updated_at),'run_id':rid,'expected':bool(asked) and (ai or kept is not None or asked.status!='succeeded'),'report_id':row.id if row and report_owner(db,row)==user_id else None,'ai':ai,'why':why,'rule':RULES.get(last.get('check'),''),'words':last.get('words',[]) if mine else []}


# ---------- when a role last worked ----------

OTHER_WORK={'A9':('ledger_classify',),'A10':('wealth_ask','rag_ask'),'A11':('reminder_read','ledger_receipt_read','ledger_statement_read')}


def last_work(db,aid,stamp):
    """From the jobs, whoever started them: state, time and a note."""
    p=Job.payload;scheduled=p['scheduled_agent'].astext==aid;by_hand=and_(Job.kind=='agent_run',p['agent_id'].astext==aid)
    which={'A3':or_(scheduled,by_hand,Job.kind=='event_digest'),'A6':or_(scheduled,by_hand,and_(Job.kind=='report',p['force_rules'].as_boolean().is_not(True))),'A7':or_(scheduled,Job.kind=='send_report')}.get(aid,or_(scheduled,by_hand))
    if aid in OTHER_WORK:which=or_(Job.kind.in_(OTHER_WORK[aid]),by_hand)
    job=db.scalar(select(Job).where(which,Job.status!='pending').order_by(Job.created_at.desc()).limit(1))
    if not job:return None
    if not job.payload.get('run_id'):
        state,notes=state_of([job],stamp)
        if state=='ok' and (job.result.get('partial') or job.result.get('status')=='failed'):state='partial' if job.result.get('partial') else 'failed'
        return {'state':state,'at':job.updated_at,'note':notes[0]['why'] if notes else ''}
    jobs=[j for j in jobs_of(db,job.payload['run_id'])[job.payload['run_id']] if j.payload.get('scheduled_agent')==aid];run=next((j.payload['run'] for j in jobs if j.payload.get('run')),{'steps':[]})
    steps=[step_view(s,run,mine,stamp,{}) for s in run['steps'] if s['agent']==aid and (mine:=[j for j in jobs if j.payload.get('step')==s['id']])]
    if not steps:return None
    worst=min(steps,key=lambda s:WEIGHT.index(s['state']))
    return {'state':worst['state'],'at':max(j.updated_at for j in jobs),'note':worst['notes'][0]['why'] if worst['notes'] else ''}


def role_view(db,agent,stamp=None):
    """The fields of before (last_run_at, last_status) keep their names, but say what really happened."""
    last=last_work(db,agent.id,stamp or now())
    if last and agent.last_run_at and agent.last_run_at>last['at'] and agent.last_status in ('ok','error'):last=None   # done by hand since, or in an old release
    if last:return {'last_run_at':iso(last['at']),'last_status':last['state'],'last_note':last['note']}
    return {'last_run_at':iso(agent.last_run_at),'last_status':'failed' if agent.last_status=='error' else agent.last_status,'last_note':''}


# ---------- flows ----------

def models_for(db,flow,step,layout=None):
    route=L.route_of(db,flow,step,layout);return models_of(db,db.get(Agent,step.agent),route,thinking(route,step))


def models_of(db,agent,route,think):
    """Which model is really asked, in what order, or why none."""
    mode=(route or {}).get('llm_mode')
    wanted=[(route or {}).get(k) for k in ('local_provider_id','cloud_provider_id') if mode in {'local_provider_id':('local_only','local_then_cloud'),'cloud_provider_id':('cloud_only','local_then_cloud')}[k]] if route else [agent.provider_id if agent else None]
    rows=[{'id':x.id,'name':x.name,'model':x.model,'local':x.kind=='ollama','enabled':x.enabled} for pid in wanted if pid and (x:=db.get(Provider,pid))];flags=llm_flags(db)['enabled']
    for x in rows:x['usable']=x['enabled'] and bool(x['model']) and (x['local'] and bool(route) or flags)
    why=('這個角色已經關閉' if not agent or not agent.enabled else AI_OFF if not agent.llm_enabled else '還沒有選模型' if not rows
        else '' if any(x['usable'] for x in rows) else '選的模型沒有啟用，或全站的 AI 已關閉')
    return {'mode':mode or 'default','models':rows,'why_none':why,'think':think}


def moments(flow,at):
    """Clock times of one start: from the minutes of the flow."""
    h,m=int(at[:2]),int(at[3:]);c=flow.config
    def plus(key,default):n=(h*60+m+c.get(key,default))%1440;return f'{n//60:02d}:{n%60:02d}'
    return {'start':at,'cutoff':plus('collection_minutes',10),'send':plus('delivery_minutes',40) if 'A7' in flow.agent_ids or not flow.agent_ids else None,'deadline':plus('deadline_minutes',50)}


def engine(db):
    row=db.get(AppSetting,'scheduler');return (row.value if row else {}).get('enabled',settings().scheduler_enabled)


def next_time(db,schedule,stamp):
    """When it starts next, or None. The clock of the machine decides, not the pause of the whole engine."""
    return min((t for t in planned_times(db,schedule)(stamp,stamp+LOOK_AHEAD) if t>stamp),default=None)


def flows(db,user_id,stamp=None):
    from .market_clock import post_us_close_time
    stamp=stamp or now();schedules=list(db.scalars(select(Schedule).where(Schedule.event_id.is_not(None)).order_by(Schedule.time)));sources=list(db.scalars(select(Source).where(Source.enabled.is_(True))));off={x.id for x in db.scalars(select(Agent).where(Agent.enabled.is_(False)))}
    out=[]
    for flow in db.scalars(select(WorkflowEvent).order_by(WorkflowEvent.name)):
        times=[];archived=[]
        for s in schedules:
            if s.event_id!=flow.id:continue
            if s.config.get('archived'):archived.append(s);continue
            at=post_us_close_time(stamp.astimezone(ZoneInfo(s.timezone)).date(),s.config.get('us_close_offset_minutes',15)) if s.config.get('after_us_close') else s.time
            coming=next_time(db,s,stamp) if s.enabled and flow.enabled else None
            times.append({'schedule_id':s.id,'name':s.name,'enabled':s.enabled,'timezone':s.timezone,'weekdays':s.weekdays,'trading_days_only':s.trading_days_only,'non_trading_days_only':bool(s.config.get('non_trading_days_only')),'after_us_close':bool(s.config.get('after_us_close')),'offset':s.config.get('us_close_offset_minutes',15),**moments(flow,at),'next_at':iso(coming)})
        chosen=[x for x in sources if x.id in flow.source_ids];steps=[];version=L.in_use(db,flow.id);draft=L.one(db,flow.id,'draft')
        for step,layer in L.steps_in(db,flow):
            view={**{k:getattr(step,k) for k in ('id','name','kind','agent','does','reads','makes')},'layer':layer,'made':step.id not in BY_ID,'ai':bool(step.prompt),'prompt':step.prompt or None,'enabled':step.agent not in off}
            if step.kind=='download':
                mine=[x for x in chosen if collects(step.agent,x) or step.id=='tw' and config_adapter(x) in HISTORY]
                view['sources']=[{'id':x.id,'name':x.name,'needs_key':bool(x.key_ref and not api_key(x.key_ref))} for x in mine]
            if step.prompt:view['model']=models_for(db,flow,step)
            steps.append(view)
        last=runs(db,user_id,flow.id,1,stamp);coming=[t['next_at'] for t in times if t['next_at']]
        out.append({'id':flow.id,'name':flow.name,'description':flow.description,'enabled':flow.enabled,'version':version.version if version else None,'draft':draft.version if draft else None,'ready':bool(flow.agent_ids),'minutes':{k:flow.config.get(k,d) for k,d in (('collection_minutes',10),('delivery_minutes',40),('deadline_minutes',50))},'times':times,'next_at':min(coming,key=datetime.fromisoformat) if coming else None,
            'no_time':None if times else next((s.config['archived_reason'] for s in archived if s.config.get('archived_reason')),'還沒有設定開始時間，只能手動執行' if flow.agent_ids else '還沒有啟用任何版本'),'steps':steps,'last_run':last[0] if last else None,'last_sent':last_sent(db,flow,user_id)})
    from .core.auth import system_owner
    from .telegram import recipients
    owner=system_owner(db);wanted={uid for uid,_ in recipients(db,'reports')}
    manual_targets=[{'id':owner.id,'name':owner.display_name or owner.username}] if owner and owner.id in wanted else []
    return {'engine':engine(db),'flows':out,'delivery_recipients':manual_targets}


# ---------- is a model free for something else ----------

ASKS_MODEL=('event_digest','role_run','report')


def in_the_way(db,ahead,stamp=None):
    """Why a trial of a prompt has to wait, or None. The model at home does one thing at a time, and the reports come first:
    nothing else may start while a flow still needs the model, or within `ahead` of the next start of one."""
    stamp=stamp or now()
    waiting=[j for j in db.scalars(select(Job).where(Job.kind.in_(ASKS_MODEL),Job.status.in_(('pending','running')),Job.payload['force_rules'].as_boolean().is_not(True)).execution_options(populate_existing=True))
        if not (j.status=='pending' and j.deadline_at and j.deadline_at<stamp)]
    if waiting:
        name=next((j.payload['run']['name'] for j in waiting if j.payload.get('run')),'研究報告');until=max((j.deadline_at for j in waiting if j.deadline_at),default=None)
        return {'message':f'「{name}」正在執行，模型要先留給它。'+(f'最晚 {clock(until)} 之後可以再試。' if until else '完成之後可以再試。'),'until':iso(until)}
    if not engine(db):return None
    for s in db.scalars(select(Schedule).where(Schedule.enabled.is_(True),Schedule.event_id.is_not(None))):
        flow=db.get(WorkflowEvent,s.event_id)
        if not flow or not flow.enabled or not any(x.prompt for x,_ in L.steps_in(db,flow)):continue
        start=next_time(db,s,stamp)
        if start and start-stamp<=ahead:
            until=start+timedelta(minutes=flow.config.get('deadline_minutes',50))
            return {'message':f'「{flow.name}」{clock(start)} 就要開始，模型要先留給它。{clock(until)} 之後可以再試。','until':iso(until)}
    return None
