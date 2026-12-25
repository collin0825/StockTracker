"""How far a trial is, and stopping it. A trial asks the model at home several times in a row, which takes minutes: whoever waits
sees which step it is at and for how long, and can give up. The model then stops writing in the middle of its answer.
"""
from datetime import datetime,timedelta
from time import monotonic
from fastapi import HTTPException
from sqlalchemy import select
from ...db import now,transaction
from ...models import Job

KINDS=('prompt_trial','flow_trial')
LEASE=15         # minutes; every step begins them anew
OPEN=('pending','running')
STOPPED={'status':'cancelled','message':'已取消'}


def told(job_id,result,step,name,number,of):
    """What it is doing from now on; and a sign that it is still at work."""
    with transaction() as db:
        job=db.get(Job,job_id);stamp=now();before=(job.result or {}).get('at_work') or {}
        job.result={**result,'at_work':{'step':step,'name':name,'number':number,'of':of,'since':stamp.isoformat(),'began':before.get('began') or stamp.isoformat()}};job.lease_until=stamp+timedelta(minutes=LEASE);job.updated_at=stamp


def watch(job_id):
    """A question that can be asked at any time, and is looked up once a second: has somebody stopped it?"""
    seen=[0,False]
    def stop():
        if not seen[1] and monotonic()-seen[0]>=1:
            with transaction() as db:seen[:]=monotonic(),bool(db.scalar(select(Job.payload['cancel'].as_boolean()).where(Job.id==job_id)))
        return seen[1]
    return stop


def view(job,user_id):
    """What the model wrote is only for the person who started it."""
    mine=job.payload.get('user_id')==user_id;result=job.result or {};at=result.get('at_work') if job.status=='running' else None;age=lambda t:max(0,round((now()-datetime.fromisoformat(t)).total_seconds()))
    state={'pending':'waiting','running':'stopping' if job.payload.get('cancel') else 'running','succeeded':result.get('status','done')}.get(job.status,job.status)
    return {'id':job.id,'kind':job.kind,'flow_id':job.payload.get('flow') or None,'prompt':job.payload.get('prompt'),'only':job.payload.get('only'),'mine':mine,'state':state,'message':result.get('message','') or job.error,
        'step':{**{k:at[k] for k in ('step','name','number','of')},'seconds':age(at['since'])} if at else None,'seconds':age(at['began']) if at else None,'result':{k:v for k,v in result.items() if k!='at_work'} if mine and job.status in ('running','succeeded') else None}


def one(db,job_id):
    job=db.get(Job,job_id)
    if not job or job.kind not in KINDS:raise HTTPException(404,'找不到這次試跑')
    return job


def going_on(db):return db.scalar(select(Job).where(Job.kind.in_(KINDS),Job.status.in_(OPEN)).order_by(Job.created_at).limit(1))


def cancel(db,job_id):
    """At once when it has not begun; otherwise the worker stops as soon as it notices, within a second or two."""
    one(db,job_id);job=db.scalar(select(Job).where(Job.id==job_id).with_for_update().execution_options(populate_existing=True))
    if job.status not in OPEN:raise HTTPException(409,'這次試跑已經結束')
    if job.status=='pending':job.status='cancelled';job.result=STOPPED
    else:job.payload={**job.payload,'cancel':True}
    job.updated_at=now();return job
