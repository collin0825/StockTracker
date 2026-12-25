"""Turn one start of a flow into jobs that wait for each other.

A flow that somebody arranged follows its version, layer by layer (modules/compose/layout.py). One that nobody arranged has the
steps of its `agent_ids`, one after the other, exactly as before there were versions.
"""
from datetime import datetime,timedelta
from math import ceil
from uuid import NAMESPACE_URL,uuid4,uuid5
from zoneinfo import ZoneInfo
from sqlalchemy import select
from .models import Agent,Source,WorkflowEvent
from .workflows import enqueue
from .connectors import config_adapter,api_key,HISTORY
from .telegram import recipients
from .core.auth import system_owner
from .flow_steps import BY_ID,ROLES,steps_of
from .modules.compose import checks,layout as L
from .modules.compose.questions import snapshot
from .modules.compose.run import KIND as ROLE_RUN
from .modules.prompts.service import in_use as prompt_in_use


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
    version=L.in_use(db,event.id)
    if version:return dispatch_layers(db,Start(db,adapter,stamp,manual,due,quiet,L.steps(db,version.layout),{'version':version.version},version.layout['sources']),event,version.layout)
    return dispatch_agents(db,adapter,stamp,manual,due=due,quiet=quiet)


class Start:
    """One start: its moments, its number, its steps as they are now (research_runs.py reads them), and its jobs."""
    def __init__(self,db,schedule,stamp,manual,due,quiet,steps,more,source_ids):
        """`due.late`: the same steps from now on, marked as made up for. `quiet`: keep the reports on the website."""
        tz=ZoneInfo(schedule.timezone);self.local=stamp.astimezone(tz);config=schedule.config;day=(due.planned if due else stamp).astimezone(tz).date()
        cutoff=datetime.combine(day,datetime.min.time(),tz).replace(hour=int(schedule.cutoff_time[:2]),minute=int(schedule.cutoff_time[3:]))
        deadline=cutoff.replace(hour=int(schedule.deadline_time[:2]),minute=int(schedule.deadline_time[3:]))
        delivery=config.get('delivery_time','08:40')
        send_time=cutoff.replace(hour=int(delivery[:2]),minute=int(delivery[3:]))
        if config.get('_cutoff_at'):cutoff=datetime.fromisoformat(config['_cutoff_at']);deadline=datetime.fromisoformat(config['_deadline_at']);send_time=datetime.fromisoformat(config['_delivery_at'])
        elif due and due.late:cutoff,deadline,send_time=(x+(stamp-due.planned) for x in (cutoff,deadline,send_time))
        if manual:cutoff=stamp+timedelta(minutes=5);deadline=stamp+timedelta(minutes=15);send_time=stamp
        self.label=config.get('report_label',schedule.name);self.ready=send_time
        if due and due.late:self.label=due.title(self.label,tz);self.ready=cutoff   # it is late already: send as soon as the report is done
        self.db,self.schedule,self.stamp,self.manual,self.quiet=db,schedule,stamp,manual,quiet
        self.cutoff,self.deadline,self.send_time=cutoff,deadline,send_time;self.begin=stamp if manual else cutoff;self.created=[]
        self.occurrence=f'{schedule.id}:{day}:{schedule.time}' if not manual else None
        found=list(db.scalars(select(Source).where(Source.enabled.is_(True))));self.sources=found if source_ids is None else [x for x in found if x.id in source_ids]
        off={x.id for x in db.scalars(select(Agent).where(Agent.enabled.is_(False)))}
        self.run_id=str(uuid5(NAMESPACE_URL,'wealth-os:'+self.occurrence) if self.occurrence else uuid4())
        self.run={'name':config.get('report_label',schedule.name),'trigger':'manual' if manual else 'caught_up' if due and due.late else 'schedule','planned':(due.planned if due else stamp).isoformat(),
            'steps':[{'id':x.id,'name':x.name,'kind':x.kind,'agent':x.agent,**({'layer':n} if n is not None else {}),**({'off':True} if x.agent in off else {})} for x,n in steps],**more,**({'quiet':True} if quiet else {})}

    def add(self,kind,payload,step,when=None,aid=None,deadline=None):
        aid=aid or BY_ID[step].agent
        payload={'run_id':self.run_id,'step':step,**({'run':self.run} if kind!='source_sync' else {}),'cutoff':None if self.manual else self.cutoff.isoformat(),'scheduled_agent':aid,'schedule_id':self.schedule.id,'event_id':self.schedule.config.get('event_id'),'allow_partial_after':self.cutoff.isoformat(),**payload}
        key=self.occurrence+':'+aid+':'+kind+':'+str(payload.get('source_id') or payload.get('user_id','')) if self.occurrence else None
        job=enqueue(self.db,kind,payload,queue='monitor' if kind=='send_report' else None,dedup_key=key,priority=10,deadline=deadline or (self.deadline if aid not in ('A1','A2') else None))
        if when and job.status=='pending':job.scheduled_at=when
        self.created.append(job.id);return job

    def download(self,aid):
        """Everything one role downloads; what is left out waits for a key."""
        step={'A1':'tw','A2':'us','A3':'news'}[aid]
        if aid=='A1' and any(config_adapter(x) in HISTORY for x in self.sources):self.add('history_plan',{},'tw')
        return [self.add('source_sync',{'source_id':x.id},step).id for x in self.sources if not (x.key_ref and not api_key(x.key_ref)) and collects(aid,x)]

    def send(self,report_job,previous):
        """The message, and a report by the rules about their own watchlist for everybody else with a bot. A message goes out at its
        time: without the summary, if that is not done yet."""
        db,owner=self.db,system_owner(self.db);wanted=[uid for uid,_ in recipients(db,'reports')];built=[report_job.id] if report_job else previous
        if not self.manual:
            for uid in wanted:
                if not owner or uid!=owner.id:self.add('report',{'user_id':uid,'dependencies':built,'force_rules':True,'send_after':not self.quiet,'report_label':self.label,'allow_partial_after':self.send_time.isoformat()},'send',self.ready)
        if self.quiet or not owner or owner.id not in wanted:return None
        return self.add('send_report',{'dependencies':built,'from_job':report_job.id if report_job else None,'latest_report_date':self.local.date().isoformat(),'allow_partial_after':(self.deadline-timedelta(seconds=30)).isoformat() if self.manual else self.send_time.isoformat()},'send',self.ready)


def dispatch_agents(db,schedule,stamp,manual=False,due=None,quiet=False):
    """One step after the other, in the order of the roles."""
    config=schedule.config;selected=set(config.get('agent_ids',[]));previous=[];report_job=None
    start=Start(db,schedule,stamp,manual,due,quiet,[(x,None) for x in steps_of(selected)],{},schedule.source_ids if schedule.source_ids or config.get('_sources_explicit') else None);add=start.add
    if manual and not config.get('_manual_send'):selected.discard('A7')
    for aid in ROLES:
        agent=db.get(Agent,aid)
        if aid not in selected or not agent or not agent.enabled:continue
        if aid in ('A1','A2','A3'):
            collected=start.download(aid);deps=list(dict.fromkeys(previous+collected))
            if aid=='A3':job=add('event_digest',{'dependencies':deps,'route':L.merged(config.get('agent_routes',{}).get(aid),L.own_route(db,aid))},'digest',start.begin)
            else:job=add('agent_run',{'agent_id':aid,'collected_jobs':collected,'dependencies':deps},{'A1':'tw','A2':'us'}[aid])
            previous=list(dict.fromkeys(deps+[job.id]))
        elif aid=='A6':
            report_job=add('report',{'dependencies':previous,'cutoff':None if manual else start.cutoff.isoformat(),'route':L.merged(config.get('agent_routes',{}).get('A6'),L.own_route(db,'A6')),'report_label':start.label},'report',start.begin)
            previous=previous+[report_job.id]
        elif aid=='A7':
            job=start.send(report_job,previous);previous=previous+([job.id] if job else [])
        else:
            job=add('agent_run',{'agent_id':aid,'dependencies':previous},{'A4':'quality','A5':'screen','A8':'monitor'}[aid],start.begin)
            previous=previous+[job.id]
    return start.created


SPARE=15   # seconds between the end of the summary and the message; one started by hand gives up on it 30 before its end


def dispatch_layers(db,start,event,layout):
    """Layer by layer. The first one begins when the data is in or its time is up; the others when everything above them is
    done, however long the data took. None of them can hold up the summary: it has a time of its own, counted back from
    the message, and at that moment it begins with what there is."""
    took=checks.time_of(db,event,layout);need=timedelta(seconds=took['summary'])
    if start.manual:start.deadline=max(start.deadline,start.cutoff+timedelta(minutes=ceil(took['slow']/60)+2))
    end=start.deadline-timedelta(seconds=30+SPARE) if start.manual else (start.send_time if layout['send'] else start.deadline)-timedelta(seconds=SPARE);summary_at=max(start.cutoff,end-need)
    known=L.made(db,L.layout_roles(layout));ready=lambda aid:(a:=db.get(Agent,aid)) is not None and a.enabled
    downloads=[]
    for step in (x for x in L.DOWNLOADS if x in layout['downloads']):
        aid=BY_ID[step].agent
        if not ready(aid):continue
        collected=start.download(aid);downloads+=collected
        if aid!='A3':downloads.append(start.add('agent_run',{'agent_id':aid,'collected_jobs':collected,'dependencies':collected},step).id)
    above=[]
    def waits():return {'dependencies':above or downloads,'allow_partial_after':(summary_at if above else start.cutoff).isoformat()}
    def version(prompt):row=prompt_in_use(db,prompt,event.id);return {'prompt_version':row.id if row else ''}
    for layer in layout['layers']:
        mine=[];wait=waits()
        for sid in layer:
            step=BY_ID.get(sid)
            if not step and (sid not in known or known[sid][0].archived) or not ready(step.agent if step else sid):continue
            if step and step.kind=='program':job=start.add('agent_run',{'agent_id':step.agent,**wait},sid,start.begin)
            else:
                role=known.get(sid);asked={**wait,'finish_by':summary_at.isoformat(),**version(step.prompt if step else L.MADE+sid)}
                if step:job=start.add('event_digest',{**asked,'route':L.route_of(db,event,step,layout)},sid,start.begin,deadline=summary_at)
                else:job=start.add(ROLE_RUN,{**asked,'route':L.route_of(db,event,L.step_of(*role),layout),'role':snapshot(role[0],role[1].name,layout)},sid,start.begin,aid=sid,deadline=summary_at)
            mine.append(job.id)
        above=above+mine
    report_job=None
    if layout['summary'] and ready('A6'):report_job=start.add('report',{**waits(),'finish_by':end.isoformat(),**version('report'),'route':L.route_of(db,event,BY_ID['report'],layout),'report_label':start.label},'report',start.begin)
    if layout['send'] and ready('A7') and (not start.manual or start.schedule.config.get('_manual_send')):start.send(report_job,above or downloads)
    return start.created
