"""Editable durable schedules. Each occurrence has a deduplication key."""
import time
import logging
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from sqlalchemy import select
from .config import settings
from .telegram import recipients
from .core.auth import system_owner
from .connectors import api_key,config_adapter
from .db import transaction,now
from .models import Source,Report,Agent,Schedule,PaperAccount,AppSetting
from .workflows import enqueue,is_trading_day,owned_by
from .llm_routing import schedule_route
from .market_clock import post_us_close_time


def dispatch(db,schedule,stamp,manual=False):
    local=stamp.astimezone(ZoneInfo(schedule.timezone))
    if not manual and (schedule.config.get('run_date') and schedule.config['run_date']!=local.date().isoformat() or local.date().isoformat() in schedule.config.get('skip_dates',[])):return []
    occurrence=f'{schedule.id}:{local.date()}:{schedule.time}' if not manual else None
    jobs=[]
    if schedule.action=='event':
        from .agent_schedule import dispatch_event
        jobs=dispatch_event(db,schedule,stamp,manual)
        schedule.last_run_at=stamp
        return jobs
    if schedule.action=='agent_run':
        from .agent_schedule import dispatch_agents
        jobs=dispatch_agents(db,schedule,stamp,manual)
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
            if config_adapter(source) in ('twse_history','tpex_history','twse_bulk_history','tpex_bulk_history'):continue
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
        if schedule.action=='report':add('report',{'cutoff':cutoff.isoformat(),'force_rules':schedule.config.get('force_rules',False),'provider_id':schedule.config.get('provider_id'),'local_only':schedule.config.get('local_only',False),'route':schedule_route(schedule.config),'report_label':schedule.config.get('report_label')},0,deadline)
        else:
            owner=system_owner(db);wanted=[uid for uid,_ in recipients(db,'reports')];send=bool(owner and owner.id in wanted)
            report=owner and db.scalar(select(Report).where(owned_by(db,Report,owner.id),Report.cutoff>=cutoff,Report.cutoff<=stamp).order_by(Report.created_at.desc()).limit(1))
            if report and send:add('send_report',{'report_id':report.id},0,deadline)
            elif not report:add('report',{'cutoff':cutoff.isoformat(),'force_rules':True,'send_after':send,'report_label':schedule.config.get('report_label')},0,deadline)
            for uid in wanted:
                if not manual and uid!=(owner.id if owner else None):add('report',{'user_id':uid,'cutoff':cutoff.isoformat(),'force_rules':True,'send_after':True,'report_label':schedule.config.get('report_label')},5,deadline)
    elif schedule.action=='history_plan':add('history_plan',{},30)
    elif schedule.action=='retention_cleanup':add('retention_cleanup',{},35)
    elif schedule.action=='quality':add('agent_run',{'agent_id':'A4'})
    elif schedule.action=='event_digest':
        agent=db.get(Agent,'A3')
        if agent and agent.enabled:add('event_digest',{'cutoff':stamp.isoformat(),'provider_id':schedule.config.get('provider_id'),'local_only':schedule.config.get('local_only',False),'route':schedule_route(schedule.config)})
    elif schedule.action=='paper_process':
        for account in db.scalars(select(PaperAccount)):add('paper_process',{'account_id':account.id})
    schedule.last_run_at=stamp
    return jobs


def tick_scheduler(stamp=None):
    stamp=stamp or now()
    with transaction() as db:
        for schedule in db.scalars(select(Schedule).where(Schedule.enabled.is_(True)).with_for_update(skip_locked=True)):
            local=stamp.astimezone(ZoneInfo(schedule.timezone))
            if schedule.config.get('run_date') and local.date().isoformat()>schedule.config['run_date']:
                schedule.enabled=False
                continue
            effective=post_us_close_time(local.date(),schedule.config.get('us_close_offset_minutes',15)) if schedule.config.get('after_us_close') else schedule.time
            if local.strftime('%H:%M')!=effective or local.weekday() not in schedule.weekdays:continue
            twday=stamp.astimezone(ZoneInfo('Asia/Taipei')).date()
            if schedule.trading_days_only and not is_trading_day(db,twday):continue
            dispatch(db,schedule,stamp)
        # Maintenance is configured in data storage, not presented as an extra Agent event.
        from .retention import policy
        from .history import settings_state
        tw=stamp.astimezone(ZoneInfo('Asia/Taipei'));retention=policy(db);history=settings_state(db)
        for enabled,minute,kind in [(retention['enabled'],retention.get('cleanup_time','03:20'),'retention_cleanup'),(history['nightly_enabled'],history.get('check_time','18:40'),'history_plan')]:
            if enabled and tw.strftime('%H:%M')==minute:enqueue(db,kind,{},dedup_key=f'maintenance:{kind}:{tw.date()}',priority=35)


if __name__=='__main__':
    logging.basicConfig(level=logging.INFO)
    from .core.metrics import start_metrics_server
    start_metrics_server(settings().metrics_port)
    from .core.alerts import start as start_system_alerts
    start_system_alerts()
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
        time.sleep(15)
