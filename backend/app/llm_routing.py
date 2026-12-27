"""Explicit per-schedule cloud/local routing; every inference keeps its own budget record."""
from datetime import datetime
from .models import Provider
from .db import now,transaction
from .llm import RULES,ModelFailed,analyze

AGAIN=30   # seconds: with less than that left, a second try has no chance
REWRITE_ON=('invalid_claims','invalid_output','invalid_evidence')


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
    return {'status':exc.status,'error':exc.status,'why':exc.why,'seconds':exc.seconds,**({'check':exc.status} if exc.status in RULES else {}),**({'said':exc.said,'words':exc.words} if said and exc.said else {})}


def _retry_note(exc):
    """Specific feedback for a second try when the first answer failed validation."""
    if exc.status=='invalid_claims':
        words='、'.join('「'+w+'」' for w in exc.words[:6])
        lines='\n'.join(f'- {s}' for s in exc.offending[:3])
        return (
            f'【重寫要求】你上一次的回答未通過檢查（{exc.why}）。'
            + (f'被擋下的詞為：{words}。' if words else '')
            + (f'\n有問題的句子：\n{lines}\n' if lines else '')
            + '請只改寫包含這些字詞或數字的句子，改用質性描述，不可出現阿拉伯數字加單位（%、元、點、億、萬、年、月、日）或「最高／最低／最強／最弱／第一名／排名第一」等排名用語；其餘合格內容與證據編號請保留。'
        )
    if exc.status=='invalid_evidence':
        return f'【重寫要求】你上一次的回答未通過證據檢查（{exc.why}）。每個重點的 evidence_ids 必須非空，且只能填寫輸入資料 items 中實際提供的編號（例如 e1、e2），請修正後重新輸出完整 JSON。'
    if exc.status=='invalid_output':
        return f'【重寫要求】你上一次的回答未通過格式檢查（{exc.why}）。請嚴格遵守指定的 JSON 結構、必填欄位與字數限制，直接輸出完整合法的 JSON。'
    return ''


def tries(agent_id,evidence,until=None,think=None,tokens=0,said=False,**options):
    """Ask once, and at most once more when the failure is fixable:
    - `truncated` with thinking on: retry without thinking so the answer fits.
    - `invalid_claims`, `invalid_output`, `invalid_evidence`: retry with the failure reason and blocked words so the model
      rewrites those sentences; on a second `invalid_claims`, `analyze()` trims only the offending parts if enough remains.
    Never asks more than twice, and skips the retry when less than `AGAIN` seconds remain. Returns (result, what was tried),
    with how much of the evidence each try was given and what had to stay out."""
    done=[];note=''
    while True:
        rest=left(until);read={}
        if rest is not None and rest<5:raise Failed('時間不夠，沒有再問模型',done)
        try:
            second=bool(done)
            result=analyze(agent_id,evidence,think=think,tokens=tokens,read=read,**({'seconds':rest} if rest is not None else {}),**({'again':True,'retry_note':note,'allow_trim':True} if second else {}),**options)
            return result,done+[{'think':think,'status':'ok','why':'',**read}]
        except ModelFailed as exc:
            late=exc.status=='timeout' and rest is not None and exc.seconds>=rest-2
            done=done+[{'think':think,**read,**failure(exc,said),**({'status':'late','error':'late','why':'時間到了還沒有寫完，先用已經完成的結果'} if late else {})}];rest=left(until)
            can_retry=len(done)<2 and (rest is None or rest>=AGAIN)
            if not can_retry:raise Failed(done[-1]['why'],done) from None
            if exc.status=='truncated' and think:
                think=False;note=''
            elif exc.status in REWRITE_ON:
                note=_retry_note(exc)
            else:
                raise Failed(done[-1]['why'],done) from None
        except ValueError as exc:   # refused before anything was asked: a limit
            if not done:raise
            raise Failed(done[-1]['why']+'；沒有再試一次：'+str(exc),done) from None


class Failed(ModelFailed):
    """With everything that was tried."""
    def __init__(self,why,done):super().__init__(why,done[-1]['status'] if done else 'late');self.done=done


def shareable(attempts):
    """What was tried, without what the model wrote: for reports and everything else that is not the record of a step."""
    return [{k:v for k,v in x.items() if k not in ('said','words','removed_words')} for x in attempts]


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
