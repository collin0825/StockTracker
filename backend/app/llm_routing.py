"""Explicit per-schedule cloud/local routing; every inference keeps its own budget record."""
from .models import Provider
from .db import transaction
from .llm import analyze


class RouteFailed(ValueError):
    def __init__(self,attempts):
        self.attempts=attempts
        super().__init__('排程指定模型未完成，保留規則摘要；詳見模型用量與路由紀錄')
        self.why=attempts[-1].get('why','') if attempts else ''


def schedule_route(config):
    if not config.get('llm_mode'):return None
    return {key:config.get(key) for key in ('llm_mode','local_provider_id','cloud_provider_id')}


def analyze_routed(agent_id,evidence,route=None,provider_id=None,local_only=False,http=None,**analysis_options):
    if not route:return analyze(agent_id,evidence,http=http,provider_id=provider_id,local_only=local_only,**analysis_options),[]
    mode=route.get('llm_mode')
    if mode not in ('cloud_only','local_only','local_then_cloud'):raise ValueError('不支援的模型路由')
    targets=[]
    if mode in ('local_only','local_then_cloud'):targets.append(('local',route.get('local_provider_id')))
    if mode in ('cloud_only','local_then_cloud'):targets.append(('cloud',route.get('cloud_provider_id')))
    attempts=[]
    for location,pid in targets:
        try:
            with transaction() as db:
                provider=db.get(Provider,pid) if pid else None
                if not provider:raise ValueError('尚未選擇'+('地端' if location=='local' else '雲端')+'模型')
                if (provider.kind=='ollama')!=(location=='local'):raise ValueError('模型類型與指定路由不符')
            result=analyze(agent_id,evidence,http=http,provider_id=pid,local_only=location=='local',**analysis_options)
            attempts.append({'location':location,'provider_id':pid,'status':'ok'})
            return result,attempts
        except ValueError as exc:
            attempts.append({'location':location,'provider_id':pid,'status':'failed','reason':str(exc),'why':getattr(exc,'why',str(exc))})
            if len(attempts)<len(targets):
                from .core.metrics import LLM_FALLBACK,module_for
                LLM_FALLBACK.labels(module_for(agent_id),location).inc()
    raise RouteFailed(attempts)
