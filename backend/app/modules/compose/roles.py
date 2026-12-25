"""AI roles that administrators make. A role reads approved data and the results of the steps above it, and answers in the format
all steps share. It has no tools: it cannot run a program, reach the network, send a message or place an order, and nothing
here can give it any of that."""
from uuid import uuid4
from fastapi import HTTPException
from pydantic import Field
from sqlalchemy import select
from ...db import now
from ...models import Agent,Job,WorkflowEvent
from ..prompts.catalogue import MADE
from ..prompts.models import PromptVersion
from ..prompts.service import cleaned,save_draft,typed
from . import data
from . import layout as L
from .models import FlowVersion,ResearchRole
from .sheet import RoleChange,same_name

MAX_ROLES=50
MAX_CALLS=6      # in 24 hours, for a new role


class NewRole(RoleChange):
    name:str=Field(min_length=1,max_length=20)
    data:list[str]=Field(min_length=1,max_length=len(data.DATA))
    route:L.Route
    max_calls:int=Field(MAX_CALLS,ge=1,le=1000)
    text:str=Field(max_length=20000)
    template:str=Field('',max_length=20)


def one(db,rid):
    row=db.get(ResearchRole,rid)
    if not row:raise HTTPException(404,'找不到這個角色')
    return row,db.get(Agent,rid)


def create(db,values,user_id):
    text=cleaned(values.text);name=typed(values.name)
    if not name:raise ValueError('請輸入角色名稱')
    same_name(db,name);route=values.route.model_dump();L.sound(db,route)
    if len(list(db.scalars(select(ResearchRole.id))))>=MAX_ROLES:raise ValueError(f'最多 {MAX_ROLES} 個角色，請先刪除不用的')
    agent=Agent(id='R'+uuid4().hex[:8],name=name,description=typed(values.description),enabled=values.enabled,llm_enabled=True,config={'max_calls':values.max_calls,'daily_budget':values.daily_budget});db.add(agent);db.flush()
    db.add(ResearchRole(id=agent.id,text=text,template=values.template,kind=values.kind,data=values.data,fields=[x.model_dump() for x in values.fields],route=route,created_by=user_id,archived=False));db.flush()
    save_draft(db,MADE+agent.id,'',text,'',user_id);return agent   # its first text has to be put to use like any other


def used_in(db,rid):
    """[(flow, states)]: the flows that have the role in the version in use or in a draft."""
    found={}
    for v in db.scalars(select(FlowVersion).where(FlowVersion.status.in_(('active','draft')))):
        if not v.origin and rid in L.layout_roles(v.layout):found.setdefault(v.flow_id,[]).append(v.status)
    return [(db.get(WorkflowEvent,k),v) for k,v in found.items()]


def layout_with(db,flow_id,rid):
    """The layout of a flow that has the role in it: the one in use, or its draft."""
    rows=[L.one(db,flow_id,s) for s in ('active','draft')]
    return next((r.layout for r in rows if r and not r.origin and rid in L.layout_roles(r.layout)),None) or L.current(db,db.get(WorkflowEvent,flow_id))


def archive(db,rid,archived):
    """Out of the library. A flow that still has it goes on without it, and its summary says so."""
    row,agent=one(db,rid);row.archived=archived;row.updated_at=now();agent.enabled=not archived;db.flush();return agent


def remove(db,rid):
    row,agent=one(db,rid);flows=used_in(db,rid)
    if flows:raise HTTPException(409,{'message':'「'+agent.name+'」還在這些流程裡：'+'、'.join(f.name for f,_ in flows)+'。請先移除，或改成停用、封存。','flows':[f.name for f,_ in flows]})
    if db.scalar(select(Job.id).where(Job.payload['scheduled_agent'].astext==rid,Job.status.in_(('pending','running'))).limit(1)):raise HTTPException(409,'這個角色正在執行，完成後再刪除')
    name=agent.name
    for x in db.scalars(select(PromptVersion).where(PromptVersion.prompt==MADE+rid)):db.delete(x)
    db.delete(row);db.flush();db.delete(agent);db.flush();return name
