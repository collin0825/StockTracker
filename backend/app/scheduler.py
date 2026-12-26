"""Editable durable schedules. Each occurrence has a deduplication key; missed ones are made up for (core/catchup.py)."""
import time as clock_time
import logging
from datetime import datetime,time,timedelta
from zoneinfo import ZoneInfo
from sqlalchemy import select
from .config import settings
from .telegram import recipients
from .core.auth import system_owner
from .core.catchup import Clock,TZ,at,daily,days,note
from .connectors import HISTORY,api_key,config_adapter
from .db import transaction,now
from .models import Source,Report,Agent,Schedule,PaperAccount,AppSetting,Job
from .workflows import enqueue,is_trading_day,owned_by
from .llm_routing import schedule_route
from .market_clock import post_us_close_time


def after_the_close(db,planned,stamp):
    """A report from before the opening that is only made after the close: worth reading, not worth a message."""
    day=planned.astimezone(TZ)
    return day.time()<time(9) and is_trading_day(db,day.date()) and stamp>=at(day.date(),'13:30')


def dispatch(db,schedule,stamp,manual=False,due=None,before=()):
    """`due`: the planned time this run belongs to. When that is late, the work starts now, says so in the
    title, and waits for `before`: jobs of other schedules that are made up for at the same moment."""
    tz=ZoneInfo(schedule.timezone);planned=due.planned if due else stamp;late=bool(due and due.late)
    local=planned.astimezone(tz);quiet=late and after_the_close(db,planned,stamp)
    if not manual and (schedule.config.get('run_date') and schedule.config['run_date']!=local.date().isoformat() or local.date().isoformat() in schedule.config.get('skip_dates',[])):return []
    occurrence=f'{schedule.id}:{local.date()}:{schedule.time}' if not manual else None
    jobs=[]
    wait={'dependencies':list(before),'allow_partial_after':(stamp+timedelta(minutes=10)).isoformat()} if late else {}
    if schedule.action=='event':
        from .agent_schedule import dispatch_event
        jobs=dispatch_event(db,schedule,stamp,manual,due=due,quiet=quiet)
        schedule.last_run_at=stamp
        return jobs
    if schedule.action=='agent_run':
        from .agent_schedule import dispatch_agents
        jobs=dispatch_agents(db,schedule,stamp,manual,due=due,quiet=quiet)
        schedule.last_run_at=stamp
        return jobs
    def add(kind,payload,priority=10,deadline=None):
        key=occurrence+':'+kind+':'+str(payload.get('source_id') or payload.get('account_id') or payload.get('user_id','')) if occurrence else None
        jobs.append(enqueue(db,kind,payload,dedup_key=key,priority=priority,deadline=deadline).id)
    if schedule.action=='sync':
        for sid in schedule.source_ids:
            source=db.get(Source,sid)
            if not source or not source.enabled:continue
            if source.key_ref and not api_key(source.key_ref):continue
            if config_adapter(source) in HISTORY:continue
            aid='A1' if source.group=='TW' else 'A2' if source.group=='US' or source.id=='fred' else 'A3'
            agent=db.get(Agent,aid)
            if not agent or not agent.enabled:continue
            if schedule.config.get('only_failed') and source.status=='ok':continue
            add('source_sync',{'source_id':sid})
    elif schedule.action in ('report','send_report'):
        agent=db.get(Agent,'A7')
        if not agent or not agent.enabled:return []
        cutoff=datetime.combine(local.date(),datetime.min.time(),ZoneInfo(schedule.timezone)).replace(hour=int(schedule.cutoff_time[:2]),minute=int(schedule.cutoff_time[3:]))
        deadline=cutoff.replace(hour=int(schedule.deadline_time[:2]),minute=int(schedule.deadline_time[3:]))
        if manual:cutoff,deadline=stamp,stamp+timedelta(minutes=10)
        label=schedule.config.get('report_label');fresh={'cutoff':cutoff.isoformat()}
        # Late: with everything known by then, after the updates that were missed as well.
        if late:deadline=stamp+max(timedelta(minutes=20),deadline-planned);label=due.title(label or schedule.name,tz);fresh=wait
        if schedule.action=='report':add('report',{**fresh,'force_rules':schedule.config.get('force_rules',False),'provider_id':schedule.config.get('provider_id'),'local_only':schedule.config.get('local_only',False),'route':schedule_route(schedule.config),'report_label':label},0,deadline)
        else:
            owner=system_owner(db);wanted=[] if quiet else [uid for uid,_ in recipients(db,'reports')];send=bool(owner and owner.id in wanted)
            report=owner and db.scalar(select(Report).where(owned_by(db,Report,owner.id),Report.cutoff>=cutoff,Report.cutoff<=stamp).order_by(Report.created_at.desc()).limit(1))
            # The report itself, or a message for the same people, may have been missed and queued a moment ago.
            queued=[j for j in db.scalars(select(Job).where(Job.id.in_(before)))] if before else []
            making=next((j for j in queued if j.kind=='report' and not j.payload.get('user_id')),None);served={j.payload.get('user_id') for j in queued if j.kind=='report'}
            if report:
                if send:add('send_report',{'report_id':report.id},0,deadline)
            elif making:
                if send and not making.payload.get('send_after') and not any(j.kind=='send_report' for j in queued):add('send_report',{'from_job':making.id,'dependencies':[making.id]},0,deadline)
            else:add('report',{**fresh,'force_rules':True,'send_after':send,'report_label':label},0,deadline)
            for uid in wanted:
                if not manual and uid!=(owner.id if owner else None) and uid not in served:add('report',{'user_id':uid,**fresh,'force_rules':True,'send_after':True,'report_label':label},5,deadline)
    elif schedule.action=='history_plan':add('history_plan',{},30)
    elif schedule.action=='retention_cleanup':add('retention_cleanup',{},35)
    elif schedule.action=='quality':add('agent_run',{'agent_id':'A4'})
    elif schedule.action=='event_digest':
        agent=db.get(Agent,'A3')
        if agent and agent.enabled:add('event_digest',{**(wait or {'cutoff':stamp.isoformat()}),'provider_id':schedule.config.get('provider_id'),'local_only':schedule.config.get('local_only',False),'route':schedule_route(schedule.config)})
    elif schedule.action=='paper_process':
        for account in db.scalars(select(PaperAccount)):add('paper_process',{'account_id':account.id})
    schedule.last_run_at=stamp
    return jobs


def signature(schedule,since):
    """Everything that decides when it runs. A change means a new plan, and nothing of a new plan was missed."""
    c=schedule.config
    return [since,schedule.time,schedule.timezone,schedule.weekdays,schedule.trading_days_only,bool(c.get('non_trading_days_only')),c.get('run_date'),c.get('after_us_close'),c.get('us_close_offset_minutes')]


def planned_times(db,schedule):
    tz=ZoneInfo(schedule.timezone);config=schedule.config;non_trading=bool(config.get('non_trading_days_only'))
    def times(start,end):
        for day in days(start,end,tz):
            if day.weekday() not in schedule.weekdays or config.get('run_date',day.isoformat())!=day.isoformat() or day.isoformat() in config.get('skip_dates',[]):continue
            planned=at(day,post_us_close_time(day,config.get('us_close_offset_minutes',15)) if config.get('after_us_close') else schedule.time,tz)
            d=planned.astimezone(TZ).date()
            if schedule.trading_days_only and not is_trading_day(db,d):continue
            if non_trading and is_trading_day(db,d):continue
            yield planned
    return times


def tick_scheduler(stamp=None):
    stamp=stamp or now()
    with transaction() as db,Clock(db,stamp,'schedules') as clock:
        row=db.get(AppSetting,'scheduler');engine=row.value if row else {}
        since,limit=engine.get('since',''),engine.get('catch_up','day')   # switched on again: nothing before that was missed
        ready=[]
        for schedule in db.scalars(select(Schedule).where(Schedule.enabled.is_(True)).with_for_update()).all():
            due=clock.due(schedule.id,signature(schedule,since),planned_times(db,schedule),schedule.name,limit,ZoneInfo(schedule.timezone))
            if due:ready.append((due,schedule))
            if schedule.config.get('run_date') and stamp.astimezone(ZoneInfo(schedule.timezone)).date().isoformat()>schedule.config['run_date']:schedule.enabled=False
        made_up=[]
        for due,schedule in sorted(ready,key=lambda x:x[0].planned):
            try:
                with db.begin_nested():jobs=dispatch(db,schedule,stamp,due=due,before=made_up if due.late else ())
                if due.late:made_up+=jobs
            except Exception as exc:   # one broken schedule must not hold up the others
                logging.warning('Schedule %s: %s',schedule.id,type(exc).__name__);note(db,schedule.name,[due.planned],'failed','無法排入工作：'+type(exc).__name__,stamp)
        # Maintenance is configured in data storage, not presented as an extra Agent event.
        from .retention import policy
        from .history import settings_state
        retention=policy(db);history=settings_state(db)
        for enabled,minute,kind,title in [(retention['enabled'],retention.get('cleanup_time','03:20'),'retention_cleanup','清理到期資料'),(history['nightly_enabled'],history.get('check_time','18:40'),'history_plan','歷史行情補抓')]:
            due=enabled and clock.due(kind,[minute,since],daily(minute),title,limit)
            if due:enqueue(db,kind,{},dedup_key=f'maintenance:{kind}:{due.planned.astimezone(TZ).date()}',priority=35)


if __name__=='__main__':
    logging.basicConfig(level=logging.INFO)
    from .core.metrics import start_metrics_server
    start_metrics_server(settings().metrics_port)
    from .core.alerts import start as start_system_alerts
    start_system_alerts()
    from .run_notices import start as start_run_notices
    start_run_notices()
    from .telegram_listener import start as start_telegram_listener
    start_telegram_listener()
    while True:
        try:
            with transaction() as db:
                config=db.get(AppSetting,'scheduler')
                enabled=config.value.get('enabled',False) if config else settings().scheduler_enabled
            if enabled:tick_scheduler()
            # Ledger/RAG/net-worth upkeep is internal and runs even when research schedules are off.
            from .modules.jobs import maintenance
            with transaction() as db:maintenance(db,now())
        except Exception as exc:logging.warning('Scheduler: %s',type(exc).__name__)
        try:   # on its own: trouble with anything above must not cost somebody a reminder
            from .modules.reminders.service import tick
            with transaction() as db:tick(db,now())
        except Exception as exc:logging.warning('Reminders: %s',type(exc).__name__)
        clock_time.sleep(15)
