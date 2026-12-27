import asyncio
import hmac
import json
from typing import Literal
from contextlib import asynccontextmanager
from datetime import date,datetime,timedelta,timezone
from decimal import Decimal,InvalidOperation
from uuid import uuid4
from zoneinfo import ZoneInfo
from fastapi import FastAPI,Depends,HTTPException,Header,Query,WebSocket,WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse,Response
from fastapi.exceptions import RequestValidationError
from starlette.requests import HTTPConnection
from pydantic import BaseModel,Field
from sqlalchemy import select,func,text,inspect as sa_inspect
from sqlalchemy.exc import SQLAlchemyError
from .config import settings
from .db import get_db,Session,now
from .models import Instrument,Bar,Source,Agent,Provider,Budget,Usage,Job,Backtest,PaperAccount,PaperOrder,Position,CashEntry,AlertRule,Alert,Report,Outbox,Note,Event,TradingDay,Schedule,AppSetting,WorkflowEvent
from .schemas import RefreshInput,BacktestRequest,ProviderInput,AgentPatch,AccountInput,OrderInput,RuleInput,QuoteInput,NoteInput,SourceInput,ScheduleInput,MarketQuoteInput,SecretInput,HistoryRequest,ModelListInput,LLMFlagsInput,RetentionInput,WorkflowEventInput,BackupInput,SchedulerInput
from .data import public,json_value,research,screener,latest_bars
from .workflows import enqueue,quality,process_paper,create_outbox,owned_by,report_owner
from .seed import seed,seed_demo
from .llm import validate_endpoint,build_request,effective_endpoint
from .connectors import validate_source_url,ADAPTERS,config_adapter,api_key,save_fact,HISTORY
from .scheduler import dispatch
from .market import ingest_quote,quote_state
from .storage import storage_state
from .runtime import llm_flags
from .model_catalog import list_models
from .modules.compose.layout import in_use as arranged
from .modules.compose.models import ResearchRole
from .modules.compose.router import router as compose_router
from .manual_refresh import start_refresh,status as refresh_status
from .research_context import overview_context,ordered_watchlist,set_watch,stock_news,watch_ids,with_watch
from .core.auth import auth,current_user,require_admin,token_principal,resolve as resolve_principal
from .core.auth_router import router as auth_router
from .core.signup_router import router as signup_router
from .core.spaces_router import router as spaces_router
from .core import backup,policy,quota
from .core.process import keep_to_itself
from .history import months_waiting,plan_instrument,settings_state as history_settings
from .credentials import save_secret
from .telegram import configuration as telegram_configuration,public_configuration
from .retention import state as retention_state
from .source_guide import free_key_guide
from .sector_analysis import market_industries
from .modules.prompts.catalogue import LLM_AGENTS
from .research_runs import role_view


@asynccontextmanager
async def lifespan(app):
    keep_to_itself()
    with Session.begin() as db:seed(db)
    yield


app=FastAPI(title='Personal Wealth OS API',version='0.2.0',lifespan=lifespan,dependencies=[Depends(auth)])
from .strategy_api import router as strategy_router
from .telegram_api import router as telegram_router
from .modules.external_mcp.router import router as external_mcp_router
from .modules.ledger.router import router as ledger_router,webhooks as webhook_router
from .modules.reminders.router import router as reminder_router
from .modules.flows.router import router as flows_router
from .modules.scan.router import router as scan_router
from .modules.statements.router import router as statement_router
from .modules.wealth.queries import last_close
from .modules.wealth.router import router as wealth_router,market_router as rag_router
from .modules.prompts.router import router as prompt_router
from .research_api import router as research_router
from .core.metrics import MetricsMiddleware,metrics_response,register_database_collector
app.include_router(auth_router)
app.include_router(signup_router)
app.include_router(spaces_router)
app.include_router(strategy_router)
app.include_router(telegram_router)
app.include_router(external_mcp_router)
for module_router in (ledger_router,scan_router,statement_router,reminder_router,flows_router,webhook_router,wealth_router,rag_router,prompt_router,research_router,compose_router):app.include_router(module_router)
register_database_collector()
app.add_middleware(MetricsMiddleware)
app.add_middleware(CORSMiddleware,allow_origins=settings().cors_origins.split(','),allow_credentials=False,allow_methods=['GET','POST','PATCH','PUT','DELETE'],allow_headers=['Authorization','Content-Type','Idempotency-Key','X-Requested-With'])


@app.exception_handler(ValueError)
async def value_error(request,exc):
    from fastapi.responses import JSONResponse
    return JSONResponse(status_code=422,content={'detail':str(exc)})


@app.exception_handler(RequestValidationError)
async def request_validation(request,exc):
    from fastapi.responses import JSONResponse
    # Validation details must never echo credentials submitted in a request body.
    return JSONResponse(status_code=422,content={'detail':[{k:e[k] for k in ('loc','msg','type') if k in e} for e in exc.errors()]})


@app.get('/health/live')
def live():return {'status':'ok'}


@app.get('/metrics',include_in_schema=False)
def metrics():return metrics_response()


@app.get('/api/v1/system')
def system(user=Depends(auth),db=Depends(get_db)):
    s=settings()
    schedule=db.get(AppSetting,'scheduler')
    telegram=public_configuration(db,user.id)  # the caller's own bot
    flags=llm_flags(db)
    return {'name':'Personal Wealth OS','version':'0.2.0','timezone':s.timezone,'llm_enabled':flags['enabled'],'allow_paid_llm':flags['allow_paid_llm'],'telegram_enabled':telegram['enabled'],'telegram_configured':telegram['configured'],'scheduler_enabled':schedule.value.get('enabled',False) if schedule else s.scheduler_enabled,'provider_kinds':['ollama','gemini','openai','claude'],'realtime_mode':'ingestion_interface_ready','history_policy':history_settings(db),'api_docs':'/docs'}


@app.put('/api/v1/credentials/{reference}')
def credential_put(reference:str,data:SecretInput,db=Depends(get_db)):
    save_secret(db,reference,data.value)
    db.commit()
    return {'reference':reference,'configured':True}


@app.post('/api/v1/sources/sync-free',status_code=202)
def sources_free(db=Depends(get_db)):
    jobs=[]
    for source in db.scalars(select(Source).where(Source.enabled.is_(True))):
        if source.key_ref and not api_key(source.key_ref):continue
        if config_adapter(source) in HISTORY:continue
        job=enqueue(db,'source_sync',{'source_id':source.id})
        jobs.append({'id':job.id,'source_id':source.id})
    db.commit()
    return {'jobs':jobs,'message':'已排入已啟用且憑證齊備的免費來源'}


@app.put('/api/v1/settings/scheduler')
def scheduler_setting(data:SchedulerInput,db=Depends(get_db)):
    from .core.catchup import locked
    row=locked(db,'scheduler');value={'enabled':settings().scheduler_enabled,'catch_up':'day',**row.value}
    # Times that passed while it was switched off were not missed (scheduler.signature).
    if data.enabled and not value['enabled']:value['since']=now().isoformat()
    row.value={**value,'enabled':data.enabled,**({'catch_up':data.catch_up} if data.catch_up else {})}
    db.commit()
    return scheduler_state(db)


@app.get('/api/v1/settings/scheduler')
def scheduler_state(db=Depends(get_db)):
    from .core.catchup import LIMITS,log
    row=db.get(AppSetting,'scheduler');value=row.value if row else {}
    return {'enabled':value.get('enabled',settings().scheduler_enabled),'catch_up':value.get('catch_up','day'),'choices':LIMITS,'log':log(db)}


@app.post('/api/v1/market/quotes')
def market_ingest(data:MarketQuoteInput,x_feed_token:str=Header(default=''),db=Depends(get_db)):
    token=settings().market_ingest_token
    if not token or not hmac.compare_digest(token,x_feed_token):raise HTTPException(403,'行情轉接金鑰尚未設定或不符')
    result=ingest_quote(db,data)
    db.commit()
    return result


@app.get('/api/v1/market/quotes/{iid}')
def market_quote(iid:str,db=Depends(get_db)):return quote_state(db,iid)


@app.websocket('/api/v1/ws/market')
async def market_socket(socket:WebSocket):
    await socket.accept()
    try:
        request=await asyncio.wait_for(socket.receive_json(),timeout=5)
        # Browser: the session cookie travels with the handshake. Scripts: a token in the first message.
        principal=resolve_principal(socket)
        if not principal and request.get('token'):
            with Session() as db:principal=token_principal(db,str(request.get('token')))
        if not principal or principal.must_change_password or not principal.has('research:read'):await socket.close(code=1008);return
        iid=str(request.get('instrument_id',''))[:40]
        for _ in range(1200):
            with Session() as db:state=quote_state(db,iid)
            await socket.send_json(state)
            await asyncio.sleep(.5)
    except (WebSocketDisconnect,asyncio.TimeoutError):pass


@app.get('/api/v1/health/ready')
def ready(db=Depends(get_db)):
    db.execute(text('select 1'))
    return {'database':'postgresql','status':'ok'}


@app.get('/api/v1/dashboard')
def dashboard(user=Depends(current_user),db=Depends(get_db)):
    return json_value({**overview_context(db,user.id),'quality':quality(db),'instruments':db.scalar(select(func.count()).select_from(Instrument).where(Instrument.market!='DEMO')),'bars':db.scalar(select(func.count()).select_from(Bar).where(~Bar.instrument_id.like('DEMO:%'))),'jobs':[job_view(x,user) for x in db.scalars(visible_jobs(user).order_by(Job.created_at.desc()).limit(8))],'events':[public(x) for x in db.scalars(select(Event).order_by(Event.first_seen_at.desc()).limit(6))],# A report embeds one person's watchlist, so everyone sees only their own.
        'reports':[public(x) for x in db.scalars(select(Report).where(owned_by(db,Report,user.id)).order_by(Report.created_at.desc()).limit(2))],'candidates':screener(db,instrument_ids=watch_ids(db,user.id))})


@app.get('/api/v1/market/index')
def market_index(db=Depends(get_db)):
    """The last close of the TAIEX and its change, for a page that only names the market; the dashboard has the whole chart."""
    last=last_close(db,'TWSE:TAIEX');before=last and last_close(db,'TWSE:TAIEX',date.fromisoformat(last['date'])-timedelta(days=1))
    return last and {'date':last['date'],'close':last['close'],'change':last['close']/before['close']-1 if before else None}


def visible_jobs(user):
    """Admins see the whole queue (other people's content removed by job_view); members only jobs they
    started; tokens only modules they may read."""
    q=select(Job);hidden=policy.hidden_job_kinds(user)
    if hidden:q=q.where(Job.kind.not_in(hidden))
    return q if user.is_admin else q.where(Job.payload['user_id'].astext==user.id)


def own_job(db,jid,user,change=False):
    q=select(Job).where(Job.id==jid)
    row=db.scalar(q.with_for_update() if change else q)
    mine=row and (user.is_admin or (row.payload or {}).get('user_id')==user.id)
    # A history backfill is shared market data: whoever asks for the same stock follows the same job.
    if row and not mine and not change and row.kind=='history_complete':mine=True
    if not mine or not user.has(policy.job_module(row.kind)+(':write' if change else ':read')):raise HTTPException(404,'找不到工作')
    return row


def job_view(row,user):
    """What a caller may see of a job. Someone else's question, prompt, picks or answer is nobody's
    business but theirs, administrators included: they keep kind, status, times and error."""
    data=public(row);owner=(row.payload or {}).get('user_id')
    if owner and owner!=user.id:
        shared=row.kind=='history_complete'  # market data, not personal
        data['payload']={k:v for k,v in row.payload.items() if k!='user_id'} if shared else {}
        if not shared:data['result']={};data['redacted']=True
    return data


@app.post('/api/v1/research/refresh',status_code=202)
def research_refresh(data:RefreshInput|None=None,db=Depends(get_db)):
    result=start_refresh(db,data.flow_id if data else None,deliver=bool(data and data.deliver))
    db.commit()
    return result


@app.get('/api/v1/research/refresh/latest')
def latest_refresh(db=Depends(get_db)):return refresh_status(db)


@app.post('/api/v1/demo')
def demo(db=Depends(get_db)):
    count=seed_demo(db)
    db.commit()
    return {'inserted':count,'label':'合成示範資料，不代表歷史行情'}


@app.get('/api/v1/instruments')
def instruments(q:str='',watched:bool=False,limit:int=Query(200,ge=1,le=3000),user=Depends(current_user),db=Depends(get_db)):
    mine=watch_ids(db,user.id)
    query=select(Instrument)
    if q:query=query.where((Instrument.code.ilike('%'+q+'%')) | (Instrument.name.ilike('%'+q+'%')))
    if watched:query=query.where(Instrument.id.in_(list(mine) or ['-']))
    rows=[with_watch(public(x),mine) for x in db.scalars(query.order_by(Instrument.code).limit(limit if watched or q else 3000))]
    return sorted(rows,key=lambda x:(not x['watched'],x['code']))[:limit]


class WatchPatch(BaseModel):watched:bool


@app.patch('/api/v1/instruments/{iid}/watch')
def watch(iid:str,data:WatchPatch,user=Depends(current_user),db=Depends(get_db)):
    inst=db.get(Instrument,iid)
    if not inst:raise HTTPException(404,'找不到商品')
    newly_added=set_watch(db,user.id,iid,data.watched) and data.watched
    history=plan_instrument(db,iid) if newly_added and inst.market in ('TWSE','TPEX') and inst.kind in ('stock','etf') else None
    db.commit()
    return {**public(inst),'watched':data.watched,'history':history}


@app.put('/api/v1/watchlist/order')
def watch_order(data:dict,user=Depends(current_user),db=Depends(get_db)):
    from .models import WatchItem
    ids=data.get('ids',[]);expected={x.id for x in ordered_watchlist(db,user.id)}
    if not isinstance(ids,list) or len(ids)!=len(set(ids)) or set(ids)!=expected:raise ValueError('排序必須包含目前全部真實自選股，且不可重複')
    for n,iid in enumerate(ids):db.get(WatchItem,(user.id,iid)).position=n
    db.commit()
    return {'ids':ids}


@app.get('/api/v1/instruments/{iid}/research')
def instrument_research(iid:str,timeframe:Literal['day','week','month','year']='day',user=Depends(current_user),db=Depends(get_db)):
    data=research(db,iid,timeframe=timeframe)
    return json_value({**data,'instrument':with_watch(data['instrument'],watch_ids(db,user.id)),'events':stock_news(db,data['instrument']),'filling':months_waiting(db,iid)})


@app.post('/api/v1/instruments/{iid}/history',status_code=202)
def instrument_history(iid:str,data:HistoryRequest,user=Depends(current_user),db=Depends(get_db)):
    active=db.scalar(select(Job).where(Job.kind=='history_complete',Job.status.in_(['pending','running']),Job.payload['instrument_id'].astext==iid).limit(1))
    if active:return job_view(active,user)
    quota.ensure_history(db,user)
    plan=plan_instrument(db,iid,data.months)
    job=enqueue(db,'history_complete',{**plan,'dependencies':plan['jobs'],'user_id':user.id},queue='research',priority=40)
    db.commit()
    return public(job)


@app.get('/api/v1/history/policy')
def history_policy(db=Depends(get_db)):return history_settings(db)


@app.post('/api/v1/history/plan',status_code=202)
def history_plan(db=Depends(get_db)):
    job=enqueue(db,'history_plan',{},queue='research',priority=30)
    db.commit()
    return public(job)


@app.get('/api/v1/storage')
def storage(db=Depends(get_db)):return storage_state(db)


@app.get('/api/v1/settings/backup')
def backup_settings(db=Depends(get_db)):return backup.state(db)


@app.put('/api/v1/settings/backup')
def backup_update(data:BackupInput,db=Depends(get_db)):
    backup.update(db,data.model_dump(exclude_unset=True));db.commit();return backup.state(db)


@app.post('/api/v1/backup',status_code=202)
def backup_now(db=Depends(get_db)):
    job=backup.request(db);db.commit();return public(job)


@app.get('/api/v1/settings/retention')
def retention_settings(db=Depends(get_db)):return retention_state(db)


@app.put('/api/v1/settings/retention')
def retention_update(data:RetentionInput,db=Depends(get_db)):
    row=db.get(AppSetting,'retention')
    if row:row.value=data.model_dump()
    else:db.add(AppSetting(key='retention',value=data.model_dump()))
    db.commit();return retention_state(db)


@app.post('/api/v1/retention/cleanup',status_code=202)
def retention_cleanup(db=Depends(get_db)):
    job=enqueue(db,'retention_cleanup',{});db.commit();return public(job)


@app.get('/api/v1/market/industries')
def industries(db=Depends(get_db)):return market_industries(db)


@app.get('/api/v1/sources/key-guide')
def key_guide(db=Depends(get_db)):return free_key_guide(db)


@app.get('/api/v1/screeners')
def screeners(watched:bool=False,matched:bool=False,user=Depends(current_user),db=Depends(get_db)):
    from .strategy_service import completed_session
    mine=watch_ids(db,user.id)
    rows=[{**x,'instrument':with_watch(x['instrument'],mine)} for x in screener(db,instrument_ids=mine if watched else None)]
    day=completed_session(db)
    return json_value([x for x in rows if str(x['date'])==str(day) and (x['matched'] or not matched)])


@app.post('/api/v1/backtests',status_code=202)
def backtest(data:BacktestRequest,idempotency_key:str|None=Header(default=None),user=Depends(current_user),db=Depends(get_db)):
    job=enqueue(db,'backtest',{**data.model_dump(mode='json'),'user_id':user.id},dedup_key='backtest:'+user.id+':'+idempotency_key[:100] if idempotency_key else None)
    db.commit()
    return public(job)


@app.get('/api/v1/backtests')
def backtests(user=Depends(current_user),db=Depends(get_db)):return json_value([public(x) for x in db.scalars(select(Backtest).where(Backtest.user_id==user.id).order_by(Backtest.created_at.desc()).limit(30))])


@app.get('/api/v1/backtests/{bid}')
def backtest_detail(bid:str,user=Depends(current_user),db=Depends(get_db)):
    obj=db.get(Backtest,bid)
    if not obj or obj.user_id!=user.id:raise HTTPException(404,'找不到回測')
    return json_value(public(obj))


@app.get('/api/v1/agents')
def agents(db=Depends(get_db)):
    """`uses_llm` is the list of the program (modules/prompts/catalogue.py); when a role last worked comes from the jobs."""
    return json_value([{**public(x),**role_view(db,x),'uses_llm':x.id in LLM_AGENTS} for x in db.scalars(select(Agent).where(Agent.id.not_in(select(ResearchRole.id))).order_by(Agent.id))])


@app.patch('/api/v1/agents/{aid}')
def patch_agent(aid:str,data:AgentPatch,db=Depends(get_db)):
    agent=db.get(Agent,aid)
    if not agent:raise HTTPException(404,'找不到 Agent')
    if db.get(ResearchRole,aid):raise HTTPException(409,'自訂的角色請在「AI 與流程 → 角色」修改')
    updates=data.model_dump(exclude_unset=True)
    if any(v is None for k,v in updates.items() if k!='provider_id'):raise ValueError('設定值不可為 null')
    if updates.get('llm_enabled') and aid not in LLM_AGENTS:raise ValueError('此角色使用程式，不支援 LLM 綁定')
    if updates.get('provider_id') and not db.get(Provider,updates['provider_id']):raise ValueError('模型設定不存在')
    if 'config' in updates:
        config=updates['config']
        try:
            maximum=int(config.get('max_calls',4))
            budget=Decimal(str(config.get('daily_budget',0)))
        except (ValueError,TypeError,InvalidOperation):raise ValueError('Agent 次數與預算必須為有效數值') from None
        if not 1<=maximum<=1000:raise ValueError('Agent 呼叫上限須在 1–1000 之間')
        if not budget.is_finite() or not 0<=budget<=10000:raise ValueError('Agent 預算須為 0–10000 USD')
    for k,v in updates.items():setattr(agent,k,v)
    db.commit()
    return public(agent)


@app.post('/api/v1/agents/{aid}/runs',status_code=202)
def run_agent(aid:str,db=Depends(get_db)):
    agent=db.get(Agent,aid)
    if not agent or not agent.enabled or db.get(ResearchRole,aid):raise ValueError('Agent 不存在或已停用')
    job=enqueue(db,'agent_run',{'agent_id':aid})
    db.commit()
    return public(job)


@app.get('/api/v1/sources')
def sources(db=Depends(get_db)):
    result=[]
    for source in db.scalars(select(Source).order_by(Source.group,Source.id)):
        item=public(source)
        item['key_configured']=not source.key_ref or bool(api_key(source.key_ref))
        result.append(item)
    return json_value(result)


class SourcePatch(BaseModel):enabled:bool


@app.get('/api/v1/source-adapters')
def source_adapters():return {'adapters':ADAPTERS,'generic_mapping':{'root_path':'data','mapping':{'code':'symbol','name':'name','date':'date','open':'open','high':'high','low':'low','close':'close','volume':'volume'},'market':'CUSTOM'},'note':'相同格式可直接替換網址；不同格式請使用 JSON 欄位對應或新增 Connector。'}


def validate_source_config(data):
    validate_source_url(data.url)
    adapter=data.config.get('adapter')
    if adapter not in ADAPTERS:raise ValueError('請選擇有效的解析器')
    if any(k in data.config.get('params',{}) for k in ['apikey','api_key','token','access_token']):raise ValueError('請改用 key_ref 與 api_key_param，不把密鑰存進查詢設定')
    if any(str(k).startswith('_') for k in data.config):raise ValueError('底線開頭的設定保留給系統使用')


@app.post('/api/v1/sources')
def source_create(data:SourceInput,db=Depends(get_db)):
    validate_source_config(data)
    source=Source(id='src_'+uuid4().hex[:16],**data.model_dump())
    db.add(source)
    db.flush()
    save_fact(db,source.id,'_source_configuration',data.model_dump())
    db.commit()
    return public(source)


@app.put('/api/v1/sources/{sid}')
def source_update(sid:str,data:SourceInput,db=Depends(get_db)):
    validate_source_config(data)
    source=db.scalar(select(Source).where(Source.id==sid).with_for_update())
    if not source:raise HTTPException(404,'找不到來源')
    quota=source.config.get('_quota')
    for k,v in data.model_dump().items():setattr(source,k,v)
    if quota:source.config={**source.config,'_quota':quota}
    source.status='changed'
    save_fact(db,source.id,'_source_configuration',data.model_dump())
    db.commit()
    return public(source)


@app.get('/api/v1/schedules')
def schedules(include_archived:bool=False,db=Depends(get_db)):
    from .market_clock import post_us_close_time
    rows=[]
    for x in db.scalars(select(Schedule).order_by(Schedule.time)):
        if x.config.get('archived') and not include_archived:continue
        data=public(x)
        data['effective_time']=post_us_close_time(now().astimezone(ZoneInfo(x.timezone)).date(),x.config.get('us_close_offset_minutes',15)) if x.config.get('after_us_close') else x.time
        rows.append(data)
    return json_value(rows)


@app.post('/api/v1/schedules')
def schedule_create(data:ScheduleInput,db=Depends(get_db)):
    if data.event_id and not db.get(WorkflowEvent,data.event_id):raise ValueError('選擇的事件不存在')
    if any(not db.get(Source,sid) for sid in data.source_ids):raise ValueError('排程引用了不存在的來源')
    row=Schedule(**data.model_dump())
    db.add(row)
    db.commit()
    return public(row)


@app.put('/api/v1/schedules/{sid}')
def schedule_update(sid:str,data:ScheduleInput,db=Depends(get_db)):
    row=db.scalar(select(Schedule).where(Schedule.id==sid).with_for_update())
    if not row:raise HTTPException(404,'找不到排程')
    if data.event_id and not db.get(WorkflowEvent,data.event_id):raise ValueError('選擇的事件不存在')
    if any(not db.get(Source,x) for x in data.source_ids):raise ValueError('排程引用了不存在的來源')
    for k,v in data.model_dump().items():setattr(row,k,v)
    db.commit()
    return public(row)


@app.post('/api/v1/schedules/{sid}/run',status_code=202)
def schedule_run(sid:str,db=Depends(get_db)):
    row=db.scalar(select(Schedule).where(Schedule.id==sid).with_for_update())
    if not row:raise HTTPException(404,'找不到排程')
    if row.config.get('archived'):raise HTTPException(409,'舊排程已歸檔，請改用日常事件排程')
    result=dispatch(db,row,now(),manual=True)
    db.commit()
    return {'job_ids':result}


@app.get('/api/v1/workflow-events')
def workflow_events(db=Depends(get_db)):
    return json_value([public(x) for x in db.scalars(select(WorkflowEvent).order_by(WorkflowEvent.name))])


def check_event_sources(db,data):
    if any(not db.get(Source,sid) for sid in data.source_ids):raise ValueError('事件引用了不存在的資料來源')


@app.post('/api/v1/workflow-events')
def event_create(data:WorkflowEventInput,db=Depends(get_db)):
    check_event_sources(db,data);row=WorkflowEvent(**data.model_dump());db.add(row);db.commit();return json_value(public(row))


@app.put('/api/v1/workflow-events/{eid}')
def event_update(eid:str,data:WorkflowEventInput,db=Depends(get_db)):
    check_event_sources(db,data);row=db.get(WorkflowEvent,eid)
    if not row:raise HTTPException(404,'事件不存在')
    if arranged(db,eid) and (set(data.agent_ids)!=set(row.agent_ids) or set(data.source_ids)!=set(row.source_ids) or data.config.get('agent_routes',{})!=row.config.get('agent_routes',{})):raise HTTPException(409,'這個流程的步驟、來源和模型有自己的版本，請在「自動研究流程」的編排頁修改')
    for key,value in data.model_dump().items():setattr(row,key,value)
    row.updated_at=now();db.commit();return json_value(public(row))


@app.post('/api/v1/workflow-events/{eid}/run',status_code=202)
def event_run(eid:str,deliver:bool=False,db=Depends(get_db)):
    event=db.scalar(select(WorkflowEvent).where(WorkflowEvent.id==eid).with_for_update())
    if not event:raise HTTPException(404,'事件不存在')
    if not event.enabled:raise HTTPException(409,'事件已停用')
    active=db.scalar(select(Job).where(Job.kind.in_(('report','send_report')),Job.status.in_(('pending','running')),Job.payload['event_id'].astext==eid,Job.payload['run']['trigger'].astext=='manual').limit(1))
    if active:return {'job_ids':[],'already_running':True,'run_id':active.payload.get('run_id'),'telegram_sent_automatically':False}
    from .agent_schedule import dispatch_event
    from types import SimpleNamespace
    row=SimpleNamespace(id='manual:'+str(uuid4()),event_id=eid,timezone='Asia/Taipei',time=now().strftime('%H:%M'))
    ids=dispatch_event(db,row,now(),manual=True,deliver=deliver);db.commit();return {'job_ids':ids,'telegram_sent_automatically':deliver}


@app.patch('/api/v1/sources/{sid}')
def source_patch(sid:str,data:SourcePatch,db=Depends(get_db)):
    source=db.get(Source,sid)
    if not source:raise HTTPException(404,'找不到來源')
    source.enabled=data.enabled
    db.commit()
    return public(source)


@app.post('/api/v1/sources/{sid}/sync',status_code=202)
def source_sync(sid:str,db=Depends(get_db)):
    source=db.get(Source,sid)
    if not source:raise HTTPException(404,'找不到來源')
    job=enqueue(db,'history_plan',{}) if config_adapter(source) in HISTORY else enqueue(db,'source_sync',{'source_id':sid})
    db.commit()
    return public(job)


@app.get('/api/v1/llm/providers')
def providers(db=Depends(get_db)):
    rows=db.scalars(select(Provider).order_by(Provider.kind,Provider.name))
    return json_value([{**public(x),'base_url':effective_endpoint(x.kind,x.base_url),'endpoint_from_env':x.kind=='ollama' and bool(settings().ollama_base_url.strip()),'key_configured':not x.key_ref or bool(api_key(x.key_ref))} for x in rows])


@app.post('/api/v1/llm/models')
def model_catalog(data:ModelListInput):return list_models(data)


@app.put('/api/v1/settings/llm')
def llm_settings(data:LLMFlagsInput,db=Depends(get_db)):
    row=db.get(AppSetting,'llm')
    if row:row.value=data.model_dump()
    else:db.add(AppSetting(key='llm',value=data.model_dump()))
    db.commit()
    return llm_flags(db)


@app.post('/api/v1/llm/providers')
def create_provider(data:ProviderInput,db=Depends(get_db)):
    validate_endpoint(data.kind,data.base_url)
    row=Provider(**data.model_dump())
    db.add(row)
    db.commit()
    return json_value(public(row))


@app.put('/api/v1/llm/providers/{pid}')
def update_provider(pid:str,data:ProviderInput,db=Depends(get_db)):
    row=db.get(Provider,pid)
    if not row:raise HTTPException(404,'找不到模型設定')
    validate_endpoint(data.kind,data.base_url)
    for k,v in data.model_dump().items():setattr(row,k,v)
    db.commit()
    return json_value(public(row))


@app.get('/api/v1/usage')
def usage(db=Depends(get_db)):
    began=now().astimezone(ZoneInfo('Asia/Taipei')).replace(day=1,hour=0,minute=0,second=0,microsecond=0)
    calls,usd=db.execute(select(func.count(),func.coalesce(func.sum(func.coalesce(Usage.actual_cost,Usage.reserved_cost)),0)).where(Usage.created_at>=began)).one()
    return json_value({'budget':public(db.get(Budget,'global')),'month':{'calls':calls,'usd':usd},'requests':[public(x) for x in db.scalars(select(Usage).order_by(Usage.created_at.desc()).limit(100))],'llm_enabled':settings().llm_enabled,'allow_paid_llm':settings().allow_paid_llm})


class BudgetInput(BaseModel):
    daily_limit:Decimal=Field(ge=0,le=10000)
    monthly_limit:Decimal=Field(ge=0,le=100000)


@app.put('/api/v1/budgets')
def budget(data:BudgetInput,db=Depends(get_db)):
    row=db.get(Budget,'global')
    row.daily_limit=data.daily_limit
    row.monthly_limit=data.monthly_limit
    db.commit()
    return json_value(public(row))


@app.get('/api/v1/ai/quota')
def ai_quota(user=Depends(current_user),db=Depends(get_db)):
    from .core.models import User
    from .modules.ledger import settings as ledger_settings
    # Members never see which model runs, only whether the administrator has set one up.
    return json_value({**quota.status(db,db.get(User,user.id)),'model_ready':bool(ledger_settings.route_dict(ledger_settings.load(db).advisor_route))})


@app.get('/api/v1/settings/ai-quota')
def ai_quota_defaults(db=Depends(get_db)):return json_value(quota.load(db).model_dump())


@app.put('/api/v1/settings/ai-quota')
def ai_quota_update(data:quota.QuotaSettings,db=Depends(get_db)):
    quota.save(db,data);db.commit();return json_value(data.model_dump())


@app.get('/api/v1/jobs')
def jobs(user=Depends(current_user),db=Depends(get_db)):return json_value([job_view(x,user) for x in db.scalars(visible_jobs(user).order_by(Job.created_at.desc()).limit(60))])


@app.get('/api/v1/jobs/{jid}')
def job(jid:str,user=Depends(current_user),db=Depends(get_db)):
    return json_value(job_view(own_job(db,jid,user),user))


@app.post('/api/v1/jobs/{jid}/retry')
def retry(jid:str,user=Depends(current_user),db=Depends(get_db)):
    row=own_job(db,jid,user,change=True)
    if row.status not in ('failed','expired'):raise ValueError('只能重跑已失敗或過期的工作')
    if row.kind=='send_report':raise ValueError('通知可能已交付，請先核對交付紀錄')
    row.status='pending'
    row.max_attempts=max(row.max_attempts,row.attempts+1)
    row.deadline_at=None
    row.error=''
    db.commit()
    return json_value(job_view(row,user))


@app.post('/api/v1/jobs/{jid}/cancel')
def cancel(jid:str,user=Depends(current_user),db=Depends(get_db)):
    row=own_job(db,jid,user,change=True)
    if row.status!='pending':raise ValueError('只能取消尚未開始的工作')
    row.status='cancelled'
    row.updated_at=now()
    db.commit()
    return json_value(job_view(row,user))


@app.get('/api/v1/reports')
def reports(user=Depends(current_user),db=Depends(get_db)):
    """The caller's own reports and deliveries, for administrators too."""
    newest=lambda model:db.scalars(select(model).where(owned_by(db,model,user.id)).order_by(model.created_at.desc()).limit(30))
    return json_value({'reports':[public(x) for x in newest(Report)],'deliveries':[public(x) for x in newest(Outbox) if not x.report_id.startswith('reminder:')]})


def own_report(db,rid,user):
    row=db.get(Report,rid)
    if not row or report_owner(db,row)!=user.id:raise HTTPException(404,'報告不存在或已依保存期限清理')
    return row


@app.post('/api/v1/reports',status_code=202)
def create_report(user=Depends(current_user),db=Depends(get_db)):
    job=enqueue(db,'report',{'cutoff':now().isoformat(),'force_rules':True,'user_id':user.id})
    db.commit()
    return public(job)


@app.get('/api/v1/reports/{rid}/chart.png')
def report_chart(rid:str,theme:Literal['light','dark']='light',narrow:bool=False,user=Depends(current_user),db=Depends(get_db)):
    from .report_charts import render_chart
    return Response(render_chart(own_report(db,rid,user),theme,narrow),media_type='image/png',headers={'Cache-Control':'private, max-age=300'})


@app.post('/api/v1/reports/{rid}/send',status_code=202)
def send_report(rid:str,user=Depends(current_user),db=Depends(get_db)):
    own_report(db,rid,user)
    if not telegram_configuration(db,user.id)['enabled']:raise HTTPException(409,'尚未啟用你的 Telegram，沒有送出訊息')
    job=enqueue(db,'send_report',{'report_id':rid,'user_id':user.id},dedup_key='send:'+rid)
    db.commit()
    return public(job)


@app.get('/api/v1/paper/accounts')
def accounts(user=Depends(current_user),db=Depends(get_db)):
    result=[]
    for account in db.scalars(select(PaperAccount).where(PaperAccount.user_id==user.id).order_by(PaperAccount.created_at)):
        positions=[]
        equity=account.cash
        for position in db.scalars(select(Position).where(Position.account_id==account.id,Position.quantity>0)):
            bars=latest_bars(db,position.instrument_id,limit=1)
            mark=Decimal(str(bars[-1]['close'])) if bars else Decimal(0)
            equity+=mark*position.quantity
            positions.append({**public(position),'mark':float(mark),'market_value':float(mark*position.quantity)})
        result.append({**public(account),'equity':equity,'positions':positions,'orders':[public(x) for x in db.scalars(select(PaperOrder).where(PaperOrder.account_id==account.id).order_by(PaperOrder.submitted_at.desc()))]})
    return json_value(result)


@app.post('/api/v1/paper/accounts')
def account_create(data:AccountInput,user=Depends(current_user),db=Depends(get_db)):
    account=PaperAccount(user_id=user.id,name=data.name,initial_cash=data.initial_cash,cash=data.initial_cash)
    db.add(account)
    db.flush()
    db.add(CashEntry(account_id=account.id,amount=data.initial_cash,kind='deposit'))
    db.commit()
    return json_value(public(account))


def own_account(db,aid,user):
    row=db.get(PaperAccount,aid)
    if not row or row.user_id!=user.id:raise HTTPException(404,'找不到帳戶')
    return row


@app.post('/api/v1/paper/accounts/{aid}/orders')
def order_create(aid:str,data:OrderInput,user=Depends(current_user),db=Depends(get_db)):
    own_account(db,aid,user)
    inst=db.get(Instrument,data.instrument_id)
    if not inst or inst.market not in ('TWSE','TPEX') or inst.kind!='stock':raise ValueError('向前模擬只接受真實普通股主檔；示範資料請在回測中使用')
    if data.quantity%1000:raise ValueError('此版模擬使用整股，每筆須為 1000 股的倍數')
    order=PaperOrder(account_id=aid,**data.model_dump())
    db.add(order)
    db.commit()
    return json_value(public(order))


@app.post('/api/v1/paper/accounts/{aid}/process',status_code=202)
def account_process(aid:str,user=Depends(current_user),db=Depends(get_db)):
    own_account(db,aid,user)
    job=enqueue(db,'paper_process',{'account_id':aid,'user_id':user.id})
    db.commit()
    return public(job)


@app.get('/api/v1/monitor')
def monitor(user=Depends(current_user),db=Depends(get_db)):
    rules=select(AlertRule.id).where(AlertRule.user_id==user.id)
    return json_value({'mode':'replay_only','rules':[public(x) for x in db.scalars(select(AlertRule).where(AlertRule.user_id==user.id))],'alerts':[public(x) for x in db.scalars(select(Alert).where(Alert.rule_id.in_(rules)).order_by(Alert.created_at.desc()).limit(100))]})


@app.post('/api/v1/alert-rules')
def rule_create(data:RuleInput,user=Depends(current_user),db=Depends(get_db)):
    if not db.get(Instrument,data.instrument_id):raise ValueError('商品不存在')
    row=AlertRule(user_id=user.id,**data.model_dump())
    db.add(row)
    db.commit()
    return json_value(public(row))


@app.patch('/api/v1/alert-rules/{rid}')
def rule_patch(rid:str,data:SourcePatch,user=Depends(current_user),db=Depends(get_db)):
    row=db.get(AlertRule,rid)
    if not row or row.user_id!=user.id:raise HTTPException(404,'找不到規則')
    row.enabled=data.enabled
    db.commit()
    return public(row)


@app.post('/api/v1/monitor/quotes',status_code=202)
def quote(data:QuoteInput,user=Depends(current_user),db=Depends(get_db)):
    if data.mode!='replay':raise ValueError('正式即時行情尚未接入，請使用明示的重播模式')
    if data.event_time.tzinfo is None:raise ValueError('請提供帶時區的行情時間')
    job=enqueue(db,'monitor_quote',{**data.model_dump(mode='json'),'user_id':user.id})
    db.commit()
    return public(job)


@app.get('/api/v1/notes')
def notes(iid:str,user=Depends(current_user),db=Depends(get_db)):return [public(x) for x in db.scalars(select(Note).where(Note.user_id==user.id,Note.instrument_id==iid).order_by(Note.created_at.desc()))]


@app.post('/api/v1/notes')
def note_create(data:NoteInput,user=Depends(current_user),db=Depends(get_db)):
    row=Note(user_id=user.id,**data.model_dump())
    db.add(row)
    db.commit()
    return public(row)


@app.get('/api/v1/events')
async def events_stream(user=Depends(current_user)):
    async def stream():
        for _ in range(120):
            with Session() as db:
                items=json_value([job_view(x,user) for x in db.scalars(visible_jobs(user).order_by(Job.updated_at.desc()).limit(10))])
            yield 'data: '+json.dumps(items,ensure_ascii=False)+'\n\n'
            await asyncio.sleep(5)
    return StreamingResponse(stream(),media_type='text/event-stream',headers={'Cache-Control':'no-cache'})
