"""Bounded batch entry point for manual Actions or a trusted local runner."""
import argparse,json,os,time
from types import SimpleNamespace
from sqlalchemy import select
from .db import transaction,now
from .models import WorkflowEvent,Strategy,Job
from .data import public,json_value
from .workflows import enqueue
from .worker import run_one


def main():
    parser=argparse.ArgumentParser(description='Run a durable research task, without hosting services')
    parser.add_argument('kind',choices=['event','screen','outcomes'])
    parser.add_argument('identifier',nargs='?')
    parser.add_argument('--deliver',action='store_true',help='Explicitly deliver an event report')
    parser.add_argument('--timeout',type=int,default=1800)
    args=parser.parse_args();deliver=args.deliver or os.getenv('SEND_REPORT','').lower()=='true'
    if not 10<=args.timeout<=2100:parser.error('timeout must be 10–2100 seconds')
    with transaction() as db:
        if args.kind=='event':
            from .agent_schedule import dispatch_event
            event=db.get(WorkflowEvent,args.identifier)
            if not event or not event.enabled:raise SystemExit('Event is missing or disabled')
            local=now().astimezone(__import__('zoneinfo').ZoneInfo('Asia/Taipei'))
            schedule=SimpleNamespace(id='batch-'+event.id,name=event.name,event_id=event.id,timezone='Asia/Taipei',time=local.strftime('%H:%M'))
            jobs=dispatch_event(db,schedule,now(),manual=True,deliver=deliver)
        elif args.kind=='screen':
            strategy=db.get(Strategy,args.identifier)
            if not strategy or not strategy.enabled:raise SystemExit('Strategy is missing or disabled')
            jobs=[enqueue(db,'strategy_screen',{'strategy_snapshot':json_value(public(strategy))}).id]
        else:jobs=[enqueue(db,'signal_outcomes',{}).id]
    start=time.monotonic()
    while time.monotonic()-start<args.timeout:
        for queue in ('data','research','backtest','monitor'):run_one(queue)
        with transaction() as db:
            rows=list(db.scalars(select(Job).where(Job.id.in_(jobs))))
            if rows and all(j.status in ('succeeded','failed','expired','cancelled') for j in rows):
                print(json.dumps({'jobs':[{'id':j.id,'status':j.status,'error':j.error} for j in rows],'delivery_requested':deliver},ensure_ascii=False))
                return 0 if all(j.status=='succeeded' for j in rows) else 1
        time.sleep(1)
    print('Batch timed out; durable job state is retained in PostgreSQL.');return 1

if __name__=='__main__':raise SystemExit(main())
