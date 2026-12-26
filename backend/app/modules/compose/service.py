"""Versions of a flow, like those of a prompt: draft → in use → old; new flows, and flows nobody needs any more."""
from fastapi import HTTPException
from sqlalchemy import func,select,text as sql
from ...db import now
from ...models import Job,Schedule,WorkflowEvent
from ..prompts.models import PromptVersion
from ..prompts.service import activate as activate_prompt,typed
from . import checks
from . import layout as L
from .models import FlowVersion

BUILT_IN=('event-preopen','event-postclose','event-usclose')
ORIGIN='原本的步驟'
MINUTES=('collection_minutes','delivery_minutes','deadline_minutes')


def flow_of(db,flow_id):
    row=db.get(WorkflowEvent,flow_id)
    if not row:raise HTTPException(404,'找不到這個流程')
    return row


def _locked(db,flow_id):db.execute(sql('SELECT pg_advisory_xact_lock(hashtext(:k))'),{'k':'flow:'+flow_id})


def versions(db,flow_id):return list(db.scalars(select(FlowVersion).where(FlowVersion.flow_id==flow_id).order_by(FlowVersion.version.desc())))


def save_draft(db,flow,layout,note,user_id):
    """(the draft, whether it is a new one). A draft may be unfinished: what is missing is said when it is to be used."""
    layout=L.tidy(db,layout.model_dump());_locked(db,flow.id);row=L.one(db,flow.id,'draft');new=not row
    if new:
        last=db.scalar(select(func.max(FlowVersion.version)).where(FlowVersion.flow_id==flow.id))
        # The steps the flow came with are number 1, once there is something to go back from.
        row=FlowVersion(flow_id=flow.id,version=(last if last else 1 if flow.agent_ids else 0)+1,created_by=user_id);db.add(row)
    row.layout=layout;row.note=typed(note);row.updated_at=now();row.created_by=row.created_by if not new and row.created_by==user_id else user_id
    db.flush();return row,new


def drop_draft(db,flow):
    _locked(db,flow.id);row=L.one(db,flow.id,'draft')
    if not row:raise HTTPException(404,'沒有草稿')
    db.delete(row);db.flush()


def follow(db,flow,layout):
    """The settings the previous release reads, so that it could take over with the steps it knows."""
    flow.agent_ids=L.mirrored(layout);flow.source_ids=list(layout['sources']);flow.updated_at=now()
    routes={a:r for a,s in L.ROUTED.items() if (r:=L.merged(layout['routes'].get(s),L.own_route(db,a)))};flow.config={**flow.config,'agent_routes':routes}


def activate(db,flow,version_id,user_id,confirm=False,raise_limits=False,prompts=()):
    """A draft, or a version that was in use before. Runs that have begun keep the steps they began with. `prompts`: drafts of
    the texts of its AI steps that go into use with it. (row, replaced, raised limits, [(prompt version, what it replaces)])"""
    _locked(db,flow.id);row=db.get(FlowVersion,version_id)
    if not row or row.flow_id!=flow.id:raise HTTPException(404,'找不到這個版本')
    db.refresh(row)
    if row.status=='active':raise HTTPException(409,'這一版已經在使用')
    found=checks.check(db,flow,row.layout)
    if row.origin:found|={'problems':[],'questions':[]}   # it ran like that before, whatever it lacks
    if found['problems']:raise HTTPException(409,{'message':'還不能啟用：'+'；'.join(found['problems'])+'。','problems':found['problems']})
    offered={x['version_id']:x for x in found['drafts']}
    if set(prompts)-set(offered):raise HTTPException(409,'有 prompt 草稿已經變更或啟用，請重新整理後再試')
    if missing:=[x for x in offered.values() if x['required'] and x['version_id'] not in prompts]:raise HTTPException(409,{'message':'、'.join('「'+x['name']+'」' for x in missing)+'的 prompt 還沒有啟用過，要一起啟用，流程才能使用。','needs_prompts':[x['version_id'] for x in missing],'drafts':found['drafts']})
    untried=['「'+x['name']+'」的 prompt 草稿'+('沒有通過試跑' if x['trial'] and not x['trial']['outdated'] else '試跑之後改過' if x['trial'] else '還沒有試跑') for k,x in offered.items() if k in prompts and not x['passed']]
    raised=checks.raise_limits(db,found['limits']) if raise_limits else []
    if raised:found=checks.check(db,flow,row.layout)
    if (ask:=found['questions']+untried) and not confirm:raise HTTPException(409,{'message':'；'.join(ask)+'。確定要啟用嗎？','needs_confirm':True,'can_raise':found['can_raise'],'questions':ask})
    texts=[activate_prompt(db,offered[x]['prompt'],x,user_id,True) for x in dict.fromkeys(prompts)]
    before=L.one(db,flow.id,'active')
    if not before and flow.agent_ids:before=FlowVersion(flow_id=flow.id,version=1,origin=True,note=ORIGIN,status='active',created_by=user_id,layout={});db.add(before)
    if before:
        if before.origin:before.layout=L.tidy(db,L.origin(flow));before.updated_at=now()   # it may have been changed since, as it always could
        before.status='old';db.flush()   # never two in use, not even for a moment
    elif not flow.enabled:flow.enabled=True   # a new flow begins with its first version
    row.status='active';row.activated_by=user_id;row.activated_at=now();follow(db,flow,row.layout);db.flush()
    return row,before,raised,texts


# ---------- flows ----------

def _name(db,name,but=''):
    name=typed(name)
    if not name:raise ValueError('請輸入流程名稱')
    if db.scalar(select(WorkflowEvent.id).where(WorkflowEvent.name==name,WorkflowEvent.id!=but).limit(1)):raise ValueError('已經有同名的流程')
    return name


def _begins(row,t):
    """A schedule as the page describes it."""
    non_trading=bool(t.get('non_trading_days_only'))
    row.time=t['time'];row.weekdays=sorted(set(t['weekdays']));row.trading_days_only=bool(t['trading_days_only']) and not non_trading;row.enabled=t['enabled'];row.timezone=t['timezone']
    config={k:v for k,v in (row.config or {}).items() if k not in ('after_us_close','us_close_offset_minutes','non_trading_days_only')}
    row.config={**config,**({'after_us_close':True,'us_close_offset_minutes':t['offset']} if t['after_us_close'] else {}),**({'non_trading_days_only':True} if non_trading else {})};return row


def _new_time(db,flow,t):db.add(_begins(Schedule(name=flow.name,event_id=flow.id,action='event',source_ids=[],config={}),t))


def _times(db,flow):return [x for x in db.scalars(select(Schedule).where(Schedule.event_id==flow.id).order_by(Schedule.time,Schedule.id)) if not x.config.get('archived')]


def change(db,flow,name,description,enabled,minutes,times):
    """All of it or nothing. A time that is gone is put away, not deleted: the records of what it did still name it. Which of
    name, description, enabled, minutes and times are different now."""
    _locked(db,flow.id);name=_name(db,name,flow.id);rows={x.id:x for x in _times(db,flow)};known=[x['schedule_id'] for x in times if x['schedule_id']]
    if set(known)-set(rows) or len(set(known))!=len(known):raise HTTPException(409,'開始時間已經被別人改過，請重新整理後再試')
    if enabled and not flow.enabled and not flow.agent_ids:raise ValueError('這個流程還沒有啟用過任何版本，請先編排並啟用')
    look=lambda:{'name':flow.name,'description':flow.description,'enabled':flow.enabled,'minutes':{k:flow.config.get(k) for k in MINUTES},'times':[(x.id,x.time,x.weekdays,x.trading_days_only,x.enabled,x.timezone,x.config) for x in _times(db,flow)]};before=look()
    flow.name=name;flow.description=typed(description);flow.enabled=enabled;flow.config={**flow.config,**minutes}
    for sid,row in rows.items():
        if sid not in known:row.enabled=False;row.config={**row.config,'archived':True}
    for t in times:_begins(rows[t['schedule_id']],t) if t['schedule_id'] else _new_time(db,flow,t)
    db.flush();after=look();changed=[k for k in before if before[k]!=after[k]]
    if changed:flow.updated_at=now();db.flush()
    return changed


def create(db,name,description,copy_of,minutes,times,user_id):
    """A flow with a draft and its times. It does nothing before a version of it is put to use."""
    other=flow_of(db,copy_of) if copy_of else None;name=_name(db,name)
    flow=WorkflowEvent(name=name,description=typed(description),enabled=False,agent_ids=[],source_ids=[],config={**minutes,'agent_routes':{}});db.add(flow);db.flush()
    for t in times:_new_time(db,flow,t)
    layout=L.Layout.model_validate(L.current(db,other)) if other else L.Layout(summary=False,send=False)
    row,_=save_draft(db,flow,layout,'複製自「'+other.name+'」' if other else '',user_id)
    return flow,row


def remove(db,flow):
    """Only one somebody made, and only when it does nothing any more. What its runs did stays readable."""
    _locked(db,flow.id)
    if flow.id in BUILT_IN:raise HTTPException(409,'內建的流程不能刪除，可以關閉')
    if flow.enabled:raise HTTPException(409,'請先關閉這個流程，再刪除')
    if db.scalar(select(Job.id).where(Job.payload['event_id'].astext==flow.id,Job.status.in_(('pending','running'))).limit(1)):raise HTTPException(409,'這個流程正在執行，完成後再刪除')
    for table,column in ((FlowVersion,FlowVersion.flow_id),(Schedule,Schedule.event_id),(PromptVersion,PromptVersion.scope)):
        for row in db.scalars(select(table).where(column==flow.id)):db.delete(row)
    db.flush();db.delete(flow);db.flush()
