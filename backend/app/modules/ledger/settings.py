"""Ledger and advisor settings, stored in app_settings['ledger']."""
from typing import Literal
from pydantic import BaseModel,ConfigDict,Field
from ...models import AppSetting,Agent,Provider

KEY='ledger'
# Calibrated on bge-m3 with normalised Taiwanese merchant names (docs/ledger.md):
# same-merchant pairs ranged 0.47–0.92, different merchants peaked at 0.83.
DEFAULT_SIMILARITY=0.85


class Route(BaseModel):
    model_config=ConfigDict(extra='forbid')
    llm_mode:Literal['off','local_only','local_then_cloud','cloud_only']='off'
    local_provider_id:str|None=None
    cloud_provider_id:str|None=None


class LedgerSettings(BaseModel):
    model_config=ConfigDict(extra='forbid')
    similarity_threshold:float=Field(DEFAULT_SIMILARITY,ge=.5,le=.99)
    review_threshold:float=Field(.7,ge=0,le=1)
    memorize_llm:bool=True
    match_window_days:int=Field(3,ge=0,le=10)
    budget_alerts:bool=True
    budget_alert_levels:list[float]=Field(default_factory=lambda:[.8,1.0])
    classify_route:Route=Field(default_factory=Route)
    advisor_route:Route=Field(default_factory=Route)


def load(db):
    row=db.get(AppSetting,KEY)
    return LedgerSettings.model_validate(row.value if row else {})


def save(db,data):
    for route in (data.classify_route,data.advisor_route):
        for pid,local in ((route.local_provider_id,True),(route.cloud_provider_id,False)):
            if not pid:continue
            provider=db.get(Provider,pid)
            if not provider:raise ValueError('選擇的模型設定不存在')
            if (provider.kind=='ollama')!=local:raise ValueError('地端欄位只能選 Ollama，雲端欄位只能選雲端供應商')
        if route.llm_mode in ('local_only','local_then_cloud') and not route.local_provider_id:raise ValueError('請選擇地端模型')
        if route.llm_mode in ('cloud_only','local_then_cloud') and not route.cloud_provider_id:raise ValueError('請選擇雲端模型')
    row=db.get(AppSetting,KEY)
    if row:row.value=data.model_dump()
    else:db.add(AppSetting(key=KEY,value=data.model_dump()))
    # The route decides; the agent flag only mirrors it so analyze() permits the call.
    for aid,route in (('A9',data.classify_route),('A10',data.advisor_route)):
        agent=db.get(Agent,aid)
        if agent:agent.llm_enabled=route.llm_mode!='off'
    return data


def route_dict(route):
    return None if route.llm_mode=='off' else route.model_dump()
