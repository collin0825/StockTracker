"""Prometheus metrics shared by the API, workers and scheduler.

Counters live in the process that does the work (API for webhooks, workers for jobs
and model calls). Database-derived gauges are produced by `DatabaseCollector`, which
only the API registers, so queue depth and source health are reported exactly once.
"""
import logging
import time
from prometheus_client import Counter,Histogram,REGISTRY,CONTENT_TYPE_LATEST,generate_latest,start_http_server
from prometheus_client.core import GaugeMetricFamily

log=logging.getLogger(__name__)

HTTP_REQUESTS=Counter('http_requests_total','HTTP requests',['method','route','status'])
HTTP_LATENCY=Histogram('http_request_duration_seconds','HTTP request latency',['method','route'],buckets=(.005,.01,.025,.05,.1,.15,.25,.5,1,2.5,5,10))
JOBS=Counter('worker_jobs_total','Background jobs finished',['queue','kind','status'])
JOB_DURATION=Histogram('worker_job_duration_seconds','Background job duration',['queue','kind'],buckets=(.05,.1,.25,.5,1,2.5,5,10,30,60,120,300,600))
LLM_TOKENS=Counter('llm_tokens_total','LLM tokens',['module','model','type'])
LLM_LATENCY=Histogram('llm_request_duration_seconds','LLM request duration',['module','model','status'],buckets=(.5,1,2.5,5,10,20,30,60,120,300))
LLM_COST=Counter('llm_cost_usd_total','Estimated LLM cost (USD, standard rates)',['module','model'])
LLM_FALLBACK=Counter('llm_fallback_total','Route fell through to the next model',['module','from_location'])
EMBED_LATENCY=Histogram('embedding_request_duration_seconds','Embedding request duration',['model'],buckets=(.01,.025,.05,.1,.25,.5,1,2.5,5,10))
EMBED_ERRORS=Counter('embedding_errors_total','Embedding failures',['reason'])
EMBED_TEXTS=Counter('embedding_texts_total','Texts embedded',['purpose'])
WEBHOOK=Counter('ledger_webhook_total','Apple Pay webhook results',['status'])
LOGIN=Counter('auth_login_total','Login attempts by result and way of signing in',['result','method'])
SYSTEM_ALERTS=Counter('system_alert_messages_total','System alert messages to Telegram',['result'])
MCP_CALLS=Counter('external_mcp_calls_total','Calls to external MCP servers',['server','status'])
CLASSIFY=Counter('ledger_classification_source_total','How each transaction was classified',['source'])
OVERRIDE=Counter('ledger_classification_override_total','User changed an automatic category',['previous_source'])
RECONCILE=Counter('ledger_reconcile_lines_total','Statement lines by outcome',['status'])

AGENT_MODULE={'A9':'ledger','A10':'wealth','A11':'ledger'}


def module_for(agent_id):return AGENT_MODULE.get(agent_id,'market')


def record_llm(agent_id,model,status,seconds,input_tokens=0,output_tokens=0,cost=0):
    module=module_for(agent_id);model=model or 'unknown'
    LLM_LATENCY.labels(module,model,status).observe(seconds)
    if input_tokens:LLM_TOKENS.labels(module,model,'input').inc(input_tokens)
    if output_tokens:LLM_TOKENS.labels(module,model,'output').inc(output_tokens)
    if cost:LLM_COST.labels(module,model).inc(float(cost))


class DatabaseCollector:
    """Gauges read from PostgreSQL on scrape; failures never break /metrics."""
    def collect(self):
        from sqlalchemy import text
        from ..db import Session
        from . import backup
        from ..config import settings
        from .rls import everything,unprotected
        depth=GaugeMetricFamily('jobs_queue_depth','Jobs waiting or running',labels=['queue','status'])
        oldest=GaugeMetricFamily('jobs_oldest_pending_seconds','Age of the oldest runnable pending job',labels=['queue'])
        failed=GaugeMetricFamily('jobs_failed_24h','Jobs failed in the last 24 hours',labels=['queue'])
        recent=GaugeMetricFamily('jobs_failed_recent','Jobs failed in the last 30 minutes; scheduled: part of a flow that started by itself',labels=['kind','scheduled'])
        source=GaugeMetricFamily('market_source_sync_status','1 ok, 0 error, -1 never/changed',labels=['source_id','group'])
        success=GaugeMetricFamily('market_source_last_success_timestamp_seconds','Last successful sync',labels=['source_id'])
        review=GaugeMetricFamily('ledger_transactions','Ledger transactions by status',labels=['status'])
        memory=GaugeMetricFamily('ledger_merchant_memory','Merchant memory rows',labels=['embedded'])
        chunks=GaugeMetricFamily('market_document_chunks','RAG chunks',labels=['embedded'])
        usage=GaugeMetricFamily('llm_usage_cost_usd_today','LLM spend today (Asia/Taipei) from llm_usage',labels=['model'])
        backup_age=GaugeMetricFamily('database_backup_age_seconds','Time since the last good backup (before the first one: since backups are expected)')
        backup_limit=GaugeMetricFamily('database_backup_overdue_after_seconds','Age from which the last backup is too old; missing while automatic backups are off')
        backup_size=GaugeMetricFamily('database_backup_size_bytes','Size of the last good backup')
        open_=GaugeMetricFamily('database_tables_without_row_rules','Ledger tables that lack their row level security; missing while DB_RLS is off')
        up=GaugeMetricFamily('wealth_os_database_up','Database reachable from the API')
        try:
            with Session() as db,everything(db):   # counts only
                if settings().db_rls:open_.add_metric([],len(unprotected(db)))
                for q,s,n in db.execute(text("select queue,status,count(*) from jobs where status in ('pending','running') group by 1,2")):depth.add_metric([q,s],n)
                for q,age in db.execute(text("select queue,extract(epoch from now()-min(scheduled_at)) from jobs where status='pending' and scheduled_at<=now() group by 1")):oldest.add_metric([q],float(age or 0))
                for q,n in db.execute(text("select queue,count(*) from jobs where status='failed' and updated_at>now()-interval '24 hours' group by 1")):failed.add_metric([q],n)
                for kind,own,n in db.execute(text("select kind,coalesce(payload->'run'->>'trigger' in ('schedule','caught_up'),false),count(*) from jobs where status='failed' and updated_at>now()-interval '30 minutes' group by 1,2")):recent.add_metric([kind,'true' if own else ''],n)
                for sid,group,status,last,enabled in db.execute(text('select id,"group",status,last_success_at,enabled from data_sources')):
                    if not enabled:continue
                    source.add_metric([sid,group],1 if status=='ok' else 0 if status=='error' else -1)
                    if last:success.add_metric([sid],last.timestamp())
                for status,n in db.execute(text('select status,count(*) from ledger.transactions group by 1')):review.add_metric([status],n)
                for embedded,n in db.execute(text('select embedding is not null,count(*) from ledger.merchant_memory group by 1')):memory.add_metric([str(bool(embedded)).lower()],n)
                for embedded,n in db.execute(text('select embedding is not null,count(*) from document_chunks group by 1')):chunks.add_metric([str(bool(embedded)).lower()],n)
                for model,cost in db.execute(text("select model,coalesce(sum(coalesce(actual_cost,reserved_cost)),0) from llm_usage where created_at>=date_trunc('day',now() at time zone 'Asia/Taipei') at time zone 'Asia/Taipei' group by 1")):usage.add_metric([model or 'unknown'],float(cost))
                known=backup.load(db);limit=backup.overdue_after(backup.policy(db),known);old=backup.age(known)
                if old:backup_age.add_metric([],old)
                if limit:backup_limit.add_metric([],limit)
                if known.get('last'):backup_size.add_metric([],known['last']['bytes'])
            up.add_metric([],1)
        except Exception as exc:
            log.warning('metrics collector: %s',type(exc).__name__)
            up.add_metric([],0)
        yield from (depth,oldest,failed,recent,source,success,review,memory,chunks,usage,backup_age,backup_limit,backup_size,open_,up)


_collector_registered=False


def register_database_collector():
    global _collector_registered
    if not _collector_registered:
        REGISTRY.register(DatabaseCollector());_collector_registered=True


def metrics_response():
    from fastapi.responses import Response
    return Response(generate_latest(REGISTRY),media_type=CONTENT_TYPE_LATEST)


def start_metrics_server(port):
    """Worker/scheduler side: expose this process's counters on the compose network."""
    if not port:return False
    try:
        start_http_server(int(port));return True
    except OSError as exc:
        log.warning('metrics server not started: %s',exc);return False


class MetricsMiddleware:
    """Pure ASGI middleware; labels by route template to keep cardinality bounded."""
    def __init__(self,app):self.app=app

    async def __call__(self,scope,receive,send):
        if scope['type']!='http':return await self.app(scope,receive,send)
        started=time.perf_counter();status={'code':500}
        async def wrapped(message):
            if message['type']=='http.response.start':status['code']=message['status']
            await send(message)
        try:await self.app(scope,receive,wrapped)
        finally:
            route=scope.get('route')
            template=getattr(route,'path',None) or ('/metrics' if scope.get('path')=='/metrics' else 'unmatched')
            method=scope.get('method','GET')
            HTTP_LATENCY.labels(method,template).observe(time.perf_counter()-started)
            HTTP_REQUESTS.labels(method,template,str(status['code'])).inc()
