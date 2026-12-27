"""Native provider adapters. All real inference is OFF until explicitly configured."""
import base64
import json
import re
import os
import time
from datetime import datetime,timezone,timedelta
from decimal import Decimal
from urllib.parse import urlparse,quote
from zoneinfo import ZoneInfo
import httpx
from pydantic import ValidationError
from sqlalchemy import select,func
from .config import settings
from .connectors import client,api_key
from .db import transaction,now
from .evidence import less,numbered,packed_up,told
from .models import Provider,Budget,Usage,Agent
from .schemas import ResearchOutput
from .runtime import llm_flags
from .core.metrics import record_llm
from .core import quota
from .modules.prompts.catalogue import BY_ID,compose

TRIAL_CALLS=30   # in 24 hours, for trying out prompts; the calls of the reports are not touched
NUMBER_CLAIMS=re.compile(r'\d[\d,.]*\s*(?:%|％|元|點|億|萬|年|月|日)')
RANK_CLAIMS=re.compile(
    r'最高(?!(?:戒備|警戒|法院|檢察署|行政法院|人民(?:法院|檢察院)|領導人|指導原則|當局|主管機關|決策|統帥|指揮|層級|規格|標準|等級|權力|機密|榮譽))'
    r'|最低(?!(?:工資|薪資|限度|門檻|標準|要求|保障|生活|氣溫|溫))'
    r'|最強(?!(?:烈|寒流|冷氣團))'
    r'|最弱|排名第一|第一名'
)
CLAIMS=re.compile(f'{NUMBER_CLAIMS.pattern}|{RANK_CLAIMS.pattern}')
SENTENCE_SPLIT=re.compile(r'(?<=[。！？!?；;\n])')


def find_claims(text):
    """Blocked numeric or ranking claims in `text`, in order of first appearance. One shared rule for all flows and roles."""
    return list(dict.fromkeys(CLAIMS.findall(text or '')))


def claim_tags(words):
    """Safe summary of blocked claims for notices: fixed ranking words and whether a number appeared; never quotes numbers or stocks."""
    ranks=list(dict.fromkeys(w for w in (words or ()) if RANK_CLAIMS.fullmatch(w)))
    has_num=any(NUMBER_CLAIMS.fullmatch(w) for w in (words or ()))
    return ranks,has_num


def _clean_summary(text):
    """Drop only the sentences in `summary` that contain blocked claims. Returns (cleaned, dropped_count)."""
    parts=[s for s in SENTENCE_SPLIT.split(text or '') if s.strip()]
    kept=[s for s in parts if not find_claims(s)]
    return ''.join(kept).strip(),len(parts)-len(kept)


def trim_claims(result,output_model):
    """On a second attempt that failed only `invalid_claims`, drop the offending sentences/items when enough remains.
    Returns (validated_model, trimmed_notes) or None if not enough remains or required fields (replies/extra) are tainted."""
    data=result.model_dump(by_alias=True);trimmed=[]
    if getattr(result,'replies',None) is not None:
        if any(find_claims(r.get('reason','')) for r in (data.get('replies') or {}).values()):return None
    if getattr(result,'extra',None) is not None:
        if any(isinstance(v,str) and find_claims(v) for v in (data.get('extra') or {}).values()):return None
    summary,dropped_s=_clean_summary(data.get('summary',''))
    if not summary:return None
    if dropped_s:trimmed.append(f'總結 {dropped_s} 句');data['summary']=summary
    if 'observations' in data:
        obs=data.get('observations') or []
        kept=[o for o in obs if not find_claims(' '.join([o.get('topic',''),o.get('summary',''),o.get('invalidation',''),*(o.get('counterpoints') or [])]))]
        if not kept:return None
        if len(kept)<len(obs):trimmed.append(f'{len(obs)-len(kept)} 個重點');data['observations']=kept
        miss=data.get('missing_data') or [];kept_m=[m for m in miss if not find_claims(m)]
        if len(kept_m)<len(miss):trimmed.append(f'待補資料 {len(miss)-len(kept_m)} 項');data['missing_data']=kept_m
    elif 'findings' in data:
        items=data.get('findings') or []
        kept=[f for f in items if not find_claims(f.get('text',''))]
        if not kept:return None
        if len(kept)<len(items):trimmed.append(f'{len(items)-len(kept)} 個重點');data['findings']=kept
        cps=data.get('counterpoints') or [];kept_c=[c for c in cps if not find_claims(c)]
        if len(kept_c)<len(cps):trimmed.append(f'反方理由 {len(cps)-len(kept_c)} 項');data['counterpoints']=kept_c
        miss=data.get('missing') or [];kept_m=[m for m in miss if not find_claims(m)]
        if len(kept_m)<len(miss):trimmed.append(f'缺少事項 {len(miss)-len(kept_m)} 項');data['missing']=kept_m
    else:return None
    if not trimmed:return None
    try:cleaned=output_model.model_validate(data)
    except ValidationError:return None
    if find_claims(' '.join(cleaned.words())):return None
    return cleaned,trimmed


class ModelFailed(ValueError):
    """The message is what the ledger and the reports always said; `why` says what exactly was wrong with the answer. `said` is
    that answer and `words` what in it was refused: only for the record of a step, which administrators alone can read."""
    def __init__(self,why,status='',seconds=0,said='',words=(),offending=()):
        super().__init__('模型呼叫或證據驗證失敗；保留成本紀錄並改用規則報告');self.why=why;self.status=status;self.seconds=seconds;self.said=said[:SAID];self.words=list(words)[:20];self.offending=list(offending)[:4]


class Stopped(ModelFailed):
    """Somebody stopped the trial."""
    def __init__(self):super().__init__('已取消','cancelled')


SAID=6000   # characters
# The checks an answer has to pass, by the status it gets when it does not.
RULES={'truncated':'長度：要在輸出上限以內寫完','invalid_output':'格式：要照規定的欄位和字數','invalid_evidence':'證據：每個重點都要引用提供給它的證據','invalid_claims':'數字與排名：由程式的表格提供，AI 不能自己寫'}


PART={'summary':'說明','observations':'重點','topic':'標題','evidence_ids':'引用的證據','counterpoints':'反向觀察','invalidation':'失效條件','missing_data':'待補資料',
    'findings':'重點','text':'內容','stance':'看法','missing':'缺少什麼','extra':'額外欄位','about':'反對的對象','replies':'對反方意見的回應','decision':'採納或不採納',
    'answer':'回答','used_calls':'引用的資料','citations':'引用的段落','category_id':'分類','confidence':'把握程度','reason':'理由','name':'名稱','description':'說明','factors':'條件','weight':'權重'}


def format_problems(exc):
    """Which part of an answer has the wrong shape, in words."""
    out=[]
    for e in exc.errors(include_url=False,include_input=False):
        loc,limit=e['loc'],e.get('ctx') or {};names=[f'第 {x+1} 項' if isinstance(x,int) else PART.get(x,str(x)) for x in loc]
        if loc and loc[0]=='summary':names[0]='總結'
        kind=e['type'];longest=limit.get('max_length')
        what=('不是完整的 JSON' if kind=='json_invalid' else f'太長（最多 {longest} 個字）' if kind=='string_too_long' else f'太多（最多 {longest} 項）' if kind=='too_long'
            else '太少' if kind in ('too_short','string_too_short') else '沒有寫' if kind=='missing' else '是多出來的欄位' if kind=='extra_forbidden' else '不符合格式')
        out.append((''.join(names) or '回應')+what)
    return '；'.join(dict.fromkeys(out[:4]))+('⋯' if len(out)>4 else '')


def validate_endpoint(kind,url):
    p=urlparse(url)
    if p.username or p.password or p.query or p.fragment or p.scheme not in ('http','https') or not p.hostname:
        raise ValueError('模型端點必須是沒有帳密、查詢參數與片段的 HTTP(S) URL')
    official={'openai':'api.openai.com','gemini':'generativelanguage.googleapis.com','claude':'api.anthropic.com'}
    extra={x.strip() for x in settings().llm_extra_hosts.split(',') if x.strip()}
    if kind!='ollama' and (p.hostname!=official[kind] and p.hostname not in extra):raise ValueError('自訂模型主機需先設定 LLM_EXTRA_HOSTS')
    if kind!='ollama' and p.scheme!='https':raise ValueError('雲端端點必須使用 HTTPS')
    return url.rstrip('/')


def effective_endpoint(kind,url):
    """Keep deployment-specific Ollama hosts in the untracked environment."""
    override=settings().ollama_base_url.strip() if kind=='ollama' else ''
    return validate_endpoint(kind,override or url)


def build_request(provider,system,user,key='',schema=None):
    base=effective_endpoint(provider.kind,provider.base_url)
    model=provider.model
    if not model:raise ValueError('請先指定模型名稱')
    schema=schema or ResearchOutput.model_json_schema()
    headers={'Content-Type':'application/json'}
    if provider.kind=='ollama':
        thinking=bool(getattr(provider,'thinking',False))
        return base+'/api/chat',headers,{'model':model,'messages':[{'role':'system','content':system},{'role':'user','content':user}],'stream':False,'format':schema,**({'think':thinking} if thinking or 'gemma4' in model.lower() else {}),'options':{'num_predict':provider.max_output_tokens,'num_ctx':getattr(provider,'context_tokens',8192),'temperature':0}}
    if not key:raise ValueError(f'尚未設定 {provider.key_ref}')
    if provider.kind=='openai':
        headers['Authorization']='Bearer '+key
        return base.removesuffix('/v1')+'/v1/responses',headers,{'model':model,'instructions':system,'input':user,'max_output_tokens':provider.max_output_tokens,'store':False,'text':{'format':{'type':'json_schema','name':'research','strict':True,'schema':schema}}}
    if provider.kind=='gemini':
        headers['x-goog-api-key']=key
        return base+'/v1beta/models/'+quote(model,safe='')+':generateContent',headers,{'systemInstruction':{'parts':[{'text':system}]},'contents':[{'role':'user','parts':[{'text':user}]}],'generationConfig':{'maxOutputTokens':provider.max_output_tokens,'responseMimeType':'application/json','responseJsonSchema':schema}}
    if provider.kind=='claude':
        headers.update({'x-api-key':key,'anthropic-version':'2023-06-01'})
        return base.removesuffix('/v1')+'/v1/messages',headers,{'model':model,'system':system+'\nReturn only JSON conforming to this schema: '+json.dumps(schema),'messages':[{'role':'user','content':user}],'max_tokens':provider.max_output_tokens}
    raise ValueError('不支援的模型供應商')


def normalize(kind,data):
    if kind=='ollama':return data.get('message',{}).get('content',''),int(data.get('prompt_eval_count',0)),int(data.get('eval_count',0)),data.get('done_reason')=='length'
    if kind=='openai':
        text=''.join(c.get('text','') for x in data.get('output',[]) if x.get('type')=='message' for c in x.get('content',[]) if c.get('type')=='output_text')
        usage=data.get('usage',{})
        return text,usage.get('input_tokens',0),usage.get('output_tokens',0),data.get('status')=='incomplete'
    if kind=='gemini':
        candidates=data.get('candidates',[])
        c=candidates[0] if candidates else {}
        text=''.join(p.get('text','') for p in c.get('content',{}).get('parts',[]) if not p.get('thought'))
        usage=data.get('usageMetadata',{})
        return text,usage.get('promptTokenCount',0),usage.get('candidatesTokenCount',0)+usage.get('thoughtsTokenCount',0),c.get('finishReason')=='MAX_TOKENS'
    if kind=='claude':
        usage=data.get('usage',{})
        return ''.join(x.get('text','') for x in data.get('content',[]) if x.get('type')=='text'),usage.get('input_tokens',0)+usage.get('cache_creation_input_tokens',0)+usage.get('cache_read_input_tokens',0),usage.get('output_tokens',0),data.get('stop_reason')=='max_tokens'
    raise ValueError('未知的回應格式')


MAX_IMAGES=4
IMAGE_TOKENS=1500   # more than a model takes for one picture


def add_images(provider,body,images):
    """Pictures are private: they stay in the house. Counted by number, not by the length of their base64 text."""
    if provider.kind!='ollama' or not provider.is_free or re.search(r'[:-]cloud$',provider.model.lower()):raise ValueError('照片只能交給地端模型，不會送到雲端')
    if len(images)>MAX_IMAGES:raise ValueError(f'一次最多讀 {MAX_IMAGES} 張照片')
    body['messages'][-1]['images']=[base64.b64encode(x).decode() for x in images];return len(images)*IMAGE_TOKENS


# ---------- evidence under short numbers (evidence.py) ----------

def only_these(schema,ids):
    """The same schema, in which evidence can only be chosen from the numbers that were given."""
    if isinstance(schema,list):return [only_these(x,ids) for x in schema]
    if not isinstance(schema,dict):return schema
    return {k:{**v,'items':{'type':'string','enum':ids}} if k=='evidence_ids' and isinstance(v,dict) and 'items' in v else only_these(v,ids) for k,v in schema.items()}


URL_SPLIT=re.compile(r'(https?://[^\s）)\]】］」』"\'<>]+)')
_OPEN_CLOSE={'(':')','（':'）','[':']','［':'］','【':'】'}
_SEPS=frozenset(',，、;；/和與及')
_COLONS=frozenset(':：=')
_QUOTES=frozenset('"\'')
_HSPACE=frozenset(' \t\u3000')
_ID_PREFIXES=('evidence_ids','evidence_id','evidence','source','ref.','ref','ids','id','證據','依據','來源','參考','見','編號')
_ANY_TOK=frozenset('abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.:-')
_ID_TOK=frozenset('abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-')
_EMPTY_BRACKETS=re.compile(r'\([ \t]?\)|（[ \t]?）|\[[ \t]?\]|［[ \t]?］|【[ \t]?】')
_KEEP_RAW={'evidence_ids','stance','decision','about'}
_BARE_PREV=frozenset(' \t\u3000\r\n。！？!?，、；：,;:')
_BARE_SEP=frozenset(',，、')
_TAIL_PUNCT=frozenset('。！？!?')


def _is_short_id(tok,valid_ids=None):
    if len(tok)<2 or tok[0]!='e' or not (tok[1:].isascii() and tok[1:].isdigit()):return False
    return valid_ids is None or tok in valid_ids


def _is_trunc_id(tok,valid_ids=None):
    if not tok or tok[0]!='e':return False
    if len(tok)>1 and not (tok[1:].isascii() and tok[1:].isdigit()):return False
    return valid_ids is None or any(v.startswith(tok) for v in valid_ids)


def _scan_id_list(s,pos,at_end,close_ch,valid_ids=None,allow_any=False,allow_empty=False):
    n=len(s);j=pos
    while j<n and s[j].isspace():j+=1
    if close_ch:
        if j<n and s[j]==close_ch:return j+1 if allow_empty else -1
        if j==n and at_end and allow_empty:return n
    tok_chars=_ANY_TOK if allow_any else _ID_TOK
    count=0;last_good=-1
    while j<n:
        q=''
        if s[j] in _QUOTES:
            q=s[j];j+=1
            while j<n and s[j].isspace():j+=1
        t0=j
        while j<n and s[j] in tok_chars:j+=1
        tok=s[t0:j]
        if not tok:
            if j==n and at_end and (count>0 or allow_empty):return n
            return last_good if (not close_ch and count>0) else -1
        if q and j<n and s[j]==q:j+=1
        if allow_any or _is_short_id(tok,valid_ids):ok=True
        elif at_end and count>0 and (close_ch is not None or count>0) and _is_trunc_id(tok,valid_ids):
            k=j
            while k<n and (s[k].isspace() or s[k] in _QUOTES or s[k] in _SEPS):k+=1
            ok=k==n
        else:ok=False
        if not ok:return last_good if (not close_ch and count>0) else -1
        count+=1
        if not close_ch:last_good=j
        s0=j
        if close_ch:
            while j<n and s[j].isspace():j+=1
        else:
            while j<n and s[j] in _HSPACE:j+=1
        had_space=j>s0
        if j==n:return n if at_end else (last_good if not close_ch else -1)
        if close_ch and s[j]==close_ch:return j+1
        if s[j] in _SEPS:
            j+=1
            while j<n and s[j].isspace():j+=1
            if close_ch and j<n and s[j]==close_ch:return j+1
            if j==n and at_end:return n
            continue
        if close_ch and allow_any and had_space and (s[j] in tok_chars or s[j] in _QUOTES):continue
        return last_good if not close_ch else -1
    return n if (at_end and (count>0 or allow_empty)) else (last_good if not close_ch else -1)


def _parse_evid(s,i,at_end):
    n=len(s)
    if i>0 and (s[i-1].isalnum() or s[i-1] in '/._-'):return -1
    low=s[i:i+12].lower()
    if low.startswith('evidence_ids'):k_end,full=i+12,True
    elif low.startswith('evidence_id'):k_end,full=i+11,True
    elif low.startswith('evidence_i'):k_end,full=i+10,False
    elif low.startswith('evidence_'):k_end,full=i+9,False
    else:return -1
    if k_end<n and (s[k_end].isalnum() or s[k_end]=='_'):return -1
    if k_end<n and s[k_end] in _QUOTES:k_end+=1
    j=k_end
    while j<n and s[j].isspace():j+=1
    if j==n:return n if at_end else -1
    if not full or s[j] not in _COLONS:return -1
    colon_end=j+1;j=colon_end
    while j<n and s[j].isspace():j+=1
    if j==n:return n if at_end else colon_end
    if s[j] in _OPEN_CLOSE:
        end=_scan_id_list(s,j+1,at_end,_OPEN_CLOSE[s[j]],valid_ids=None,allow_any=True,allow_empty=True)
        return end if end!=-1 else colon_end
    end=_scan_id_list(s,j,at_end,None,valid_ids=None,allow_any=False,allow_empty=False)
    if end!=-1:return end
    if s[j] in _QUOTES and at_end:
        k=j+1
        while k<n and (s[k] in _ANY_TOK or s[k] in _QUOTES or s[k] in _SEPS or s[k].isspace()):k+=1
        if k==n:return n
    return colon_end


def _parse_bracket(s,i,at_end,valid_ids):
    n=len(s);close_ch=_OPEN_CLOSE[s[i]];j=i+1
    while j<n and s[j].isspace():j+=1
    if j>=n:return -1
    # 1. Wrapped `evidence_ids` inside brackets, e.g. （evidence_ids: [e1, e2]） or （evidence_ids: [e2,
    k=j+(1 if s[j] in _QUOTES else 0)
    if k+9<=n and s[k] in 'eE' and s[k:k+9].lower()=='evidence_':
        end=_parse_evid(s,k,at_end)
        if end!=-1:
            while end<n and s[end].isspace():end+=1
            if end<n and s[end]==close_ch:return end+1
            if end==n and at_end:return n
    # 2. Optional label prefix + lowercase short IDs, e.g. [e2], （e1、e2）, ［e1］, 【證據：e1】
    low=s[j:j+14].lower()
    for p in _ID_PREFIXES:
        if low.startswith(p):
            p_end=j+len(p)
            if p.isascii() and p_end<n and (s[p_end].isalnum() or s[p_end]=='_'):continue
            m=p_end
            while m<n and s[m].isspace():m+=1
            if m<n and s[m] in _COLONS:
                m+=1
                while m<n and s[m].isspace():m+=1
            j=m;break
    return _scan_id_list(s,j,at_end,close_ch,valid_ids=valid_ids,allow_any=False,allow_empty=False)


def _strip_segment(s,at_end,valid_ids):
    n=len(s);out=[];i=0;last=0;changed=False
    while i<n:
        ch=s[i];end=-1;quoted_key=False
        if ch in _OPEN_CLOSE:
            end=_parse_bracket(s,i,at_end,valid_ids)
        elif ch in 'eE' and i+9<=n and s[i:i+9].lower()=='evidence_':
            end=_parse_evid(s,i,at_end)
            quoted_key=end!=-1 and i>0 and s[i-1] in _QUOTES
        if end!=-1:
            changed=True
            if i>last:out.append(s[last:i])
            if quoted_key and out:
                # Trim opening quote around "evidence_ids" and JSON separator `", ` right before it (O(1) tail trim).
                t=out[-1]
                if t and t[-1] in _QUOTES:
                    t=t[:-1].rstrip(' \t\u3000')
                    if t and t[-1]==',':
                        t2=t[:-1].rstrip(' \t\u3000')
                        if t2 and t2[-1] in _QUOTES:t=t2[:-1]
                if t:out[-1]=t
                else:out.pop()
            # Drop horizontal whitespace immediately before the removed marker (preserving a space if followed by word).
            if out:
                t=out[-1].rstrip(' \t\u3000')
                if not t:out.pop()
                else:out[-1]=t
            i=end;last=end
        else:
            i+=1
    if not changed:return s,False
    if last<n:out.append(s[last:])
    seg=''.join(out)
    seg=re.sub(r'[ \t]{2,}',' ',seg)
    seg=_EMPTY_BRACKETS.sub('',seg)
    seg=re.sub(r'[ \t]{2,}',' ',seg)
    seg=re.sub(r'[ \t]([，。、；：！？）】］」』.,;!?])',r'\1',seg)
    seg=re.sub(r'([（【［「『])[ \t]',r'\1',seg)
    seg=re.sub(r'([，。、；：！？])\1+',r'\1',seg)
    seg=re.sub(r'([,;.!?])\1+',r'\1',seg)
    seg=re.sub(r'[，、；：,;:]([。！？.!?])',r'\1',seg)
    return seg,True


def _strip_trailing_bare_ids(s,valid_ids):
    """Strip a trailing sequence of unbracketed lowercase `e\\d+` IDs (all in `valid_ids`) in one O(n) backward scan."""
    if not valid_ids or not s:return s,False
    j=len(s)
    while j>0 and s[j-1] in _HSPACE:j-=1
    tail_punct=''
    if j>0 and s[j-1] in _TAIL_PUNCT:
        tail_punct=s[j-1];j-=1
        while j>0 and s[j-1] in _HSPACE:j-=1
    count=0;cut=j
    while j>0:
        d_end=j
        while j>0 and s[j-1].isascii() and s[j-1].isdigit():j-=1
        if j==d_end or j==0 or s[j-1]!='e':break
        j-=1
        if j>0 and s[j-1] not in _BARE_PREV:break
        if s[j:d_end] not in valid_ids:return s,False
        count+=1;cut=j
        sep=j
        while sep>0 and s[sep-1] in _HSPACE:sep-=1
        if sep>0 and s[sep-1] in _BARE_SEP:
            sep-=1
            while sep>0 and s[sep-1] in _HSPACE:sep-=1
            if sep>0 and s[sep-1].isascii() and s[sep-1].isdigit():
                j=sep;continue
            cut=sep;break
        if sep<j:
            if sep>0 and s[sep-1].isascii() and s[sep-1].isdigit():
                j=sep;continue
            cut=sep;break
        break
    if count==0:return s,False
    head=s[:cut].rstrip(' \t\u3000')
    if tail_punct:
        if head and head[-1] in _TAIL_PUNCT:return head,True
        if head and head[-1] in '，、；：,;:':head=head[:-1]
        return head+tail_punct,True
    return head,True


def strip_markers(text,valid_ids=None):
    """Remove leaked internal `evidence_ids` markers and bracketed lowercase short evidence IDs in O(n) time."""
    if not isinstance(text,str) or not text:return text
    parts=URL_SPLIT.split(text);changed=False
    for i in range(0,len(parts),2):
        seg,hit=_strip_segment(parts[i],i==len(parts)-1,valid_ids)
        if hit:parts[i]=seg;changed=True
    if valid_ids and parts[-1]:
        seg,hit=_strip_trailing_bare_ids(parts[-1],valid_ids)
        if hit:parts[-1]=seg;changed=True
    if not changed:return text
    out=''.join(parts).strip(' \t\r\n\u3000,，、;；:：-—')
    return out if re.search(r'[\w\u4e00-\u9fff]',out) else ''


def _clean_output(value,path=(),emptied=None,changed=None,valid_ids=None):
    """Strip internal evidence markers from all text fields of parsed model JSON before validation."""
    if emptied is None:emptied=[]
    if changed is None:changed=[False]
    if isinstance(value,str):
        cleaned=strip_markers(value,valid_ids=valid_ids)
        if cleaned!=value:changed[0]=True
        if value.strip() and not cleaned:emptied.append(path)
        return cleaned
    if isinstance(value,list):return [_clean_output(x,(*path,i),emptied,changed,valid_ids) for i,x in enumerate(value)]
    if isinstance(value,dict):return {k:(v if k in _KEEP_RAW else _clean_output(v,(*path,k),emptied,changed,valid_ids)) for k,v in value.items()}
    return value


def _remap_ids(value,real):
    if isinstance(value,list):return [_remap_ids(x,real) for x in value]
    if isinstance(value,dict):return {k:[real.get(i,i) for i in v] if k=='evidence_ids' else _remap_ids(v,real) for k,v in value.items()}
    return value


def renamed(value,real):
    """An answer with the real numbers of its evidence, and without the short ones in the middle of a sentence."""
    if isinstance(value,str):return strip_markers(value)
    if isinstance(value,list):return [renamed(x,real) for x in value]
    if isinstance(value,dict):return {k:[real.get(i,i) for i in v] if k=='evidence_ids' else renamed(v,real) for k,v in value.items()}
    return value


def reserve(provider,agent_id,input_bound,prompt=None,trial=False,again=False):
    with transaction() as db:
        budget=db.scalar(select(Budget).where(Budget.id=='global').with_for_update())
        today=now().astimezone(ZoneInfo('Asia/Taipei')).date()
        day_start=datetime.combine(today,datetime.min.time(),tzinfo=ZoneInfo('Asia/Taipei'))
        month_start=day_start.replace(day=1)
        # Charge against a conservative rolling 24-hour call window, including failures.
        def calls(*which):return db.scalar(select(func.count()).select_from(Usage).where(*which,Usage.created_at>=now()-timedelta(days=1)))
        agent=db.get(Agent,agent_id)
        config=agent.config if agent else {}
        # Trials of a prompt have a limit of their own and never use up a call of the real work.
        if trial and calls(quota.TRIAL)>=TRIAL_CALLS:raise ValueError(f'24 小時內最多試跑 {TRIAL_CALLS} 次模型呼叫，請晚點再試')
        if not trial and calls(Usage.provider_id==provider.id,quota.REAL)>=provider.daily_calls:raise ValueError('已達模型呼叫配額')
        if not trial and calls(Usage.agent_id==agent_id,quota.REAL)>=int(config.get('max_calls',4)):raise ValueError('已達此 Agent 的 24 小時呼叫配額')
        projected=(Decimal(input_bound)*provider.input_price+Decimal(provider.max_output_tokens)*provider.output_price)/1_000_000
        if provider.is_free:projected=Decimal(0)
        else:
            if not llm_flags(db)['allow_paid_llm']:raise ValueError('付費 LLM 呼叫尚未開啟')
            if provider.input_price<=0 or provider.output_price<=0:raise ValueError('付費模型必須設定完整價格表')
            agent_limit=Decimal(str(config.get('daily_budget',0)))
            agent_spent=db.scalar(select(func.coalesce(func.sum(func.coalesce(Usage.actual_cost,Usage.reserved_cost)),0)).where(Usage.agent_id==agent_id,Usage.created_at>=day_start))
            if agent_limit<=0 or agent_spent+projected>agent_limit:raise ValueError('此 Agent 的每日預算不足')
            for start,limit in [(day_start,budget.daily_limit),(month_start,budget.monthly_limit)]:
                spent=db.scalar(select(func.coalesce(func.sum(func.coalesce(Usage.actual_cost,Usage.reserved_cost)),0)).where(Usage.created_at>=start))
                if limit<=0 or spent+projected>limit:raise ValueError('LLM 預算不足，使用規則報告')
        user_id=quota.acting_user()
        if not trial:quota.check_call(db,user_id,agent_id,projected)
        usage=Usage(provider_id=provider.id,agent_id=agent_id,user_id=user_id,model=provider.model,reserved_cost=projected,detail={'input_price':str(provider.input_price),'output_price':str(provider.output_price),'is_free':provider.is_free,**({'prompt':prompt} if prompt else {}),**({'trial':True} if trial else {}),**({'again':True} if again else {})})
        db.add(usage)
        db.flush()
        return usage.id


def in_pieces(http,url,headers,body,wait,stop):
    """The same answer, piece by piece, so that it can be given up halfway: the model at home then stops writing as well."""
    end=time.monotonic()+wait;whole={};message={'content':'','thinking':''}
    with http.stream('POST',url,headers=headers,json={**body,'stream':True},timeout=wait,follow_redirects=False) as r:
        if r.is_error:return r
        for line in r.iter_lines():
            if stop():raise Stopped()
            if time.monotonic()>end:raise httpx.ReadTimeout('')
            if not line.strip():continue
            part=json.loads(line);said=part.pop('message',{});whole|=part
            for k in message:message[k]+=said.get(k) or ''
    return httpx.Response(200,json={**whole,'message':message})


def analyze(agent_id,evidence,http=None,provider_id=None,local_only=False,output_model=ResearchOutput,system_prompt=None,images=(),room=0,trace=None,think=None,tokens=0,seconds=None,again=False,stop=None,read=None,retry_note='',allow_trim=False):
    """`system_prompt`: from modules/prompts, which also says which version it is. `room`: tokens an answer of this kind may
    need, whatever the limit of the provider; only for a free model at home. `trace`: a dict that makes this a trial of a
    prompt. It is filled with what happened, the limits of the real work do not count, and the role may be switched off.

    For a step of a flow: `think`: whether the model may think first, whatever its own setting. `tokens`: as much as thinking and
    answer may take together on a model at home that has no smaller limit; without it a model can think until nothing fits
    any more. `seconds`: how long there is. `again`: this is the second try. In `evidence`, `upstream` are the results of
    earlier steps, and the first `keep` items are what those rest on. `stop`: asked now and then during a trial; the answer
    is given up when it says yes. `read`: a dict that is told how much of the evidence was given, and what had to stay out."""
    trial=trace is not None
    if trial and not local_only:raise ValueError('試跑只用家裡的免費模型')
    with transaction() as db:
        if not llm_flags(db)['enabled'] and not local_only:raise ValueError('全域 LLM 開關已關閉，沒有呼叫模型')
        agent=db.get(Agent,agent_id)
        if not trial and (not agent or not agent.enabled or not agent.llm_enabled or not (provider_id or agent.provider_id)):raise ValueError('此 Agent 尚未綁定並啟用模型')
        provider=db.get(Provider,provider_id or (agent.provider_id if agent else None) or '')
        if not provider or not provider.enabled:raise ValueError('模型供應商尚未啟用')
        if local_only and (provider.kind!='ollama' or not provider.is_free):raise ValueError('此排程只允許本機 Ollama 免費模型，不會改呼叫雲端')
        db.expunge(provider)
    if local_only and 0<provider.max_output_tokens<room:provider.max_output_tokens=room
    if tokens and provider.kind=='ollama' and provider.max_output_tokens<tokens:provider.max_output_tokens=tokens
    if think is not None:provider.thinking=think
    wait=provider.timeout_seconds if seconds is None else min(provider.timeout_seconds,seconds)
    cites=hasattr(output_model,'quoted')
    prompt_ref=getattr(system_prompt,'ref',None)
    system=system_prompt or compose(BY_ID['report'])
    if retry_note:system=str(system)+'\n\n'+retry_note
    key=api_key(provider.key_ref)
    packed=packed_up(evidence);real={};schema=output_model.model_json_schema()
    while True:
        given,real=numbered(packed) if cites else (told(packed),{})
        user=json.dumps(given,ensure_ascii=False,default=str)
        url,headers,body=build_request(provider,system,user,key,schema=only_these(schema,list(real)) if cites and real and provider.kind=='ollama' else schema)
        # Include the schema and request envelope in the conservative byte bound.
        bound=len(json.dumps(body,ensure_ascii=False).encode())
        if bound<=provider.max_input_tokens:break
        if not less(packed,evidence.get('keep',0)):raise ValueError('輸入額度不足以容納結構化回應契約，請增加上限')
    if images:bound+=add_images(provider,body,images)
    left_out=dict(packed.get('left_out',{}))
    if read is not None:read.update(given=len(packed['items']),left_out=left_out,shortened=packed.get('short',0))
    if trial:trace.update(omitted=packed['omitted_items'],left_out=left_out,given=len(packed['items']),model=provider.model,shortened=packed.get('short',0))
    usage_id=reserve(provider,agent_id,bound,prompt_ref,trial,again)
    stage='request';reason='';truncated=False;error_message=''
    started=time.monotonic();text='';why='';claims=[];offending=[]
    try:
        if http is None:
            with client() as transport:r=in_pieces(transport,url,headers,body,wait,stop) if stop and provider.kind=='ollama' else transport.post(url,headers=headers,json=body,timeout=wait,follow_redirects=False)
        else:r=http.post(url,headers=headers,json=body,timeout=wait)
        if r.is_error:
            stage='http_error';error_message=f'模型回應 HTTP {r.status_code}'
            raise ValueError(error_message)
        stage='response_json';data=r.json()
        text,inp,out,truncated=normalize(provider.kind,data)
        reason=data.get('done_reason') or data.get('stop_reason') or data.get('status') or (data.get('candidates') or [{}])[0].get('finishReason','')
        actual=Decimal(0) if provider.is_free else (Decimal(inp)*provider.input_price+Decimal(out)*provider.output_price)/1_000_000
        with transaction() as db:
            usage=db.get(Usage,usage_id)
            usage.status='received'
            usage.input_tokens=inp
            usage.output_tokens=out
            usage.actual_cost=actual if inp or out or provider.is_free else None
            usage.duration_ms=int((time.monotonic()-started)*1000)
            vendor=data.get('usage',data.get('usageMetadata',{})) if provider.kind!='ollama' else {k:data[k] for k in ('prompt_eval_count','eval_count','done_reason','total_duration','load_duration') if k in data}
            record_llm(agent_id,provider.model,'received',time.monotonic()-started,inp,out,actual)
            usage.detail={**usage.detail,'cost_method':'standard-rate estimate; reconcile provider billing','omitted_evidence_items':packed['omitted_items'],'omitted_evidence':left_out,'vendor_usage':vendor,'finish_reason':reason,'truncated':truncated,'output_limit':provider.max_output_tokens,'thinking_enabled':bool(getattr(provider,'thinking',False)),'thinking_characters':len(data.get('message',{}).get('thinking',''))}
        if truncated:
            stage='truncated';error_message='達到輸出上限，JSON 未完整完成；已保留規則摘要'
            raise ValueError(error_message)
        stage='schema'
        text=text.strip()
        if text.startswith('```'):text=text.split('\n',1)[1].rsplit('```',1)[0]
        cleaned_markers=False
        if cites:
            try:parsed=json.loads(text)
            except ValueError:output_model.model_validate_json(text)   # raises ValidationError('json_invalid') for format_problems
            emptied=[];changed=[False];parsed=_clean_output(parsed,emptied=emptied,changed=changed,valid_ids=set(real));cleaned_markers=changed[0]
            result=output_model.model_validate(parsed)
            if emptied:
                loc=emptied[0];names=[f'第 {x+1} 項' if isinstance(x,int) else PART.get(x,str(x)) for x in loc]
                if loc and loc[0]=='summary':names[0]='總結'
                why=''.join(names)+'清理內部標記後為空'
                raise ValueError(why)
        else:
            result=output_model.model_validate_json(text)
            with transaction() as db:db.get(Usage,usage_id).status='ok'
            if trial:trace.update(status='ok',text=text,seconds=round(time.monotonic()-started,1))
            return result.model_dump(mode='json')
        stage='evidence';wrong=next((i for i,ids in enumerate(result.quoted(),1) if not ids or not set(ids)<=set(real)),0)
        if wrong:
            why=f'第 {wrong} 個重點引用了不存在或空白的證據'
            raise ValueError(why)
        stage='claims';claims=find_claims(' '.join(result.words()));trimmed=[]
        if claims:
            if allow_trim:
                saved=trim_claims(result,output_model)
                if saved:result,trimmed=saved
            if not trimmed:
                offending=[w[:120] for w in result.words() if find_claims(w)][:4]
                why='自己寫了數字或排名：'+'、'.join('「'+x+'」' for x in claims[:6])
                raise ValueError('數字與排名需使用程式表格，不採用模型重述')
        with transaction() as db:
            usage=db.get(Usage,usage_id);usage.status='ok'
            if trimmed:usage.detail={**usage.detail,'trimmed':trimmed,'removed_words':claims[:6]}
        took=round(time.monotonic()-started,1)
        if read is not None:
            read['seconds']=took
            if trimmed:read['trimmed']=trimmed;read['removed_words']=claims[:6]
        if trial:trace.update(status='ok',text=json.dumps(result.model_dump(by_alias=True),ensure_ascii=False) if (trimmed or cleaned_markers) else text,seconds=took,**({'trimmed':trimmed} if trimmed else {}))
        return _remap_ids(result.model_dump(by_alias=True),real)
    except Exception as exc:
        if isinstance(exc,Stopped):status,message='cancelled',exc.why
        elif isinstance(exc,httpx.TimeoutException):status,message='timeout','模型請求逾時，已使用規則摘要'
        elif isinstance(exc,httpx.RequestError):status,message='connection_error','模型服務連線未確認'
        elif stage=='truncated':status,message='truncated',error_message
        elif stage=='http_error':status,message='http_error',error_message
        elif stage in ('schema','response_json'):status,message='invalid_output','模型回應未通過 JSON／長度格式驗證'
        elif stage=='evidence':status,message='invalid_evidence','模型引用未提供的證據，已拒絕使用'
        elif stage=='claims':status,message='invalid_claims','模型重述數字或排名，已拒絕；數值以程式表格為準'
        else:status,message='failed_or_unknown','模型處理未完成，請檢查服務與輸出設定'
        why=why or (format_problems(exc) if isinstance(exc,ValidationError) else message)
        if stage in ('request','http_error','response_json'):record_llm(agent_id,provider.model,status,time.monotonic()-started)
        with transaction() as db:
            usage=db.get(Usage,usage_id)
            usage.status=status
            usage.duration_ms=int((time.monotonic()-started)*1000)
            usage.detail={**usage.detail,'error_type':type(exc).__name__,'error_stage':stage,'message':message,'why':why,'output_limit':provider.max_output_tokens}
            if isinstance(exc,ValidationError):usage.detail={**usage.detail,'validation_fields':[{'field':'.'.join(str(x) for x in e['loc']),'type':e['type']} for e in exc.errors(include_url=False,include_context=False,include_input=False)[:8]]}
        took=round(time.monotonic()-started,1)
        if trial:trace.update(status=status,text=text,seconds=took,words=claims[:20])
        raise ModelFailed(why,status,took,text if status in RULES else '',claims,offending) from None
