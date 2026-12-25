"""Generate the provisioned Grafana dashboards. Runs while the image is built (monitoring/grafana/Dockerfile):
after editing, `podman compose up -d --build grafana`."""
import json
from pathlib import Path

OUT=Path(__file__).resolve().parent/'dashboards';OUT.mkdir(exist_ok=True)
DS={'type':'prometheus','uid':'prometheus'}


def panel(title,exprs,x,y,w=12,h=8,kind='timeseries',unit='short',legend=None,thresholds=None,decimals=None,description=''):
    targets=[{'refId':chr(65+i),'expr':e,'legendFormat':(legend[i] if legend else ''),'datasource':DS} for i,e in enumerate(exprs)]
    defaults={'unit':unit}
    if decimals is not None:defaults['decimals']=decimals
    if thresholds:defaults['thresholds']={'mode':'absolute','steps':[{'color':'green','value':None}]+[{'color':c,'value':v} for v,c in thresholds]}
    if kind=='timeseries':defaults['custom']={'lineWidth':2,'fillOpacity':10,'showPoints':'never'}
    p={'type':kind,'title':title,'datasource':DS,'gridPos':{'x':x,'y':y,'w':w,'h':h},'targets':targets,'fieldConfig':{'defaults':defaults,'overrides':[]},'description':description}
    if kind=='stat':p['options']={'reduceOptions':{'calcs':['lastNotNull']},'colorMode':'value','graphMode':'area'}
    if kind=='bargauge':p['options']={'reduceOptions':{'calcs':['lastNotNull']},'orientation':'horizontal','displayMode':'gradient'}
    if kind=='table':p['options']={'showHeader':True};[t.update({'format':'table','instant':True}) for t in targets]
    return p


def dashboard(uid,title,panels,tags):
    for i,p in enumerate(panels):p['id']=i+1
    return {'uid':uid,'title':title,'tags':['wealth-os',*tags],'timezone':'Asia/Taipei','schemaVersion':41,'version':1,'refresh':'30s','time':{'from':'now-24h','to':'now'},'panels':panels,'editable':False}


overview=dashboard('wealth-os-overview','Wealth OS · 總覽',[
    panel('Apple Pay Webhook P95',['route:http_request_duration_seconds:p95_5m{route="/api/v1/webhooks/apple-pay"}'],0,0,6,5,'stat','s',thresholds=[(.15,'red')],decimals=3,description='規格：必須小於 150ms'),
    panel('Webhook 今日結果',['sum by (status) (increase(ledger_webhook_total[1d]))'],6,0,6,5,'bargauge',legend=['{{status}}']),
    panel('待審核交易',['ledger_transactions{status="needs_review"}','ledger_transactions{status="pending"}'],12,0,6,5,'stat',legend=['needs_review','pending'],thresholds=[(30,'orange')]),
    panel('距上次成功備份',['database_backup_age_seconds'],18,29,6,5,'stat','s',description='每天備份時超過 26 小時、每週備份時超過 7 天 2 小時會送告警；關閉自動備份時不會'),
    panel('備份大小與剩餘空間',['database_backup_size_bytes','min(database_backup_free_bytes)'],0,29,18,5,unit='bytes',legend=['最近一次備份','剩餘空間']),
    panel('服務健康',['up'],18,0,6,5,'stat',legend=['{{service}}'],thresholds=[(0.5,'green')],description='1 = 指標可擷取'),
    panel('HTTP 請求率（依狀態）',['sum by (status) (rate(http_requests_total[5m]))'],0,5,12,8,unit='reqps',legend=['{{status}}']),
    panel('HTTP 錯誤率',['sum(rate(http_requests_total{status=~"5.."}[5m])) / clamp_min(sum(rate(http_requests_total[5m])),1e-9)'],12,5,12,8,unit='percentunit',legend=['5xx ratio']),
    panel('P95／P99 延遲（前 8 路由）',['topk(8, route:http_request_duration_seconds:p95_5m)','topk(8, route:http_request_duration_seconds:p99_5m)'],0,13,24,9,unit='s',legend=['p95 {{route}}','p99 {{route}}']),
    panel('登入結果（24 小時）',['sum by (method,result) (increase(auth_login_total[1d]))'],0,22,12,7,'bargauge',legend=['{{method}} {{result}}'],description='bad_password／locked／ip_throttled 突增代表有人在猜密碼'),
    panel('登入失敗率',['sum(rate(auth_login_total{result!="success"}[15m]))*900'],12,22,12,7,unit='short',legend=['15 分鐘失敗次數'],thresholds=[(20,'red')]),
],['api'])

workers=dashboard('wealth-os-workers','Wealth OS · Worker、佇列與資料源',[
    panel('佇列深度',['sum by (queue,status) (jobs_queue_depth)'],0,0,12,8,legend=['{{queue}} {{status}}']),
    panel('最舊待處理工作（秒）',['jobs_oldest_pending_seconds'],12,0,12,8,unit='s',legend=['{{queue}}'],thresholds=[(900,'red')]),
    panel('工作完成率（依結果）',['sum by (queue,status) (rate(worker_jobs_total[5m]))'],0,8,12,8,unit='ops',legend=['{{queue}} {{status}}']),
    panel('工作耗時 P95（依類型）',['histogram_quantile(0.95, sum by (le,kind) (rate(worker_job_duration_seconds_bucket[15m])))'],12,8,12,8,unit='s',legend=['{{kind}}']),
    panel('24 小時失敗工作',['jobs_failed_24h'],0,16,8,7,'bargauge',legend=['{{queue}}'],thresholds=[(1,'orange'),(10,'red')]),
    panel('資料來源同步狀態（1 正常／0 失敗／-1 未執行）',['market_source_sync_status'],8,16,16,7,'bargauge',legend=['{{source_id}}'],thresholds=[(-0.5,'orange'),(0.5,'green')]),
    panel('距上次同步成功（小時）',['(time() - market_source_last_success_timestamp_seconds) / 3600'],0,23,24,8,'bargauge','h',legend=['{{source_id}}'],thresholds=[(26,'orange'),(72,'red')]),
],['workers'])

ai=dashboard('wealth-os-ai','Wealth OS · LLM、Embedding 與記帳分類',[
    panel('今日 LLM 花費（USD）',['sum(llm_usage_cost_usd_today)'],0,0,6,5,'stat','currencyUSD',decimals=4),
    panel('記帳快取命中率（1 天）',['ledger:classification_cache_hit_ratio:1d'],6,0,6,5,'stat','percentunit',thresholds=[(0,'orange'),(.6,'green')],description='memory_exact + memory_vector，零 Token 成本'),
    panel('AI 分類準確率（7 天）',['ledger:ai_accuracy:7d'],12,0,6,5,'stat','percentunit',description='1 − 使用者改分類次數／自動分類次數'),
    panel('Embedding 錯誤（1 小時）',['sum by (reason) (increase(embedding_errors_total[1h]))'],18,0,6,5,'stat',legend=['{{reason}}'],thresholds=[(1,'orange'),(10,'red')]),
    panel('分類來源',['sum by (source) (rate(ledger_classification_source_total[1h])) * 3600'],0,5,12,8,unit='short',legend=['{{source}}'],description='每小時筆數：memory_exact／memory_vector／llm_local／llm_cloud／needs_review'),
    panel('手動改分類',['sum by (previous_source) (increase(ledger_classification_override_total[1d]))'],12,5,12,8,'bargauge',legend=['{{previous_source}}']),
    panel('LLM Token（依模組／模型）',['sum by (module,model,type) (rate(llm_tokens_total[15m])) * 60'],0,13,12,8,unit='short',legend=['{{module}} {{model}} {{type}}/min']),
    panel('LLM 推論耗時 P95',['histogram_quantile(0.95, sum by (le,module,model) (rate(llm_request_duration_seconds_bucket[30m])))'],12,13,12,8,unit='s',legend=['{{module}} {{model}}']),
    panel('LLM 備援切換',['sum by (module,from_location) (increase(llm_fallback_total[1d]))'],0,21,8,7,'bargauge',legend=['{{module}} from {{from_location}}']),
    panel('bge-m3 延遲 P95',['histogram_quantile(0.95, sum by (le) (rate(embedding_request_duration_seconds_bucket[15m])))'],8,21,8,7,unit='s'),
    panel('向量覆蓋',['ledger_merchant_memory','market_document_chunks'],16,21,8,7,'bargauge',legend=['商家記憶 embedded={{embedded}}','RAG 段落 embedded={{embedded}}']),
],['llm','ledger'])

for name,data in (('wealth-os-overview.json',overview),('wealth-os-workers.json',workers),('wealth-os-ai.json',ai)):
    (OUT/name).write_text(json.dumps(data,ensure_ascii=False,indent=1)+'\n')
print('wrote',len([p for p in OUT.glob('*.json') if not p.name.startswith('._')]),'dashboards')
