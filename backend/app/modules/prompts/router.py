"""Reading and changing prompts: administrators only."""
from fastapi import APIRouter,Depends,Query,Request
from pydantic import BaseModel,ConfigDict,Field
from sqlalchemy import select
from ...core import auth as A
from ...core.auth import current_user
from ...core.models import User
from ...data import json_value
from ...db import get_db
from ...llm import TRIAL_CALLS
from ...models import Agent,WorkflowEvent
from ..compose.models import ResearchRole
from . import service,trial
from .catalogue import ENTRIES,MADE,MAX_TEXT,defaults_for,entry as entry_of,of_role
from .models import PromptVersion

router=APIRouter(prefix='/api/v1/prompts',tags=['prompts'])
SCOPE=Query('',max_length=36,description='流程 id；省略＝全部流程')


class Strict(BaseModel):model_config=ConfigDict(extra='forbid')


class DraftInput(Strict):
    scope:str=Field('',max_length=36)
    text:str=Field(max_length=20000)   # refused with the real limit and in words by the service
    note:str=Field('',max_length=200)


class TrialInput(Strict):
    scope:str=Field('',max_length=36)
    sample:str=Field('',max_length=500)


class ActivateInput(Strict):confirm:bool=False


class ScopeInput(Strict):scope:str=Field('',max_length=36)


def people(db):return dict(db.execute(select(User.id,User.display_name)).all())


def shown(db,row,names):
    """A version as the page shows it. Who tried it is told; what the model wrote then is not kept."""
    if not row:return None
    t=row.trial or {}
    return {'id':row.id,'version':row.version,'scope':row.scope,'status':row.status,'text':row.text,'note':row.note,'created_by':names.get(row.created_by,''),'created_at':row.created_at,'updated_at':row.updated_at,
        'activated_by':names.get(row.activated_by,''),'activated_at':row.activated_at,'passed':service.passed(db,row),
        'trial':{**{k:v for k,v in t.items() if k not in ('fingerprint','by')},'by':names.get(t.get('by'),''),'outdated':t.get('fingerprint')!=service.fingerprint(entry_of(db,row.prompt),row.text)} if t else None}


def noted(db,request,user,event,row,**more):
    entry=entry_of(db,row.prompt);flow=db.get(WorkflowEvent,row.scope) if row.scope else None
    A.record(db,event,True,user=db.get(User,user.id),ip=A.client_ip(request),user_agent=request.headers.get('user-agent',''),detail={'prompt':entry.id,'name':entry.name,'version':row.version,'flow':flow.name if flow else '',**more})


def viewed(db,entries,names,versions=False):
    """{code: prompt} with what is in use and the draft of each scope that has something of its own; every version if wanted."""
    flows={x.id:x.name for x in db.scalars(select(WorkflowEvent))};rows={}
    for x in db.scalars(select(PromptVersion).where(PromptVersion.prompt.in_([e.id for e in entries])).order_by(PromptVersion.version)):rows.setdefault(x.prompt,{}).setdefault(x.scope,[]).append(x)
    def view(e):
        found=rows.get(e.id,{});one=lambda scope,status:next((x for x in found.get(scope,[]) if x.status==status),None)
        return {'id':e.id,'name':e.name,'agent':e.agent,'used':e.used,'output':e.output,'editable':not e.locked,'made':e.id.startswith(MADE),'locked':e.locked,'text':e.source() if e.source else e.text,'defaults':defaults_for(e),'rules':e.rules,'per_flow':e.flows,'sample':e.sample,
            'scopes':[{'scope':scope,'name':flows.get(scope,'已刪除的流程') if scope else '全部流程','active':shown(db,one(scope,'active'),names),'draft':shown(db,one(scope,'draft'),names),'versions':[shown(db,x,names) for x in reversed(found.get(scope,[]))] if versions else len(found.get(scope,[]))} for scope in sorted({'',*found})]}
    return {e.id:view(e) for e in entries}


@router.get('')
def prompts(db=Depends(get_db)):
    made=[of_role(r,name) for r,name in db.execute(select(ResearchRole,Agent.name).join(Agent,Agent.id==ResearchRole.id).where(ResearchRole.archived.is_(False)).order_by(ResearchRole.created_at))]
    return json_value({'prompts':list(viewed(db,[*ENTRIES,*made],people(db)).values()),'max_text':MAX_TEXT,'trials':{'calls':TRIAL_CALLS,'left':trial.calls_left(db)}})


@router.get('/{pid}/versions')
def versions(pid:str,scope:str=SCOPE,db=Depends(get_db)):
    service.editable(db,pid);names=people(db)
    return json_value([shown(db,x,names) for x in db.scalars(select(PromptVersion).where(PromptVersion.prompt==pid,PromptVersion.scope==scope).order_by(PromptVersion.version.desc()))])


@router.put('/{pid}/draft')
def draft(pid:str,data:DraftInput,request:Request,user=Depends(current_user),db=Depends(get_db)):
    row,new=service.save_draft(db,pid,data.scope,data.text,data.note,user.id)
    if new:noted(db,request,user,'prompt_draft',row)
    db.commit();return json_value(shown(db,row,people(db)))


@router.delete('/{pid}/draft')
def drop(pid:str,scope:str=SCOPE,db=Depends(get_db)):
    service.drop_draft(db,pid,scope);db.commit();return {'deleted':True}


@router.post('/{pid}/trial',status_code=202)
def try_out(pid:str,data:TrialInput,user=Depends(current_user),db=Depends(get_db)):
    """The answer is in the result of the job, for whoever started it."""
    job=trial.start(db,pid,data.scope,data.sample,user.id);db.commit();return {'job_id':job.id}


@router.get('/{pid}/trial')
def may_try(pid:str,scope:str=SCOPE,db=Depends(get_db)):
    """Whether a trial could start now, before somebody presses the button."""
    entry=service.editable(db,pid);model=trial.home_model(db,entry,scope);calls=trial.calls_of(db,pid,scope);left=trial.calls_left(db)
    wait=trial.in_the_way(db,model,calls) if model else {'message':'試跑只用家裡的免費模型，目前沒有已啟用的','until':None}
    return {'model':model.model if model else None,'calls':calls,'left':left,'wait':wait or ({'message':'24 小時內的試跑次數已經用完','until':None} if left<calls else None)}


@router.post('/{pid}/versions/{vid}/activate')
def activate(pid:str,vid:str,data:ActivateInput,request:Request,user=Depends(current_user),db=Depends(get_db)):
    row,before=service.activate(db,pid,vid,user.id,data.confirm)
    noted(db,request,user,'prompt_activated',row,passed=service.passed(db,row),replaces=before.version if before else 0)
    db.commit();return json_value(shown(db,row,people(db)))


@router.post('/{pid}/default')
def default(pid:str,data:ScopeInput,request:Request,user=Depends(current_user),db=Depends(get_db)):
    row=service.restore(db,pid,data.scope);noted(db,request,user,'prompt_default',row);db.commit();return json_value(shown(db,row,people(db)))
