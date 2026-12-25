"""A role as one thing: what it is called, its prompts with their versions, what it may read, which model it asks, what it hands
over, and the flows that use it. The roles of the program (A1–A11) and those somebody made have the same shape; `can` says
what may be changed about one, and `fixed` why the rest may not.

These are the settings all flows share. A flow can have its own prompt, data and model instead; what it has none of follows the
shared ones. `flows` says for each flow which are its own, and `shared_by` which flows a change of the shared ones reaches.

A new text is only ever saved as a draft: trying it and putting it to use go by the rules of modules/prompts. What a flow has of
its own is part of its layout, so for a flow that was arranged it goes into the draft of the flow. Everything else applies
from the next run on.
"""
from typing import Annotated,Literal
from fastapi import HTTPException
from pydantic import Field,field_validator
from sqlalchemy import select
from ...db import now
from ...flow_steps import OF_ROLE,thinking
from ...models import Agent,Provider,WorkflowEvent
from ...schemas import Strict
from ...step_output import MAX_FIELDS
from ..ledger import settings as ledger_settings
from ..prompts import service as P
from ..prompts.catalogue import ENTRIES,entry as entry_of,of_role
from ..prompts.models import PromptVersion
from . import data,service as S
from . import layout as L
from .models import ResearchRole

LEDGER={'A9':'classify_route','A10':'advisor_route'}   # their model is a setting of the ledger and the advisor
READER='A11'                                          # pictures and sentences: only ever a free model at home
READS={'A9':'商家名稱、金額、時間，以及你的分類清單','A10':'唯讀工具查到的記帳、淨值與持股資料，以及公告與新聞的段落','A11':'你傳給 bot 的照片與句子，以及匯入的帳單檔案'}
DATA={'A3':('news',),'A6':('market','industries','flows','global','news','watchlist','candidates')}   # what the program puts in front of them
NAMED='內建角色的名稱和說明跟著程式，報告與說明文件都用同一個名字'
FIXED={'name':NAMED,'description':NAMED,'kind':'內建角色的工作由程式決定','data':'這個角色讀的資料由程式準備好','fields':'程式要照固定的格式讀這個角色的結果，不能增加欄位','ai':'這個角色用程式執行，不問模型','route':'這個角色用程式執行，不問模型',
    'max_calls':'這個角色用程式執行，不問模型','daily_budget':'這個角色用程式執行，不問模型','prompts':'這個角色沒有可以改的 prompt','flow_settings':'只有流程裡的 AI 步驟可以有專用的設定','archive':'內建角色不能封存，可以停用','delete':'內建角色不能刪除，可以停用'}


class FieldInput(Strict):
    """A field a role fills in besides the common ones."""
    name:str=Field(min_length=1,max_length=12)
    kind:Literal['text','choice','flag']
    options:list[Annotated[str,Field(min_length=1,max_length=12)]]=Field(default_factory=list,max_length=8)

    @field_validator('name')
    @classmethod
    def plain(cls,value):
        value=value.strip()
        if not value or not all(c.isalnum() or c in ' _-／' for c in value):raise ValueError('欄位名稱只能用文字和數字')
        return value

    def model_post_init(self,_):
        self.options=[x.strip() for x in self.options] if self.kind=='choice' else []
        if self.kind=='choice' and (len(self.options)<2 or len(set(self.options))!=len(self.options) or '' in self.options):raise ValueError('「固定選項」至少要有兩個不同的選項')


class TextInput(Strict):
    """A new text for one of its prompts. `scope`: a flow, or empty for all of them."""
    id:str=Field(max_length=40)
    scope:str=Field('',max_length=36)
    text:str=Field(max_length=20000)
    note:str=Field('',max_length=200)


class FlowSettingInput(Strict):
    """What one flow has of its own for a step. Only what is sent is changed; None: back to what all flows share."""
    flow:str=Field(max_length=36)
    step:str=Field(max_length=20)
    route:L.Route|None=None
    data:list[str]|None=None


class RoleChange(Strict):
    """Only what is sent is changed. What is sent as it already is counts as not sent, so a form can send all it has."""
    name:str=Field('',min_length=1,max_length=20)
    description:str=Field('',max_length=200)
    kind:Literal['analysis','objection']='analysis'
    data:list[str]=Field(default_factory=list,min_length=1,max_length=len(data.DATA))
    fields:list[FieldInput]=Field(default_factory=list,max_length=MAX_FIELDS)
    route:L.Route|None=None
    ai:bool=True
    max_calls:int=Field(1,ge=1,le=1000)
    daily_budget:float=Field(0,ge=0,le=10000,allow_inf_nan=False)
    enabled:bool=True
    prompts:list[TextInput]=Field(default_factory=list,max_length=20)
    flow_settings:list[FlowSettingInput]=Field(default_factory=list,max_length=40)

    @field_validator('data')
    @classmethod
    def known(cls,value):return L.known_data(value)

    @field_validator('fields')
    @classmethod
    def different(cls,value):
        if len({x.name for x in value})!=len(value):raise ValueError('額外欄位的名稱不能重複')
        return value


# ---------- where a role keeps its model ----------

def own_route(db,agent):
    """What it asks unless a flow says otherwise."""
    if agent.id in LEDGER:
        route=getattr(ledger_settings.load(db),LEDGER[agent.id]);return None if route.llm_mode=='off' else {**route.model_dump(),'think':None}
    if agent.id==READER:return {'llm_mode':'local_only','local_provider_id':agent.provider_id,'cloud_provider_id':None,'think':None} if agent.provider_id else None
    return L.own_route(db,agent.id)


def set_route(db,agent,route):
    """`route`: checked already, or None for no model of its own."""
    if agent.id in LEDGER:
        if route and route.get('think') is not None:raise ValueError('這個角色要不要先思考，跟著模型的設定')
        chosen=ledger_settings.Route(**{k:v for k,v in route.items() if k!='think'}) if route else ledger_settings.Route()
        ledger_settings.save(db,ledger_settings.load(db).model_copy(update={LEDGER[agent.id]:chosen}))
    elif agent.id==READER:
        if route and (route['llm_mode']!='local_only' or not db.get(Provider,route['local_provider_id']).is_free):raise ValueError('照片與帳單只能交給家裡的免費模型')
        if route and route.get('think') is not None:raise ValueError('這個角色要不要先思考，跟著模型的設定')
        agent.provider_id=route['local_provider_id'] if route else None
    elif row:=db.get(ResearchRole,agent.id):
        if not route:raise ValueError('請選擇這個角色要用的模型')
        row.route=route
    else:
        if not route:raise ValueError('請選擇這個角色要用的模型')
        old=L.own_route(db,agent.id);agent.config={**(agent.config or {}),'route':route};db.flush()
        for flow in db.scalars(select(WorkflowEvent)):   # the settings the previous release reads go along
            if L.in_use(db,flow.id):S.follow(db,flow,L.current(db,flow))
            elif L.follows((routes:=flow.config.get('agent_routes') or {}).get(agent.id),old):flow.config={**flow.config,'agent_routes':{**routes,agent.id:route}}


# ---------- reading ----------

def _prompts_of(role,agent):return [of_role(role,agent.name)] if role else [e for e in ENTRIES if e.agent==agent.id]


def can(role,agent):
    if role:return ['name','description','kind','data','fields','route','think','max_calls','daily_budget','enabled','prompts','flow_settings','archive','delete']
    asks=[e for e in ENTRIES if e.agent==agent.id]
    if not asks:return ['enabled']
    return ['enabled','route','max_calls','daily_budget']+(['prompts'] if any(not e.locked for e in asks) else [])+(['ai','think','flow_settings'] if any(s.kind=='ai' for s in OF_ROLE.get(agent.id,[])) else ['ai'] if agent.id==READER else [])


def _kind(role,agent):
    if role:return role.kind
    steps=OF_ROLE.get(agent.id)
    return 'assistant' if not steps else 'summary' if any(s.id=='report' for s in steps) else 'analysis' if any(s.kind=='ai' for s in steps) else steps[0].kind


def _flows(db):
    """Every flow with its steps now and in its draft: [(flow, arranged, [(state, layout, steps)])]"""
    out=[]
    for flow in db.scalars(select(WorkflowEvent).order_by(WorkflowEvent.name)):
        draft=L.one(db,flow.id,'draft');out.append((flow,L.in_use(db,flow.id) is not None,[(state,layout,[s for s,_ in L.steps(db,layout)]) for state,layout in (('in_use',L.current(db,flow)),*((('in_draft',draft.layout),) if draft else ()))]))
    return out


def _flow_rows(db,agent,role,flows,texts):
    """The flows that have this role, and what each has of its own. `texts`: (prompt, scope) of the versions in use."""
    from ...research_runs import models_for
    out=[];shared=own_route(db,agent)
    for flow,arranged,shapes in flows:
        mine={state:[(s,layout) for s in steps if s.agent==agent.id] for state,layout,steps in shapes};here=mine['in_use'] or mine.get('in_draft')
        if not here:continue
        rows=[]
        for step,layout in here:
            row={'id':step.id,'name':step.name,'kind':step.kind}
            if step.kind=='ai':
                route=layout['routes'].get(step.id);row|={'own':{'prompt':(step.prompt,flow.id) in texts,'data':bool((layout.get('data') or {}).get(step.id)),'route':not L.follows(route,shared)},'route':route,'model':models_for(db,flow,step,layout),'data':list(L.reads(layout,role)) if role else list(DATA.get(agent.id,()))}
            rows.append(row)
        out.append({'id':flow.id,'name':flow.name,'in_use':bool(mine['in_use']),'in_draft':bool(mine.get('in_draft')),'arranged':arranged,'steps':rows})
    return out


def shared_by(flows):
    """{setting: the flows a change of the shared one reaches}"""
    return {k:[f['id'] for f in flows if f['in_use'] and any('own' in s and not s['own'][k] for s in f['steps'])] for k in ('prompt','data','route')}


def sheets(db,ids=None,versions=False):
    """All roles, or some. `versions`: with every version of their prompts, not only those that matter now."""
    from ...research_runs import models_of,role_view
    from ..prompts.router import people,viewed
    names=people(db);flows=_flows(db);texts=set(db.execute(select(PromptVersion.prompt,PromptVersion.scope).where(PromptVersion.status=='active')).tuples());roles={x.id:x for x in db.scalars(select(ResearchRole))};out=[]
    agents=[x for x in db.scalars(select(Agent)) if ids is None or x.id in ids]
    agents.sort(key=lambda a:(a.id in roles,roles[a.id].created_at.isoformat() if a.id in roles else '',int(a.id[1:]) if a.id not in roles else 0))
    shown=viewed(db,[e for a in agents for e in _prompts_of(roles.get(a.id),a)],names,versions)
    for agent in agents:
        role=roles.get(agent.id);steps=[L.step_of(role,agent)] if role else OF_ROLE.get(agent.id,[]);codes=list(role.data) if role else list(DATA.get(agent.id,()));may=can(role,agent);route=own_route(db,agent);used=_flow_rows(db,agent,role,flows,texts)
        out.append({'id':agent.id,'name':agent.name,'description':agent.description,'made':bool(role),'kind':_kind(role,agent),'enabled':agent.enabled,'archived':bool(role and role.archived),
            'steps':[{k:getattr(s,k) for k in ('id','name','kind','does','reads','makes')} for s in steps],'prompts':[shown[e.id] for e in _prompts_of(role,agent)],
            'data':codes,'reads':'、'.join(dict.fromkeys(s.reads for s in steps)) if steps else READS.get(agent.id,''),'private':data.private(codes),
            'ai':agent.llm_enabled,'route':route,'model':models_of(db,agent,route,thinking(route,next((s for s in steps if s.kind=='ai'),None))) if 'route' in may else None,
            'max_calls':int((agent.config or {}).get('max_calls',4)),'daily_budget':float((agent.config or {}).get('daily_budget',0)),'fields':role.fields if role else [],'makes':'；'.join(dict.fromkeys(s.makes for s in steps)) if steps else '；'.join(dict.fromkeys(e.output for e in _prompts_of(role,agent))),
            'flows':used,'shared_by':shared_by(used),'ready':all(P.begun(db,e.id) for e in _prompts_of(role,agent)),'can':may,'fixed':{k:v for k,v in FIXED.items() if k not in may},'template':role.template if role else '','trial':{k:v for k,v in role.trial.items() if k!='by'} or None if role else None,
            'created_by':names.get(role.created_by,'') if role else '','updated_at':role.updated_at if role else None,**role_view(db,agent)})
    return out


def sheet(db,rid,versions=True):
    found=sheets(db,{rid},versions)
    if not found:raise HTTPException(404,'找不到這個角色')
    return found[0]


# ---------- saving ----------

def _now(db,role,agent):
    """What the simple settings are at the moment."""
    config=agent.config or {};return {'name':agent.name,'description':agent.description,'enabled':agent.enabled,'ai':agent.llm_enabled,'route':own_route(db,agent),'max_calls':int(config.get('max_calls',4)),'daily_budget':float(config.get('daily_budget',0)),
        'kind':role.kind if role else _kind(role,agent),'data':list(role.data) if role else list(DATA.get(agent.id,())),'fields':role.fields if role else []}


def same_name(db,name,but=''):
    if db.scalar(select(Agent.id).where(Agent.name==name,Agent.id!=but).limit(1)):raise ValueError('已經有同名的角色')


def _drafts(db,agent,role,texts,user_id):
    """The texts that say something new, as drafts. One that is in use or already the draft is left alone."""
    out=[]
    for x in texts:
        entry=entry_of(db,x.id)
        if entry.agent!=agent.id:raise HTTPException(404,'這個 prompt 不屬於這個角色')
        P.editable(db,x.id);P.check_scope(db,entry,x.scope);text=P.typed(x.text);used=P.in_use(db,x.id,x.scope);draft=P.one(db,x.id,x.scope,'draft')
        if (used or not role) and text==P.typed(used.text if used else entry.text) or draft and (text,P.typed(x.note))==(draft.text,draft.note):continue
        out.append(P.save_draft(db,x.id,x.scope,x.text,x.note,user_id))
    return out


def _flow_settings(db,agent,role,rows,user_id):
    """Into the draft of a flow that was arranged, one made of the version in use if there is none; at once into the others.
    ([flows that have a draft with it now], whether anything changed)"""
    drafts=[];changed=False
    for x in rows:
        flow=db.get(WorkflowEvent,x.flow);sent=x.model_fields_set&{'route','data'}
        if not flow:raise HTTPException(404,'找不到這個流程')
        draft=L.one(db,flow.id,'draft');arranged=L.in_use(db,flow.id) is not None or draft is not None;layout=draft.layout if draft else L.current(db,flow)
        step=next((s for s,_ in L.steps(db,layout) if s.id==x.step and s.kind=='ai' and s.agent==agent.id),None)
        if not step:raise HTTPException(404,f'「{flow.name}」沒有這個角色的 AI 步驟')
        if 'data' in sent and x.data is not None and not role:raise HTTPException(409,FIXED['data']+'。')
        if x.route:L.sound(db,x.route.model_dump())
        if arranged:
            new=lambda key,value:{**{k:v for k,v in (layout.get(key) or {}).items() if k!=step.id},**({step.id:value} if value else {})}
            wanted=L.tidy(db,L.Layout.model_validate({**layout,**({'routes':new('routes',x.route.model_dump() if x.route else None)} if 'route' in sent else {}),**({'data':new('data',x.data)} if 'data' in sent else {})}).model_dump())
            if wanted==L.tidy(db,L.Layout.model_validate(layout).model_dump()):continue
            row,_=S.save_draft(db,flow,L.Layout.model_validate(wanted),draft.note if draft else '',user_id);drafts.append({'id':flow.id,'name':flow.name,'version':row.version});changed=True
        elif 'route' in sent:
            routes=flow.config.get('agent_routes') or {};shared=L.own_route(db,agent.id);now_=None if L.follows(routes.get(agent.id),shared) else L.merged(routes.get(agent.id),shared);new=x.route.model_dump() if x.route else None
            if L.follows(new,shared):new=None
            if new==(now_ and {'think':None,**now_}):continue
            kept=new or shared;flow.config={**flow.config,'agent_routes':{**{k:v for k,v in routes.items() if k!=agent.id},**({agent.id:kept} if kept else {})}};flow.updated_at=now();changed=True
    return list({x['id']:x for x in drafts}.values()),changed


def save(db,rid,values,user_id):
    """All that was sent, or nothing of it. (what changed, [(draft, whether it is a new one)], [flows that have a draft with it now])"""
    agent=db.scalar(select(Agent).where(Agent.id==rid).with_for_update().execution_options(populate_existing=True))
    if not agent:raise HTTPException(404,'找不到這個角色')
    role=db.get(ResearchRole,rid);may=can(role,agent);was=_now(db,role,agent);sent=values.model_dump(exclude_unset=True,exclude={'prompts','flow_settings'});changed=[]
    for k in ('name','description'):
        if k in sent:sent[k]=P.typed(sent[k])
    if 'name' in sent and not sent['name']:raise ValueError('請輸入角色名稱')
    if 'fields' in sent:sent['fields']=[x.model_dump() for x in values.fields]
    if sent.get('route'):sent['route']=values.route.model_dump()
    for k,new in sent.items():
        if new==was[k] or k=='route' and new and was[k] and new=={'think':None,**was[k]}:continue
        if k not in may:raise HTTPException(409,FIXED[k]+'。')
        if k=='name':same_name(db,new,rid);agent.name=new
        elif k=='description':agent.description=new
        elif k=='enabled':
            if new and role and role.archived:raise ValueError('這個角色已經封存，請先取消封存')
            agent.enabled=new
        elif k=='ai':agent.llm_enabled=new
        elif k=='route':
            if new:L.sound(db,new)
            set_route(db,agent,new)
        elif k in ('max_calls','daily_budget'):agent.config={**(agent.config or {}),k:new}
        else:setattr(role,k,new)
        changed.append(k)
    db.flush()
    for k in ('prompts','flow_settings'):
        if getattr(values,k) and k not in may:raise HTTPException(409,FIXED[k]+'。')
    drafts=_drafts(db,agent,role,values.prompts,user_id)
    if drafts:changed.append('prompts')
    flow_drafts,moved=_flow_settings(db,agent,role,values.flow_settings,user_id)
    if moved:changed.append('flow_settings')
    if role and set(changed)-{'prompts','flow_settings'}:role.updated_at=now()
    db.flush();return changed,drafts,flow_drafts
