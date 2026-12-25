"""Explicit per-schedule cloud/local routing; every inference keeps its own budget record."""
from datetime import datetime
from .models import Provider
from .db import now,transaction
from .llm import RULES,ModelFailed,analyze

AGAIN=30   # seconds: with less than that left, a second try has no chance


class RouteFailed(ValueError):
    def __init__(self,attempts):
        self.attempts=attempts
        super().__init__('排程指定模型未完成，保留規則摘要；詳見模型用量與路由紀錄')
        self.why=attempts[-1].get('why','') if attempts else ''


def schedule_route(config):
    if not config.get('llm_mode'):return None
    return {key:config.get(key) for key in ('llm_mode','local_provider_id','cloud_provider_id')}


def left(until):
    """Seconds until then, or None when nothing waits for it."""
    return None if until is None else ((datetime.fromisoformat(until) if isinstance(until,str) else until)-now()).total_seconds()


def failure(exc,said):
    """What an attempt that failed leaves behind. `said`: also what the model wrote and which words were refused."""
    return {'status':exc.status,'why':exc.why,'seconds':exc.seconds,**({'check':exc.status} if exc.status in RULES else {}),**({'said':exc.said,'words':exc.words} if said and exc.said else {})}


def tries(agent_id,evidence,until=None,think=None,tokens=0,said=False,**options):
    """Ask once, and once more without thinking when a step that may think did so until nothing fitted any more. No other
    failure is worth a second try: the same question gets the same answer. Returns (result, what was tried), with how much of the
    evidence each try was given and what had to stay out."""
    done=[]
    while True:
        rest=left(until);read={}
        if rest is not None and rest<5:raise Failed('時間不夠，沒有再問模型',done)
        try:
            result=analyze(agent_id,evidence,think=think,tokens=tokens,read=read,**({'seconds':rest} if rest is not None else {}),**({'again':True} if done else {}),**options)
            return result,done+[{'think':think,'status':'ok','why':'',**read}]
        except ModelFailed as exc:
            late=exc.status=='timeout' and rest is not None and exc.seconds>=rest-2
            done=done+[{'think':think,**read,**failure(exc,said),**({'status':'late','why':'時間到了還沒有寫完，先用已經完成的結果'} if late else {})}];rest=left(until)
            if exc.status!='truncated' or not think or rest is not None and rest<AGAIN:raise Failed(done[-1]['why'],done) from None
            think=False
        except ValueError as exc:   # refused before anything was asked: a limit
            if not done:raise
            raise Failed(done[-1]['why']+'；沒有再試一次：'+str(exc),done) from None


class Failed(ModelFailed):
    """With everything that was tried."""
    def __init__(self,why,done):super().__init__(why,done[-1]['status'] if done else 'late');self.done=done


def shareable(attempts):
    """What was tried, without what the model wrote: for reports and everything else that is not the record of a step."""
    return [{k:v for k,v in x.items() if k not in ('said','words')} for x in attempts]


def analyze_routed(agent_id,evidence,route=None,provider_id=None,local_only=False,http=None,**options):
    """`until`: when the answer is needed. `think`: whether the model may think first (None: as its own setting says).
    `said`: attempts that failed also keep what the model wrote."""
    options={k:v for k,v in {**options,'http':http}.items() if v is not None}
    if not route:return tries(agent_id,evidence,provider_id=provider_id,local_only=local_only,**options)[0],[]
    mode=route.get('llm_mode')
    if mode not in ('cloud_only','local_only','local_then_cloud'):raise ValueError('不支援的模型路由')
    targets=[]
    if mode in ('local_only','local_then_cloud'):targets.append(('local',route.get('local_provider_id')))
    if mode in ('cloud_only','local_then_cloud'):targets.append(('cloud',route.get('cloud_provider_id')))
    attempts=[]
    for n,(location,pid) in enumerate(targets,1):
        where={'location':location,'provider_id':pid}
        try:
            with transaction() as db:
                provider=db.get(Provider,pid) if pid else None
                if not provider:raise ValueError('尚未選擇'+('地端' if location=='local' else '雲端')+'模型')
                if (provider.kind=='ollama')!=(location=='local'):raise ValueError('模型類型與指定路由不符')
            result,done=tries(agent_id,evidence,provider_id=pid,local_only=location=='local',**options)
            return result,attempts+[{**where,**x,'status':'ok' if x['status']=='ok' else 'failed'} for x in done]
        except ValueError as exc:
            done=getattr(exc,'done',None) or [{'why':getattr(exc,'why',str(exc))}]
            attempts+=[{**where,**x,'status':'failed','reason':str(exc)} for x in done];attempts[-1]['why']=getattr(exc,'why',str(exc))
            if n<len(targets):
                from .core.metrics import LLM_FALLBACK,module_for
                LLM_FALLBACK.labels(module_for(agent_id),location).inc()
    raise RouteFailed(attempts)
