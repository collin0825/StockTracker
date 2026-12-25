"""Expand one start of a flow into an auditable A1–A8 dependency graph."""
from datetime import datetime,timedelta
from uuid import NAMESPACE_URL,uuid4,uuid5
from zoneinfo import ZoneInfo
from sqlalchemy import select
from .models import Agent,Source,WorkflowEvent
from .workflows import enqueue
from .connectors import config_adapter,api_key,HISTORY
from .telegram import recipients
from .core.auth import system_owner
from .flow_steps import BY_ID,ROLES,steps_of


def collects(aid,source):
    """Whether this role is the one that downloads a source."""
    adapter=config_adapter(source)
    if adapter in HISTORY:return False   # fetched little by little on its own (history.py)
    if aid=='A1':return source.group=='TW' and source.access=='api'
    if aid=='A2':return source.group=='US' or adapter in ('fred','alpha_vantage','sec')
    return aid=='A3' and (source.access in ('rss','html') or adapter=='gdelt')


def dispatch_event(db,schedule,stamp,manual=False,deliver=False,due=None,quiet=False):
    from types import SimpleNamespace
    event=db.get(WorkflowEvent,schedule.event_id)
    if not event or not event.enabled:return []
    local=stamp.astimezone(ZoneInfo(schedule.timezone));config=event.config
    cutoff=local+timedelta(minutes=config.get('collection_minutes',10))
    delivery=local+timedelta(minutes=config.get('delivery_minutes',40))
    deadline=local+timedelta(minutes=config.get('deadline_minutes',50))
    adapter=SimpleNamespace(id=schedule.id,name=event.name,timezone=schedule.timezone,time=schedule.time,source_ids=event.source_ids,
        cutoff_time=cutoff.strftime('%H:%M'),deadline_time=deadline.strftime('%H:%M'),
        config={**config,'agent_ids':event.agent_ids,'event_id':event.id,'delivery_time':delivery.strftime('%H:%M'),'report_label':event.name,
            '_cutoff_at':cutoff.isoformat(),'_delivery_at':delivery.isoformat(),'_deadline_at':deadline.isoformat(),'_sources_explicit':True,'_manual_send':bool(manual and deliver)})
    return dispatch_agents(db,adapter,stamp,manual,due=due,quiet=quiet)


def dispatch_agents(db,schedule,stamp,manual=False,due=None,quiet=False):
    """`due.late`: the same steps from now on, marked as made up for. `quiet`: keep the reports on the website."""
    tz=ZoneInfo(schedule.timezone);local=stamp.astimezone(tz);config=schedule.config;day=(due.planned if due else stamp).astimezone(tz).date()
    cutoff=datetime.combine(day,datetime.min.time(),tz).replace(hour=int(schedule.cutoff_time[:2]),minute=int(schedule.cutoff_time[3:]))
    deadline=cutoff.replace(hour=int(schedule.deadline_time[:2]),minute=int(schedule.deadline_time[3:]))
    delivery=config.get('delivery_time','08:40')
    send_time=cutoff.replace(hour=int(delivery[:2]),minute=int(delivery[3:]))
    if config.get('_cutoff_at'):cutoff=datetime.fromisoformat(config['_cutoff_at']);deadline=datetime.fromisoformat(config['_deadline_at']);send_time=datetime.fromisoformat(config['_delivery_at'])
    elif due and due.late:cutoff,deadline,send_time=(x+(stamp-due.planned) for x in (cutoff,deadline,send_time))
    if manual:cutoff=stamp+timedelta(minutes=5);deadline=stamp+timedelta(minutes=15);send_time=stamp
    label=config.get('report_label',schedule.name);ready=send_time
    if due and due.late:label=due.title(label,tz);ready=cutoff   # it is late already: send as soon as the report is done
    occurrence=f'{schedule.id}:{day}:{schedule.time}' if not manual else None
    selected=set(config.get('agent_ids',[]));previous=[];created=[];report_job=None
    if manual and not config.get('_manual_send'):selected.discard('A7')
    sources=list(db.scalars(select(Source).where(Source.enabled.is_(True))))
    if schedule.source_ids or config.get('_sources_explicit'):sources=[s for s in sources if s.id in schedule.source_ids]
    # One number for everything this start sets in motion, and the steps as they are now: research_runs.py reads them.
    off={x.id for x in db.scalars(select(Agent).where(Agent.enabled.is_(False)))}
    run_id=str(uuid5(NAMESPACE_URL,'wealth-os:'+occurrence) if occurrence else uuid4())
    run={'name':config.get('report_label',schedule.name),'trigger':'manual' if manual else 'caught_up' if due and due.late else 'schedule','planned':(due.planned if due else stamp).isoformat(),
        'steps':[{'id':x.id,'name':x.name,'kind':x.kind,'agent':x.agent,**({'off':True} if x.agent in off else {})} for x in steps_of(set(config.get('agent_ids',[])))],**({'quiet':True} if quiet else {})}
    def add(kind,payload,step,when=None):
        aid=BY_ID[step].agent
        payload={'run_id':run_id,'step':step,**({'run':run} if kind!='source_sync' else {}),'cutoff':None if manual else cutoff.isoformat(),'scheduled_agent':aid,'schedule_id':schedule.id,'event_id':config.get('event_id'),'allow_partial_after':cutoff.isoformat(),**payload}
        key=occurrence+':'+aid+':'+kind+':'+str(payload.get('source_id') or payload.get('user_id','')) if occurrence else None
        job=enqueue(db,kind,payload,queue='monitor' if kind=='send_report' else None,dedup_key=key,priority=10,deadline=deadline if aid not in ('A1','A2') else None)
        if when and job.status=='pending':job.scheduled_at=when
        created.append(job.id);return job
    for aid in ROLES:
        agent=db.get(Agent,aid)
        if aid not in selected or not agent or not agent.enabled:continue
        if aid in ('A1','A2','A3'):
            collected=[];download={'A1':'tw','A2':'us','A3':'news'}[aid]
            if aid=='A1' and any(config_adapter(s) in HISTORY for s in sources):
                add('history_plan',{},'tw')
            for source in sources:
                if source.key_ref and not api_key(source.key_ref):continue
                if collects(aid,source):collected.append(add('source_sync',{'source_id':source.id},download).id)
            deps=list(dict.fromkeys(previous+collected))
            if aid=='A3':job=add('event_digest',{'dependencies':deps,'route':config.get('agent_routes',{}).get(aid)},'digest',stamp if manual else cutoff)
            else:job=add('agent_run',{'agent_id':aid,'collected_jobs':collected,'dependencies':deps},download)
            previous=list(dict.fromkeys(deps+[job.id]))
        elif aid=='A6':
            report_job=add('report',{'dependencies':previous,'cutoff':None if manual else cutoff.isoformat(),'route':config.get('agent_routes',{}).get('A6'),'report_label':label},'report',stamp if manual else cutoff)
            previous=previous+[report_job.id]
        elif aid=='A7':
            owner=system_owner(db);wanted=[uid for uid,_ in recipients(db,'reports')];built=[report_job.id] if report_job else previous
            # Everyone else with their own bot gets a rules-only report about their own watchlist.
            if not manual:
                for uid in wanted:
                    if not owner or uid!=owner.id:add('report',{'user_id':uid,'dependencies':built,'force_rules':True,'send_after':not quiet,'report_label':label,'allow_partial_after':send_time.isoformat()},'send',ready)
            if quiet or not owner or owner.id not in wanted:continue
            job=add('send_report',{'dependencies':[report_job.id] if report_job else previous,'from_job':report_job.id if report_job else None,'latest_report_date':local.date().isoformat(),'allow_partial_after':(deadline-timedelta(seconds=30)).isoformat() if manual else send_time.isoformat()},'send',ready)
            previous=previous+[job.id]
        else:
            job=add('agent_run',{'agent_id':aid,'dependencies':previous},{'A4':'quality','A5':'screen','A8':'monitor'}[aid],stamp if manual else cutoff)
            previous=previous+[job.id]
    return created
