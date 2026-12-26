"""Arranging flows and making roles: administrators only (core/policy.py)."""
from typing import Annotated
from zoneinfo import ZoneInfo
from fastapi import APIRouter,Depends,HTTPException,Request
from pydantic import Field,model_validator
from sqlalchemy import select
from ...core import auth as A
from ...core.auth import current_user
from ...core.models import User
from ...data import json_value
from ...db import get_db
from ...flow_steps import BY_ID
from ...llm import TRIAL_CALLS
from ...models import Agent,Provider,Source
from ...schemas import Strict
from ...step_output import KINDS,MAX_FIELDS,STANCES
from ..prompts import progress
from ..prompts.catalogue import MAX_TEXT
from ..prompts.router import noted as prompt_noted,people
from ..prompts.service import passed as prompt_passed
from ..prompts.trial import calls_left
from . import checks,data,roles as R,service as S,trial as T
from . import layout as L
from .sheet import RoleChange,save,sheet,sheets
from .templates import TEMPLATES

router=APIRouter(prefix='/api/v1',tags=['Arranging flows'])
Clock=Annotated[str,Field(pattern=r'^(?:[01]\d|2[0-3]):[0-5]\d$')]


class TimeInput(Strict):
    """When a flow begins: at a time of the day, or some minutes after New York closes, whose time here changes twice a year."""
    time:Clock
    weekdays:list[Annotated[int,Field(ge=0,le=6)]]=Field(min_length=1,max_length=7)
    trading_days_only:bool=False
    non_trading_days_only:bool=False
    enabled:bool=True
    timezone:str=Field('Asia/Taipei',min_length=1,max_length=60)
    after_us_close:bool=False
    offset:int=Field(15,ge=5,le=120)

    @model_validator(mode='after')
    def known_zone(self):
        try:ZoneInfo(self.timezone)
        except Exception:raise ValueError('不支援的時區')
        if self.trading_days_only and self.non_trading_days_only:raise ValueError('不能同時選擇「只在交易日」和「只在休市日」')
        return self


class TimeChange(TimeInput):
    """`schedule_id`: one the flow has already. Without it, a new one."""
    schedule_id:str|None=Field(None,max_length=36)


class Named(Strict):
    name:str=Field(min_length=1,max_length=40)
    description:str=Field('',max_length=1500)
    collection_minutes:int=Field(10,ge=0,le=180)
    delivery_minutes:int=Field(40,ge=0,le=180)
    deadline_minutes:int=Field(50,ge=0,le=180)

    @model_validator(mode='after')
    def in_order(self):
        if not self.collection_minutes<self.delivery_minutes<self.deadline_minutes:raise ValueError('時間順序要是：資料截止 → 寄出 → 最後期限')
        return self

    def minutes(self):return {k:getattr(self,k) for k in S.MINUTES}


class FlowInput(Named):
    copy_of:str|None=Field(None,max_length=36)
    times:list[TimeInput]=Field(default_factory=list,max_length=6)


class FlowChange(Named):
    """All of it, as the page shows it. A time that is not in `times` any more is put away."""
    enabled:bool
    times:list[TimeChange]=Field(max_length=12)


class LayoutInput(Strict):
    layout:L.Layout
    note:str=Field('',max_length=200)


class ActivateInput(Strict):
    """`prompts`: drafts out of the list `check` gives (`drafts`), to be put to use together with the flow."""
    confirm:bool=False
    raise_limits:bool=False
    prompts:list[Annotated[str,Field(max_length=36)]]=Field(default_factory=list,max_length=L.MAX_AI+1)


class TrialInput(Strict):
    """`only`: one block. `layout`: as it is on the screen; the draft, or what is in use, when left out."""
    only:str|None=Field(None,max_length=20)
    layout:L.Layout|None=None


class ArchiveInput(Strict):archived:bool


def noted(db,request,user,event,**detail):A.record(db,event,True,user=db.get(User,user.id),ip=A.client_ip(request),user_agent=request.headers.get('user-agent',''),detail=detail)


# ---------- roles ----------

@router.get('/research-roles')
def roles(db=Depends(get_db)):
    """Every role in the same shape (sheet.py), those of the program first, and what new ones can be made of."""
    return json_value({'roles':sheets(db),'data':[x._asdict() for x in data.DATA],'templates':[{**x._asdict(),'data':list(x.data),'fields':list(x.fields)} for x in TEMPLATES],
        'field_kinds':KINDS,'max_fields':MAX_FIELDS,'max_calls':R.MAX_CALLS,'stances':STANCES,'max_text':MAX_TEXT,'trials':{'calls':TRIAL_CALLS,'left':calls_left(db)}})


@router.get('/research-roles/{rid}')
def role(rid:str,db=Depends(get_db)):
    """One of them, with all versions of its prompts."""
    return json_value(sheet(db,rid))


@router.post('/research-roles',status_code=201)
def role_create(values:R.NewRole,request:Request,user=Depends(current_user),db=Depends(get_db)):
    agent=R.create(db,values,user.id);noted(db,request,user,'role_created',role=agent.name);db.commit();return json_value(sheet(db,agent.id))


@router.put('/research-roles/{rid}')
def role_change(rid:str,values:RoleChange,request:Request,user=Depends(current_user),db=Depends(get_db)):
    """Saves what was sent. `saved`: what is different now. A new text is a draft, which still has to be put to use, and so are
    settings for one flow that was arranged: `flow_drafts` says which flows have a new draft because of it."""
    changed,drafts,flow_drafts=save(db,rid,values,user.id);name=db.get(Agent,rid).name
    if set(changed)-{'prompts'}:noted(db,request,user,'role_changed',role=name,changed=[x for x in changed if x!='prompts'])
    for row,new in drafts:
        if new:prompt_noted(db,request,user,'prompt_draft',row)
    db.commit();return json_value({**sheet(db,rid),'saved':changed,'flow_drafts':flow_drafts})


@router.post('/research-roles/{rid}/archive')
def role_archive(rid:str,values:ArchiveInput,request:Request,user=Depends(current_user),db=Depends(get_db)):
    agent=R.archive(db,rid,values.archived);noted(db,request,user,'role_archived' if values.archived else 'role_restored',role=agent.name);db.commit();return json_value(sheet(db,rid))


@router.delete('/research-roles/{rid}')
def role_delete(rid:str,request:Request,user=Depends(current_user),db=Depends(get_db)):
    name=R.remove(db,rid);noted(db,request,user,'role_deleted',role=name);db.commit();return {'deleted':True}


# ---------- flows ----------

def version_view(row,names):
    return row and {'id':row.id,'version':row.version,'status':row.status,'origin':row.origin,'note':row.note,'layout':row.layout,'created_by':names.get(row.created_by,''),'created_at':row.created_at,'updated_at':row.updated_at,
        'activated_by':names.get(row.activated_by,''),'activated_at':row.activated_at,'trial':{k:v for k,v in row.trial.items() if k!='by'} or None}


@router.post('/research-flows',status_code=201)
def flow_create(values:FlowInput,request:Request,user=Depends(current_user),db=Depends(get_db)):
    flow,row=S.create(db,values.name,values.description,values.copy_of,values.minutes(),[x.model_dump() for x in values.times],user.id);noted(db,request,user,'flow_created',flow=flow.name);db.commit()
    return json_value({'id':flow.id,'name':flow.name,'draft':version_view(row,people(db))})


@router.put('/research-flows/{fid}')
def flow_change(fid:str,values:FlowChange,request:Request,user=Depends(current_user),db=Depends(get_db)):
    """What a flow is called, whether it runs and when. What it does is in its versions."""
    flow=S.flow_of(db,fid);changed=S.change(db,flow,values.name,values.description,values.enabled,values.minutes(),[x.model_dump() for x in values.times])
    if changed:noted(db,request,user,'flow_changed',flow=flow.name,changed=changed)
    db.commit();return {'id':flow.id,'name':flow.name,'changed':changed}


@router.delete('/research-flows/{fid}')
def flow_delete(fid:str,request:Request,user=Depends(current_user),db=Depends(get_db)):
    flow=S.flow_of(db,fid);name=flow.name;S.remove(db,flow);noted(db,request,user,'flow_deleted',flow=name);db.commit();return {'deleted':True}


@router.get('/research-flows/{fid}/editor')
def editor(fid:str,db=Depends(get_db)):
    """All the page needs to arrange a flow: its layouts, the blocks to choose from, and how long each model takes."""
    flow=S.flow_of(db,fid);names=people(db);rows=S.versions(db,fid);draft=next((x for x in rows if x.status=='draft'),None);used=L.current(db,flow);local=[x for x in db.scalars(select(Provider).order_by(Provider.name)) if x.enabled and x.model]
    block=lambda s:{**{k:getattr(s,k) for k in ('id','name','kind','agent','does','reads','makes')},'prompt':s.prompt or None,'think':s.think};off={x.id for x in db.scalars(select(Agent).where(Agent.enabled.is_(False)))}
    return json_value({'flow':{'id':flow.id,'name':flow.name,'enabled':flow.enabled,**{k:flow.config.get(k,d) for k,d in (('collection_minutes',10),('delivery_minutes',40),('deadline_minutes',50))}},
        'current':used,'has_version':L.in_use(db,fid) is not None,'draft':version_view(draft,names),'versions':[version_view(x,names) for x in rows],
        'blocks':[{**block(s),'off':s.agent in off} for s in BY_ID.values() if s.id!='monitor' or 'monitor' in str(used['layers'])],
        'sources':[{'id':x.id,'name':x.name,'step':next((s for a,s in (('A1','tw'),('A2','us'),('A3','news')) if _collects(a,x)),None)} for x in db.scalars(select(Source).where(Source.enabled.is_(True)).order_by(Source.name))],
        'models':[{'id':x.id,'name':x.name,'model':x.model,'local':x.kind=='ollama','is_free':x.is_free} for x in local],
        'paces':[{'model':pid,'think':think,'typical':a,'slow':b,'records':n} for (pid,think),(a,b,n) in checks.paces(db,{x.id for x in local}).items()],
        'default_pace':{'typical':checks.TYPICAL,'slow':checks.SLOW,'program':checks.PROGRAM},'max_ai':L.MAX_AI,'max_layers':L.MAX_LAYERS,'check':checks.check(db,flow,draft.layout if draft else used)})


def _collects(aid,source):
    from ...agent_schedule import collects
    from ...connectors import HISTORY,config_adapter
    return collects(aid,source) or aid=='A1' and config_adapter(source) in HISTORY


@router.post('/research-flows/{fid}/check')
def look(fid:str,values:LayoutInput,db=Depends(get_db)):return json_value(checks.check(db,S.flow_of(db,fid),L.tidy(db,values.layout.model_dump())))


@router.put('/research-flows/{fid}/draft')
def draft(fid:str,values:LayoutInput,request:Request,user=Depends(current_user),db=Depends(get_db)):
    flow=S.flow_of(db,fid);row,new=S.save_draft(db,flow,values.layout,values.note,user.id)
    if new:noted(db,request,user,'flow_draft',flow=flow.name,version=row.version)
    db.commit();return json_value({'draft':version_view(row,people(db)),'check':checks.check(db,flow,row.layout)})


@router.delete('/research-flows/{fid}/draft')
def drop(fid:str,db=Depends(get_db)):S.drop_draft(db,S.flow_of(db,fid));db.commit();return {'deleted':True}


@router.post('/research-flows/{fid}/versions/{vid}/activate')
def activate(fid:str,vid:str,values:ActivateInput,request:Request,user=Depends(current_user),db=Depends(get_db)):
    flow=S.flow_of(db,fid);row,before,raised,texts=S.activate(db,flow,vid,user.id,values.confirm,values.raise_limits,values.prompts)
    for text,old in texts:prompt_noted(db,request,user,'prompt_activated',text,passed=prompt_passed(db,text),replaces=old.version if old else 0,with_flow=flow.name)
    noted(db,request,user,'flow_activated',flow=flow.name,version=row.version,replaces=before.version if before else 0,**({'raised':[f"{x['name']} {x['limit']}→{x['raise_to']}" for x in raised]} if raised else {}))
    db.commit();return json_value({'version':version_view(row,people(db)),'raised':raised,'prompts':[{'id':x.id,'prompt':x.prompt,'version':x.version} for x,_ in texts],'check':checks.check(db,flow,row.layout)})


# ---------- trials ----------

def _tried(db,flow,layout):
    """(layout, the draft it is the same as)"""
    draft=L.one(db,flow.id,'draft')
    if layout is None:chosen=draft.layout if draft else L.current(db,flow)
    else:chosen=L.tidy(db,layout.model_dump())
    return chosen,draft.id if draft and draft.layout==chosen else None


@router.post('/research-flows/{fid}/trial',status_code=202)
def try_out(fid:str,values:TrialInput,user=Depends(current_user),db=Depends(get_db)):
    """How far it is, and what was found, is at /research-trials/{job_id}. It grows with every step."""
    flow=S.flow_of(db,fid);layout,version=_tried(db,flow,values.layout)
    if values.only and values.only not in [s.id for s,_ in L.steps(db,layout) if s.kind=='ai']:raise HTTPException(404,'這個方塊不在流程裡，或不是 AI 步驟')
    if wrong:=[] if values.only else L.problems(db,layout):raise ValueError('還不能試跑：'+'；'.join(wrong))
    job=T.start(db,flow,layout,user.id,values.only,version);db.commit();return {'job_id':job.id}


@router.post('/research-flows/{fid}/trial/outlook')
def may_try(fid:str,values:TrialInput,db=Depends(get_db)):
    """Whether it could start now, with how many calls and for how long."""
    flow=S.flow_of(db,fid);layout,_=_tried(db,flow,values.layout);return json_value(T.outlook(db,flow,layout,values.only))


@router.get('/research-trials/current')
def trial_going_on(user=Depends(current_user),db=Depends(get_db)):
    """There is only ever one at a time, of a prompt or of a flow."""
    job=progress.going_on(db);return {'trial':json_value(progress.view(job,user.id)) if job else None}


@router.get('/research-trials/{jid}')
def trial_view(jid:str,user=Depends(current_user),db=Depends(get_db)):return json_value(progress.view(progress.one(db,jid),user.id))


@router.post('/research-trials/{jid}/cancel')
def trial_cancel(jid:str,user=Depends(current_user),db=Depends(get_db)):
    """Any administrator may: whoever is trying something keeps the model from everybody else."""
    job=progress.cancel(db,jid);db.commit();return json_value(progress.view(job,user.id))
