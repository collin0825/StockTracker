import argparse
import logging
import time
from datetime import timedelta
from sqlalchemy import select,or_,and_,update
from .db import transaction,now
from .models import Job,Source,Agent
from .workflows import NotSent,handle_job,send_outbox
from .connectors import SourceRateLimited
from .core.quota import acting_for

log=logging.getLogger(__name__)
LEASE={'prompt_trial':30,'flow_trial':15}   # minutes; everything else has 10


def run_one(queue):
    with transaction() as db:
        # Expired final attempts must become terminal rather than remaining running forever.
        db.execute(update(Job).where(Job.status=='running',Job.lease_until<now(),Job.attempts>=Job.max_attempts).values(status='failed',error='工作租約到期且已達重試上限',updated_at=now()))
        job=db.scalar(select(Job).where(Job.queue==queue,Job.scheduled_at<=now(),Job.attempts<Job.max_attempts,or_(Job.status=='pending',and_(Job.status=='running',Job.lease_until<now()))).order_by(Job.priority,Job.created_at).with_for_update(skip_locked=True).limit(1))
        if not job:return False
        if job.deadline_at and job.deadline_at<now():job.status='expired';job.updated_at=now();return True
        dependencies=job.payload.get('dependencies',[])
        if dependencies:
            states=db.scalars(select(Job.status).where(Job.id.in_(dependencies))).all()
            if len(states)!=len(dependencies):job.status='failed';job.error='依賴工作不存在';job.updated_at=now();return True
            partial_after=job.payload.get('allow_partial_after')
            from datetime import datetime
            partial_allowed=bool(partial_after and now()>=datetime.fromisoformat(partial_after))
            if any(x in ('pending','running') for x in states) and not partial_allowed:
                job.scheduled_at=now()+timedelta(seconds=2)
                return True
        job.status='running'
        job.error=''
        job.attempts+=1
        kind=job.kind
        job.lease_until=now()+timedelta(minutes=LEASE.get(kind,10))
        job.updated_at=now()
        if job.payload.get('run_id'):job.payload={**job.payload,'started_at':now().isoformat()}   # steps of a flow say how long they took
        jid=job.id
    started=time.monotonic()
    try:
        with transaction() as db:
            job=db.get(Job,jid)
            with acting_for(job.payload.get('user_id')):result=handle_job(db,job)
            job.status='running' if result.get('delivery_pending') else 'succeeded'
            job.result=result
            job.updated_at=now()
            if not result.get('delivery_pending'):job.lease_until=None
        if result.get('delivery_pending'):
            delivered=send_outbox(result['outbox_id'])
            with transaction() as db:
                job=db.get(Job,jid)
                job.status='succeeded'
                job.result=delivered
                job.lease_until=None
                job.updated_at=now()
        observe(queue,kind,'succeeded',started)
        if kind=='ledger_classify' and result.get('status') in ('classified','needs_review'):complete_message(jid)
    except Exception as exc:
        with transaction() as db:
            job=db.get(Job,jid)
            if isinstance(exc,(SourceRateLimited,NotSent)):
                job.status='pending'
                job.scheduled_at=getattr(exc,'retry_at',None) or now()+timedelta(minutes=1)
                job.attempts=max(0,job.attempts-1)
                job.lease_until=None
                job.error=str(exc)
                job.updated_at=now()
                observe(queue,kind,'deferred',started)
                return True
            # External-library exceptions can embed URLs or API keys: expose only safe application errors.
            safe=str(exc)[:1000] if isinstance(exc,ValueError) else '工作失敗：'+type(exc).__name__
            job.error=safe
            job.status='failed'
            job.updated_at=now()
            job.lease_until=None
            if job.kind=='source_sync':
                source=db.get(Source,job.payload['source_id'])
                if source:source.status='error';source.last_error=safe
            if job.kind=='agent_run':
                agent=db.get(Agent,job.payload['agent_id'])
                if agent:agent.last_status='error';agent.last_run_at=now()
        observe(queue,kind,'failed',started)
        log.warning('Job %s failed: %s',jid,type(exc).__name__)
    return True


def complete_message(jid):
    """An entry made in Telegram said 'being classified'; show the category there. Never fails the job."""
    from .telegram_chat import classified
    try:
        with transaction() as db:tx_id=db.get(Job,jid).payload['transaction_id']
        classified(tx_id)
    except Exception as exc:log.warning('Telegram message not updated: %s',type(exc).__name__)


def observe(queue,kind,status,started):
    from .core.metrics import JOBS,JOB_DURATION
    JOBS.labels(queue,kind,status).inc()
    JOB_DURATION.labels(queue,kind).observe(time.monotonic()-started)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--queue',default='data',choices=['data','research','backtest','monitor','ledger','backup'])
    parser.add_argument('--once',action='store_true')
    args=parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    from .core.process import keep_to_itself
    keep_to_itself()
    from .config import settings
    from .core.metrics import start_metrics_server
    if not args.once:start_metrics_server(settings().metrics_port)
    if args.queue=='backup':
        from .core.backup import watch_space
        watch_space()
    if args.queue=='ledger':
        from .core.embeddings import probe
        state=probe()
        log.info('Embedding server: %s',{k:v for k,v in state.items() if k!='message'} if state['ok'] else state)
    while True:
        worked=run_one(args.queue)
        if args.once:break
        if not worked:time.sleep(1)


if __name__=='__main__':main()
