"""The steps of a flow in layers: downloads → layer 1 → layer 2 … → summary → message.

Steps in one layer do not wait for each other; every step gets the results of all layers above it. There are no lines to
draw, so there is nothing that could go round in a circle. As soon as a model is asked anywhere, the summary is part of the
flow and stays at the end. A flow without a version of its own has the steps of its `agent_ids`, in one layer.

A role has settings all flows share. What a flow has of its own is in its layout: `routes` (the model) and `data` (what a role
may read); a prompt of its own is a version with the flow as its scope. What is not there follows the role, and so does a
model that is the same as the one of the role.
"""
from typing import Literal
from pydantic import Field,model_validator
from sqlalchemy import select
from ...flow_steps import BY_ID,Step,steps_of
from ...models import Agent,Provider,Source
from ...schemas import Strict
from ..prompts.catalogue import MADE
from . import data
from .models import FlowVersion,ResearchRole

DOWNLOADS=('tw','us','news')
PROGRAMS=('quality','screen','monitor')
BLOCKS=('digest',)+PROGRAMS     # of the program itself, in a layer
MAX_AI=10
MAX_LAYERS=8
ROUTED={'A3':'digest','A6':'report'}


class Route(Strict):
    """Which model a step asks. `think`: whether it may think first; None leaves that to the step."""
    llm_mode:Literal['local_only','cloud_only','local_then_cloud']
    local_provider_id:str|None=None
    cloud_provider_id:str|None=None
    think:bool|None=None

    @model_validator(mode='after')
    def named(self):
        if self.llm_mode!='cloud_only' and not self.local_provider_id:raise ValueError('請選擇地端模型')
        if self.llm_mode!='local_only' and not self.cloud_provider_id:raise ValueError('請選擇雲端模型')
        return self


class Layout(Strict):
    downloads:list[str]=Field(default_factory=list,max_length=3)
    sources:list[str]=Field(default_factory=list,max_length=100)
    layers:list[list[str]]=Field(default_factory=list,max_length=MAX_LAYERS)
    summary:bool=True
    send:bool=True
    routes:dict[str,Route]=Field(default_factory=dict,max_length=MAX_AI+2)
    data:dict[str,list[str]]=Field(default_factory=dict,max_length=MAX_AI)

    @model_validator(mode='after')
    def in_order(self):
        self.layers=[x for x in self.layers if x];blocks=self.blocks()
        if len(set(self.downloads))!=len(self.downloads) or set(self.downloads)-set(DOWNLOADS):raise ValueError('下載資料只能放'+''.join('「'+BY_ID[x].name+'」' for x in DOWNLOADS)+'，而且各放一次')
        if len(set(blocks))!=len(blocks):raise ValueError('同一個方塊在一個流程裡只能放一次')
        if wrong:=set(blocks)&(set(BY_ID)-set(BLOCKS)):raise ValueError('「'+BY_ID[wrong.pop()].name+'」有固定的位置，不能放進這一層')
        if self.models():self.summary=True
        if not self.summary:self.send=False
        asked=self.models();self.routes={k:v for k,v in self.routes.items() if k in asked};self.data={k:known_data(v) for k,v in self.data.items() if k in asked}
        if set(self.data)&set(BY_ID):raise ValueError('內建步驟讀的資料由程式準備好，不能更改')
        if len(self.models())>MAX_AI:raise ValueError(f'一個流程最多 {MAX_AI} 個 AI 步驟（含彙整），目前 {len(self.models())} 個')
        return self

    def blocks(self):return [x for layer in self.layers for x in layer]
    def models(self):
        asked=[x for x in self.blocks() if x not in PROGRAMS];return asked+['report'] if asked or self.summary else []


def known_data(codes):
    """In the order of the list, or refused."""
    if set(codes)-set(data.BY_ID):raise ValueError('有不能提供給角色的資料')
    if not codes:raise ValueError('請至少選一種可以讀的資料')
    return [x.id for x in data.DATA if x.id in codes]


def known_route(route):
    """What an older release may have left in the settings of a flow, without what is not a route."""
    kept={k:route.get(k) for k in Route.model_fields if k!='think' or k in route} if route else {}
    return kept if kept.get('llm_mode') else None


def origin(flow):
    """The steps of `agent_ids`, as layers. What the flow did before anybody arranged it."""
    ids=flow.agent_ids;routes=flow.config.get('agent_routes') or {}
    return {'downloads':[s for a,s in (('A1','tw'),('A2','us'),('A3','news')) if a in ids],'sources':list(flow.source_ids),'layers':[x for x in [[s for a,s in (('A3','digest'),('A4','quality'),('A5','screen'),('A8','monitor')) if a in ids]] if x],
        'summary':'A6' in ids,'send':'A7' in ids,'routes':{s:r for a,s in ROUTED.items() if (r:=known_route(routes.get(a)))},'data':{}}


def mirrored(layout):
    """The other way round, as far as it goes: what `agent_ids` say when a version is in use. Roles somebody made are not in it."""
    has=set(layout['downloads'])|{x for layer in layout['layers'] for x in layer}
    return [a for a,of in (('A1',{'tw'}),('A2',{'us'}),('A3',{'news','digest'}),('A4',{'quality'}),('A5',{'screen'})) if of&has]+(['A6'] if layout['summary'] else [])+(['A7'] if layout['send'] else [])+(['A8'] if 'monitor' in has else [])


def one(db,flow_id,status):return db.scalar(select(FlowVersion).where(FlowVersion.flow_id==flow_id,FlowVersion.status==status))


def in_use(db,flow_id):
    """The version a run has to follow, or None for the steps of `agent_ids`."""
    row=one(db,flow_id,'active');return None if not row or row.origin else row


def current(db,flow):
    row=in_use(db,flow.id);return row.layout if row else origin(flow)


# ---------- the steps of a layout ----------

def made(db,ids):
    """Roles by their number: (role, agent)."""
    return {r.id:(r,a) for r,a in db.execute(select(ResearchRole,Agent).join(Agent,Agent.id==ResearchRole.id).where(ResearchRole.id.in_(ids)))}


def reads(layout,role):return (layout.get('data') or {}).get(role.id) or role.data


def step_of(role,agent,layout=None):
    return Step(role.id,agent.name,'ai',role.id,agent.description,data.names(*(x for x in reads(layout or {},role) if x in data.BY_ID)),'看法、摘要、最多三個重點與反方理由，交給下面的每一層',prompt=MADE+role.id)


def steps(db,layout):
    """[(step, layer)] in the order they are shown: downloads in layer 0, the summary below the last one, the message after it."""
    known=made(db,layout_roles(layout));out=[(BY_ID[x],0) for x in DOWNLOADS if x in layout['downloads']]
    for n,layer in enumerate(layout['layers'],1):out+=[(BY_ID[x] if x in BY_ID else step_of(*known[x],layout),n) for x in layer if x in BY_ID or x in known]
    last=len(layout['layers'])+1
    return out+([(BY_ID['report'],last)] if layout['summary'] else [])+([(BY_ID['send'],last+1)] if layout['send'] else [])


def steps_in(db,flow):
    """As above, for the flow as it is now."""
    row=in_use(db,flow.id);return steps(db,row.layout) if row else [(x,None) for x in steps_of(flow.agent_ids)]


def layout_roles(layout):return [x for layer in layout['layers'] for x in layer if x not in BY_ID]


def own_route(db,role_id):
    """The model a role asks unless a flow says otherwise, or None."""
    role=db.get(ResearchRole,role_id);agent=None if role else db.get(Agent,role_id)
    return (role.route if role else (agent.config or {}).get('route') if agent else None) or None


def route_of(db,flow,step,layout=None):
    """Which model a step asks: as the flow says, or as the role says."""
    return merged((layout or current(db,flow))['routes'].get(step.id),own_route(db,step.agent))


def merged(of_flow,own):return {**of_flow,'think':own.get('think')} if of_flow and own and of_flow.get('think') is None else of_flow or own


def _asks(route):return {'think':route.get('think'),**{k:route.get(k) for k,other in (('local_provider_id','cloud_only'),('cloud_provider_id','local_only')) if route['llm_mode']!=other}}


def follows(of_flow,own):
    """Whether a flow asks what the role asks everywhere, said or unsaid."""
    return not of_flow or bool(own) and (of_flow['llm_mode'],_asks(merged(of_flow,own)))==(own['llm_mode'],_asks(own))


def tidy(db,layout):
    """Without settings that are the same as those of the role: the flow goes on following it when they are changed."""
    known=made(db,layout_roles(layout));agent=lambda sid:BY_ID[sid].agent if sid in BY_ID else sid
    return {**layout,'routes':{k:v for k,v in layout['routes'].items() if not follows(v,own_route(db,agent(k)))},'data':{k:v for k,v in (layout.get('data') or {}).items() if k in known and v!=known[k][0].data}}


def sound(db,route):
    """Whether the models of a route exist and are where it says."""
    for key,mode in (('local_provider_id','cloud_only'),('cloud_provider_id','local_only')):
        if route['llm_mode']==mode:continue
        row=db.get(Provider,route[key])
        if not row:raise ValueError('選擇的模型設定不存在')
        if (row.kind=='ollama')!=(mode=='cloud_only'):raise ValueError('地端只能選 Ollama 模型，雲端只能選雲端模型')


# ---------- is it sound ----------

def problems(db,layout):
    """What has to be put right before a layout can be used, in words. A draft may still have some."""
    out=[];known=made(db,layout_roles(layout))
    if not layout['downloads'] and not layout['layers']:out.append('流程是空的，請至少放一個方塊')
    for x in layout_roles(layout):
        if x not in known:out.append('有一個角色已經被刪除，請把它移除')
        elif known[x][0].archived:out.append('「'+known[x][1].name+'」已經封存，請移除或先取消封存')
    if gone:=set(layout['sources'])-set(db.scalars(select(Source.id).where(Source.id.in_(layout['sources'])))):out.append(f'有 {len(gone)} 個資料來源已經不存在')
    if layout['downloads'] and not layout['sources']:out.append('下載資料還沒有選來源')
    for sid,route in layout['routes'].items():
        for kind,pid in (('local',route.get('local_provider_id')),('cloud',route.get('cloud_provider_id'))):
            if not pid or route['llm_mode']=={'local':'cloud_only','cloud':'local_only'}[kind]:continue
            row=db.get(Provider,pid)
            if not row:out.append('「'+label(db,sid)+'」選的模型已經不存在')
            elif (row.kind=='ollama')!=(kind=='local'):out.append('「'+label(db,sid)+'」選的模型和執行方式不符')
    return out


def notices(db,layout):
    """Worth knowing, but no reason to stop."""
    known=made(db,layout_roles(layout));off={x.id for x in db.scalars(select(Agent).where(Agent.enabled.is_(False)))};out=[]
    for step,_ in steps(db,layout):
        if step.agent in off:out.append('「'+step.name+'」的角色已經停用，執行時會跳過')
    for n,layer in enumerate(layout['layers'],1):
        for x in layer:
            if x in known and known[x][0].kind=='objection' and not any(y not in PROGRAMS for up in layout['layers'][:n-1] for y in up):out.append('「'+known[x][1].name+'」上面沒有任何 AI 結論，沒有東西可以檢查，請放到其他角色的下面')
    return out


def label(db,sid):
    if sid in BY_ID:return BY_ID[sid].name
    agent=db.get(Agent,sid);return agent.name if agent else '已刪除的角色'
