from sqlalchemy import select
from .models import Source,Job
from .connectors import HISTORY,api_key
from .data import public,json_value


def start_refresh(db,flow_id=None,deliver=False):
    """One report by hand, from the chosen flow; the one before the opening when nobody chose.
    When `deliver` is True, sends to Telegram immediately once ready (without waiting for delivery_minutes)."""
    from .workflows import enqueue
    from .models import WorkflowEvent
    chosen_id=flow_id or 'event-preopen'
    event=db.scalar(select(WorkflowEvent).where(WorkflowEvent.id==chosen_id).with_for_update())
    if flow_id and not event:raise ValueError('找不到選擇的流程')
    active=db.scalar(select(Job).where(Job.kind=='report',Job.status.in_(['pending','running']),Job.payload['manual_run'].as_boolean().is_(True)).order_by(Job.created_at.desc()).limit(1))
    if active:return status(db,active.id)
    sending=db.scalar(select(Job).where(Job.kind=='send_report',Job.status.in_(['pending','running']),Job.payload['run']['trigger'].astext=='manual',Job.payload['event_id'].astext==chosen_id).order_by(Job.created_at.desc()).limit(1))
    if sending:
        last=db.scalar(select(Job).where(Job.kind=='report',Job.payload['run_id'].astext==sending.payload.get('run_id')).limit(1))
        if last:return status(db,last.id)
    if event:
        from .agent_schedule import dispatch_event
        from types import SimpleNamespace
        from uuid import uuid4
        from .db import now
        schedule=SimpleNamespace(id='manual:'+str(uuid4()),event_id=chosen_id,timezone='Asia/Taipei',time=now().strftime('%H:%M'))
        ids=dispatch_event(db,schedule,now(),manual=True,deliver=bool(deliver))
        rows=[db.get(Job,jid) for jid in ids]
        report=next((x for x in rows if x.kind=='report'),None)
        if not report:raise ValueError('這個流程已停用，或沒有「綜合研判」這一步，不會產生報告')
        digest=next((x for x in rows if x.kind=='event_digest'),None)
        report.payload={**report.payload,'manual_run':True,'manual_deliver':bool(deliver),'collection_jobs':[x.id for x in rows if x.kind=='source_sync'],'digest_job':digest.id if digest else None,'send_after':False}
        return status(db,report.id)
    jobs=[]
    for source in db.scalars(select(Source).where(Source.enabled.is_(True))):
        if source.key_ref and not api_key(source.key_ref):continue
        if source.config.get('adapter') in HISTORY:continue
        jobs.append(enqueue(db,'source_sync',{'source_id':source.id},priority=15))
    digest=enqueue(db,'event_digest',{'dependencies':[x.id for x in jobs]},priority=20)
    report=enqueue(db,'report',{'manual_run':True,'manual_deliver':False,'collection_jobs':[x.id for x in jobs],'digest_job':digest.id,'dependencies':[x.id for x in jobs]+[digest.id],'send_after':False},priority=25)
    return status(db,report.id)


def status(db,job_id=None):
    job=db.get(Job,job_id) if job_id else db.scalar(select(Job).where(Job.kind=='report',Job.payload['manual_run'].as_boolean().is_(True)).order_by(Job.created_at.desc()).limit(1))
    if not job:return {'run':None}
    ids=job.payload.get('collection_jobs',[])
    collection=list(db.scalars(select(Job).where(Job.id.in_(ids)))) if ids else []
    digest=db.get(Job,job.payload.get('digest_job')) if job.payload.get('digest_job') else None
    return json_value({'run':public(job),'collection':{'total':len(ids),'completed':sum(x.status=='succeeded' for x in collection),'failed':sum(x.status in ('failed','expired','cancelled') for x in collection)},'digest_status':digest.status if digest else None,'report_id':job.result.get('report_id'),'telegram_sent_automatically':bool(job.payload.get('manual_deliver'))})
