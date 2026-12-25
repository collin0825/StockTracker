"""The step of a role in a run of a flow. It never fails the run: what went wrong is kept, and the summary says who is missing."""
from datetime import datetime
from time import monotonic
from ...core.auth import system_owner
from ...db import now
from ...flow_steps import handed_over,keep,thinking,tokens
from ...llm_routing import analyze_routed
from ...models import Agent
from ..prompts.catalogue import MADE
from ..prompts.service import at_start
from .questions import NothingNew,about_role

KIND='role_run'


def run(db,job):
    from ...workflows import used_model
    p=job.payload;role=p['role'];aid=p['scheduled_agent'];started=monotonic()
    def lost(status,why,**more):
        keep(db,p,status,why=why,seconds=monotonic()-started,job_id=job.id,**more);return {'status':status,'why':why}
    agent=db.get(Agent,aid)
    if not agent or not agent.enabled:return lost('skipped','這個角色已經停用')
    owner=system_owner(db);cutoff=datetime.fromisoformat(p['cutoff']) if p.get('cutoff') else now();think=thinking(p.get('route'));question=prompt=None
    try:
        prompt=at_start(db,MADE+aid,p)
        question=about_role(db,cutoff,owner.id if owner else None,role,handed_over(db,p,owner.id if owner else None,p['step']),prompt)
        out,attempts=analyze_routed(aid,question.evidence,route=p.get('route'),output_model=question.output,system_prompt=question.prompt,until=p.get('finish_by'),think=think,tokens=tokens(think),said=True)
    except NothingNew as exc:
        keep(db,p,'ok',exc.output,seconds=monotonic()-started,job_id=job.id);return {'status':'ok','note':str(exc)}
    except ValueError as exc:
        attempts=getattr(exc,'attempts',None) or getattr(exc,'done',None) or []
        return lost('failed',getattr(exc,'why',None) or str(exc),attempts=attempts,user_id=question.user_id if question else owner and owner.id,prompt=prompt.ref if prompt else None,**used_model(db,aid,attempts))
    result=question.result(question.whole(out))
    keep(db,p,'ok',result,seconds=monotonic()-started,**used_model(db,aid,attempts),prompt=prompt.ref,job_id=job.id,user_id=question.user_id,evidence=question.behind(result),attempts=attempts)
    return {'status':'ok','stance':result['stance']}
