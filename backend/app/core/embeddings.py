"""Client for the remote bge-m3 server through the OpenAI-compatible /v1/embeddings API.

Ollama, Hugging Face TEI and vLLM all serve this route, so the server software can be
swapped without touching the backend. Vectors are fixed at VECTOR_DIM because the
pgvector columns are declared with that size.
"""
import time
from urllib.parse import urlparse
import httpx
from ..config import settings
from . import metrics

VECTOR_DIM=1024
MAX_BATCH=32


class EmbeddingUnavailable(RuntimeError):
    """Raised for every failure so callers can degrade without leaking details."""


def endpoint():
    s=settings()
    base=(s.embedding_base_url or s.ollama_base_url or '').strip().rstrip('/')
    if not base:return ''
    p=urlparse(base)
    if p.scheme not in ('http','https') or not p.hostname or p.username or p.password or p.query or p.fragment:
        raise EmbeddingUnavailable('EMBEDDING_BASE_URL 必須是沒有帳密與查詢參數的 HTTP(S) URL')
    return base.removesuffix('/v1')+'/v1/embeddings'


def configured():
    try:return bool(endpoint()) and bool(settings().embedding_model.strip())
    except EmbeddingUnavailable:return False


def model_name():return settings().embedding_model.strip()


def embed(texts,purpose='generic',http=None):
    """Return one VECTOR_DIM list per input text, in order."""
    texts=[str(x or '').strip()[:4000] for x in texts]
    if not texts:return []
    if any(not x for x in texts):raise EmbeddingUnavailable('不可嵌入空白文字')
    if settings().embedding_dim!=VECTOR_DIM:
        metrics.EMBED_ERRORS.labels('config').inc()
        raise EmbeddingUnavailable(f'EMBEDDING_DIM 必須是 {VECTOR_DIM}，與資料庫向量欄位一致')
    url=endpoint();model=model_name()
    if not url or not model:
        metrics.EMBED_ERRORS.labels('not_configured').inc()
        raise EmbeddingUnavailable('尚未設定 embedding server')
    headers={'Content-Type':'application/json'}
    if settings().embedding_api_key:headers['Authorization']='Bearer '+settings().embedding_api_key
    vectors=[]
    for start in range(0,len(texts),MAX_BATCH):
        batch=texts[start:start+MAX_BATCH]
        started=time.perf_counter()
        try:
            if http is None:
                with httpx.Client(timeout=settings().embedding_timeout_seconds,follow_redirects=False) as client:r=client.post(url,headers=headers,json={'model':model,'input':batch})
            else:r=http.post(url,headers=headers,json={'model':model,'input':batch})
        except httpx.TimeoutException:
            metrics.EMBED_ERRORS.labels('timeout').inc();raise EmbeddingUnavailable('embedding server 逾時') from None
        except httpx.RequestError:
            metrics.EMBED_ERRORS.labels('connection').inc();raise EmbeddingUnavailable('無法連線 embedding server') from None
        metrics.EMBED_LATENCY.labels(model).observe(time.perf_counter()-started)
        if r.is_error:
            metrics.EMBED_ERRORS.labels('http_'+str(r.status_code)).inc()
            raise EmbeddingUnavailable(f'embedding server 回應 HTTP {r.status_code}')
        try:
            data=sorted(r.json()['data'],key=lambda x:x.get('index',0))
            batch_vectors=[[float(v) for v in item['embedding']] for item in data]
        except (ValueError,KeyError,TypeError):
            metrics.EMBED_ERRORS.labels('invalid_response').inc();raise EmbeddingUnavailable('embedding 回應格式無法解析') from None
        if len(batch_vectors)!=len(batch) or any(len(v)!=VECTOR_DIM for v in batch_vectors):
            metrics.EMBED_ERRORS.labels('dimension').inc()
            raise EmbeddingUnavailable(f'embedding 維度不是 {VECTOR_DIM}；請確認 server 上的模型是 {model}')
        vectors.extend(batch_vectors)
    metrics.EMBED_TEXTS.labels(purpose).inc(len(texts))
    return vectors


def embed_one(text,purpose='generic',http=None):return embed([text],purpose,http)[0]


def probe(http=None):
    """Startup / settings-page check: confirms reachability and dimensions."""
    if not configured():return {'configured':False,'ok':False,'model':model_name(),'message':'尚未設定 EMBEDDING_BASE_URL 或 OLLAMA_BASE_URL'}
    started=time.perf_counter()
    try:
        vector=embed_one('連線測試',purpose='probe',http=http)
        return {'configured':True,'ok':True,'model':model_name(),'dimensions':len(vector),'latency_ms':round((time.perf_counter()-started)*1000),'host':urlparse(endpoint()).hostname}
    except EmbeddingUnavailable as exc:
        return {'configured':True,'ok':False,'model':model_name(),'message':str(exc),'host':urlparse(endpoint()).hostname}
