"""Route classification, what members can read, token/MCP scopes and per-person AI limits."""
import json
from datetime import timedelta
from decimal import Decimal
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from starlette.requests import HTTPConnection
from app.main import app
from app.config import settings
from app.db import now,transaction
from app.data import upsert_instrument
from app.models import Agent,AppSetting,Job,Provider,Report,Usage
from app.core import auth as A,policy,quota
from app.core.models import ApiToken,User
from test_auth import H,make_user,signed_in as login

real=pytest.mark.real_auth
OWNER_LOGIN=('owner','owner-test-passphrase')


def api_routes():
    found=set()
    def walk(routes,prefix=''):
        for r in routes:
            path=prefix+getattr(r,'path','')
            if getattr(r,'methods',None):found.update((m,path) for m in r.methods if m not in ('HEAD','OPTIONS'))
            elif getattr(r,'routes',None):walk(r.routes,path)
    for path,item in app.openapi()['paths'].items():found.update((m.upper(),path) for m in item)
    walk(app.routes)
    return sorted((m,p) for m,p in found if p.startswith('/api/'))


# Shared system routes that are closed on purpose. A route in neither list fails the test below,
# so a new endpoint cannot be merged without deciding who may use it.
ADMIN_ONLY={
    ('GET','/api/v1/agents'),('PATCH','/api/v1/agents/{aid}'),('POST','/api/v1/agents/{aid}/runs'),
    ('PUT','/api/v1/budgets'),('PUT','/api/v1/credentials/{reference}'),('POST','/api/v1/demo'),('POST','/api/v1/history/plan'),
    ('POST','/api/v1/llm/models'),('GET','/api/v1/llm/providers'),('POST','/api/v1/llm/providers'),('PUT','/api/v1/llm/providers/{pid}'),('GET','/api/v1/usage'),
    ('POST','/api/v1/market/quotes'),('POST','/api/v1/market/rag/index'),
    ('POST','/api/v1/reports'),('GET','/api/v1/system/alerts'),('POST','/api/v1/system/alerts/test'),
    ('GET','/api/v1/mcp-servers'),('POST','/api/v1/mcp-servers'),('PUT','/api/v1/mcp-servers/{sid}'),('DELETE','/api/v1/mcp-servers/{sid}'),('POST','/api/v1/mcp-servers/{sid}/discover'),
    ('PUT','/api/v1/mcp-servers/{sid}/tools'),('POST','/api/v1/mcp-servers/{sid}/call'),('GET','/api/v1/mcp-servers/{sid}/calls'),
    ('POST','/api/v1/research/refresh'),('GET','/api/v1/research/refresh/latest'),('POST','/api/v1/retention/cleanup'),
    ('GET','/api/v1/schedules'),('POST','/api/v1/schedules'),('PUT','/api/v1/schedules/{sid}'),('POST','/api/v1/schedules/{sid}/run'),
    ('GET','/api/v1/settings/ai-quota'),('PUT','/api/v1/settings/ai-quota'),('PUT','/api/v1/settings/llm'),('GET','/api/v1/settings/scheduler'),('PUT','/api/v1/settings/scheduler'),
    ('GET','/api/v1/settings/backup'),('PUT','/api/v1/settings/backup'),('POST','/api/v1/backup'),
    ('GET','/api/v1/settings/retention'),('PUT','/api/v1/settings/retention'),
    ('GET','/api/v1/source-adapters'),('GET','/api/v1/sources'),('POST','/api/v1/sources'),('GET','/api/v1/sources/key-guide'),('POST','/api/v1/sources/sync-free'),
    ('PUT','/api/v1/sources/{sid}'),('PATCH','/api/v1/sources/{sid}'),('POST','/api/v1/sources/{sid}/sync'),
    ('GET','/api/v1/storage'),('POST','/api/v1/strategy-scorecard/refresh'),
    ('GET','/api/v1/workflow-events'),('POST','/api/v1/workflow-events'),('PUT','/api/v1/workflow-events/{eid}'),('POST','/api/v1/workflow-events/{eid}/run'),
}


def test_every_route_is_classified():
    routes=api_routes();assert len(routes)>120
    open_routes=[r for r in routes if not A.PUBLIC.match(r[1])]
    sample=lambda p:p.replace('{','x').replace('}','')
    unclassified=[r for r in open_routes if policy.rule_for(r[0],sample(r[1])) is None and r not in ADMIN_ONLY]
    assert not unclassified,f'decide in core/policy.py who may call: {unclassified}'
    stale=[r for r in ADMIN_ONLY if r not in routes or policy.rule_for(r[0],sample(r[1])) is not None]
    assert not stale,f'ADMIN_ONLY no longer matches the app: {stale}'
    assert policy.required('GET','/api/v1/something-new')==('admin',)


@real
def test_member_cannot_read_others_report_or_system_settings(db):
    db.add(Report(title='R',content='owner watchlist',evidence={'watchlist_snapshot':[{'code':'2330'}]}))
    db.add(Provider(name='gemma',kind='ollama',model='gemma4',base_url='http://10.9.8.7:11434',enabled=True,is_free=True));db.commit()
    make_user(db,'nina');m=login('nina');admin=login(*OWNER_LOGIN)
    rid=db.scalar(select(Report.id))
    assert m.get('/api/v1/reports').json()=={'reports':[],'deliveries':[]} and len(admin.get('/api/v1/reports').json()['reports'])==1
    assert m.get(f'/api/v1/reports/{rid}/chart.png').status_code==404 and m.post(f'/api/v1/reports/{rid}/send',headers=H).status_code==404
    for method,path in sorted(ADMIN_ONLY):
        if method=='GET':assert m.get(path.replace('{rid}','x')).status_code==403,path
    for path in ('/ledger/settings','/ledger/embedding/status','/auth/users','/auth/events'):assert m.get('/api/v1'+path).status_code==403,path
    assert m.get('/api/v1/dashboard').json()['reports']==[] and len(admin.get('/api/v1/dashboard').json()['reports'])==1
    # The model, its address and even its name are the administrators' business.
    assert m.get('/api/v1/llm/providers').status_code==403 and m.get('/api/v1/ai/quota').json()['model_ready'] is False
    assert '10.9.8.7' in admin.get('/api/v1/llm/providers').text
    # Everything a member's own pages load still works.
    for path in ('system','instruments','monitor','jobs','strategies','strategy-scorecard','strategy-signals','preopen-context','backtests','paper/accounts','market/rag/stats',
                 'ledger/accounts','ledger/categories','ledger/summary','ledger/transactions','ledger/review','ledger/imports','ledger/memory','ledger/webhook-keys','wealth/overview','wealth/holdings','wealth/questions','ai/quota','auth/me/tokens/scopes'):
        assert m.get('/api/v1/'+path).status_code==200,path


def bearer(client,**body):
    created=client.post('/api/v1/auth/me/tokens',json={'name':'t',**body},headers=H)
    assert created.status_code==201,created.text
    return created.json(),TestClient(app,headers={'Authorization':'Bearer '+created.json()['token']})


@real
def test_token_scopes_limit_what_a_token_can_do(db):
    admin=login(*OWNER_LOGIN)
    # Default: read-only, and not an admin even though its owner is.
    created,api=bearer(admin)
    assert created['scopes']==['research:read','ledger:read','wealth:read']
    assert api.get('/api/v1/ledger/accounts').status_code==200 and api.get('/api/v1/sources').status_code==403
    r=api.post('/api/v1/ledger/accounts',json={'name':'x','kind':'cash'})
    assert r.status_code==403 and 'ledger:write' in r.json()['detail']
    assert api.get('/api/v1/auth/me').json()['scopes']==created['scopes']
    # One module only; write brings read with it.
    created,api=bearer(admin,scopes=['ledger:write'])
    assert created['scopes']==['ledger:read','ledger:write']
    assert api.post('/api/v1/ledger/accounts',json={'name':'x','kind':'cash'}).status_code==201
    assert api.get('/api/v1/wealth/overview').status_code==403 and api.get('/api/v1/instruments').status_code==403
    assert api.post('/api/v1/wealth/ask',json={'question':'本月花多少'}).status_code==403
    # Never account, user or key management, even with the admin scope.
    _,api=bearer(admin,scopes=['admin','ledger:write'])
    assert api.get('/api/v1/sources').status_code==200
    for method,path,body in (('get','/me/telegram',None),('put','/me/telegram',{'chat_id':'1'}),('get','/auth/users',None),('get','/auth/me/sessions',None),('post','/auth/me/tokens',{'name':'y'}),('post','/ledger/webhook-keys',{'name':'y'}),
                             ('post','/auth/users',{'username':'evil','password':'Correct-horse-9'}),('patch','/auth/me',{'display_name':'z'})):
        r=api.request(method,'/api/v1'+path,json=body);assert r.status_code==403 and '瀏覽器' in r.json()['detail'],path
    assert admin.post('/api/v1/auth/me/tokens',json={'name':'t','scopes':['root']},headers=H).status_code==422
    assert admin.post('/api/v1/auth/me/tokens',json={'name':'t','scopes':[]},headers=H).status_code==422


@real
def test_admin_scope_needs_the_admin_role_and_ends_with_it(db):
    make_user(db,'omar');member=login('omar')
    assert member.post('/api/v1/auth/me/tokens',json={'name':'t','scopes':['admin']},headers=H).status_code==422
    boss=make_user(db,'petra','admin');_,api=bearer(login('petra'),scopes=['admin'])
    assert api.get('/api/v1/sources').status_code==200
    db.get(User,boss.id).role='member';db.commit()
    assert api.get('/api/v1/sources').status_code==403


@real
def test_viewer_reads_and_changes_nothing(db):
    make_user(db,'vic','viewer');c=login('vic');mine=[]
    for method,path in api_routes():
        needs=policy.required(method,path.replace('{','x').replace('}',''))
        if method!='GET' and not A.PUBLIC.match(path) and policy.SESSION not in needs and policy.granted('viewer')>=set(needs):mine.append(path)
    assert mine==['/api/v1/jobs/{jid}/cancel','/api/v1/jobs/{jid}/retry']  # both look for the write right of the job's module
    for path in ('ledger/transactions','ledger/summary','wealth/overview','wealth/questions','strategies','instruments'):assert c.get('/api/v1/'+path).status_code==200,path
    for method,path,body in (('post','ledger/accounts',{'name':'x','kind':'cash'}),('post','wealth/snapshots',None),('put','wealth/holdings',{'instrument_id':'0050','quantity':1}),('post','wealth/ask',{'question':'本月花多少'}),('post','ledger/webhook-keys',{'name':'x'})):
        r=c.request(method,'/api/v1/'+path,json=body,headers=H);assert r.status_code==403 and '只能查看' in r.json()['detail'],path
    assert c.get('/api/v1/sources').status_code==403 and c.get('/api/v1/auth/me').json()['scopes']==['research:read','ledger:read','wealth:read']
    created,_=bearer(c);assert created['scopes']==['research:read','ledger:read','wealth:read']
    assert c.post('/api/v1/auth/me/tokens',json={'name':'t','scopes':['ledger:write']},headers=H).status_code==422


@real
def test_modules_can_be_switched_off_for_one_person(db,monkeypatch):
    from app import mcp_server,telegram
    from app.core import api_keys
    from app.modules.ledger.models import WebhookKey
    user=make_user(db,'wes');c=login('wes');admin=login(*OWNER_LOGIN);raw,digest,prefix=api_keys.new_key()
    db.add(WebhookKey(user_id=user.id,name='phone',key_hash=digest,prefix=prefix))
    db.add(AppSetting(key='telegram:'+user.id,value={'enabled':True,'chat_id':'9'}));db.commit()
    monkeypatch.setattr(telegram,'_token',lambda value,env:'1:x' if value else '')
    _,api=bearer(c,scopes=['ledger:write','research:read'])
    pay=lambda:TestClient(app).post('/api/v1/webhooks/apple-pay',json={'amount':'80','merchant':'全家'},headers={'X-API-Key':raw})
    switch=lambda off:admin.patch('/api/v1/auth/users/'+user.id,json={'disabled_scopes':off},headers=H)
    topics=lambda:[t for t in ('reports','budget_alerts','system_alerts') if telegram.recipients(db,t)]
    assert pay().status_code==202 and topics()==['reports','budget_alerts']
    # No research and no AI: the page, the token and the evening report stop at once.
    assert switch(['ai:use','research:read']).json()['disabled_scopes']==['research:read','research:write','ai:use'];db.expire_all()
    r=c.get('/api/v1/strategies');assert r.status_code==403 and r.json()['detail']=='系統管理員沒有為你的帳號開放「台股研究」'
    assert '「AI 功能」' in c.post('/api/v1/wealth/ask',json={'question':'本月花多少'},headers=H).json()['detail']
    assert api.get('/api/v1/strategies').status_code==403 and api.get('/api/v1/ledger/accounts').status_code==200 and topics()==['budget_alerts']
    assert bearer(c)[0]['scopes']==['ledger:read','wealth:read'] and 'research:read' not in [x['id'] for x in c.get('/api/v1/auth/me/tokens/scopes').json()]
    # Bookkeeping read-only: Apple Pay is refused too, reading still works.
    assert switch(['ledger:write']).json()['disabled_scopes']==['ledger:write'];db.expire_all()
    assert pay().status_code==403 and c.get('/api/v1/ledger/accounts').status_code==200 and c.get('/api/v1/strategies').status_code==200
    assert '開放修改「記帳」' in c.post('/api/v1/ledger/accounts',json={'name':'x','kind':'cash'},headers=H).json()['detail']
    who=mcp_server.caller_for_token(bearer(c)[0]['token']);assert who.may('categories') and not who.may('set_category')
    assert switch(['admin']).status_code==422 and switch(['root']).status_code==422 and switch([]).json()['disabled_scopes']==[]
    assert pay().status_code==202
    r=admin.post('/api/v1/auth/users',json={'username':'xia','password':'Correct-horse-9','role':'viewer','disabled_scopes':['research:read']},headers=H)
    assert r.status_code==201 and r.json()['role']=='viewer' and r.json()['disabled_scopes']==['research:read','research:write']
    me=admin.get('/api/v1/auth/me').json()['id'];assert admin.patch('/api/v1/auth/users/'+me,json={'role':'viewer'},headers=H).status_code==422


@real
def test_jobs_hide_modules_a_token_cannot_read(db):
    user=make_user(db,'quin');c=login('quin')
    db.add_all([Job(kind=k,queue='ledger',payload={'user_id':user.id},status='failed') for k in ('ledger_classify','wealth_ask','backtest')]);db.commit()
    _,api=bearer(c,scopes=['research:read'])
    assert [x['kind'] for x in api.get('/api/v1/jobs').json()]==['backtest'] and len(c.get('/api/v1/jobs').json())==3
    ids={x['kind']:x['id'] for x in c.get('/api/v1/jobs').json()}
    assert api.get('/api/v1/jobs/'+ids['ledger_classify']).status_code==404
    assert api.post(f"/api/v1/jobs/{ids['backtest']}/retry").status_code==404  # read-only
    assert c.post(f"/api/v1/jobs/{ids['backtest']}/retry",headers=H).status_code==200


@real
def test_history_backfill_belongs_to_requester_and_is_limited(db,monkeypatch):
    iid=upsert_instrument(db,'2330','台積電','TWSE');other=upsert_instrument(db,'2317','鴻海','TWSE');db.commit()
    a=make_user(db,'rita');make_user(db,'saul');ra,sa=login('rita'),login('saul')
    job=ra.post(f'/api/v1/instruments/{iid}/history',json={},headers=H).json()
    assert job['id'] in [x['id'] for x in ra.get('/api/v1/jobs').json()]
    same=sa.post(f'/api/v1/instruments/{iid}/history',json={},headers=H).json()
    assert same['id']==job['id'] and 'user_id' not in same['payload']
    seen=sa.get('/api/v1/jobs/'+job['id'])
    assert seen.status_code==200 and a.id not in seen.text
    assert sa.post(f"/api/v1/jobs/{job['id']}/cancel",headers=H).status_code==404
    monkeypatch.setattr(quota,'HISTORY_JOBS_PER_DAY',1)
    assert ra.post(f'/api/v1/instruments/{other}/history',json={},headers=H).status_code==429


def provider(db,free=True):
    p=Provider(name='p',kind='ollama' if free else 'openai',model='m',base_url='http://x' if free else 'https://api.openai.com/v1',enabled=True,is_free=free,daily_calls=1000,input_price=0 if free else 1000,output_price=0 if free else 1000)
    db.add(p)
    for aid in ('A9','A10'):db.get(Agent,aid).config={'max_calls':1000,'daily_budget':1000}
    db.commit();return p


def test_ai_calls_are_attributed_and_limited_per_person(db):
    from app.llm import reserve
    p=provider(db);a=make_user(db,'tess');b=make_user(db,'uma')
    quota.save(db,quota.QuotaSettings(member_daily_calls=2,member_classify_calls=1));db.commit()
    with quota.acting_for(a.id):
        reserve(p,'A10',10);reserve(p,'A10',10)
        with pytest.raises(ValueError,match='個人 24 小時'):reserve(p,'A10',10)
        reserve(p,'A9',10)  # classification has its own allowance
        with pytest.raises(ValueError,match='個人 24 小時'):reserve(p,'A9',10)
    with quota.acting_for(b.id):reserve(p,'A10',10)
    reserve(p,'A10',10)  # scheduled system work
    with quota.acting_for('owner'):
        for _ in range(5):reserve(p,'A10',10)
    db.expire_all()
    assert sorted((u or '-') for u in db.scalars(select(Usage.user_id).where(Usage.agent_id=='A10').distinct()))==sorted(['-','owner',a.id,b.id])
    db.get(User,a.id).ai_daily_calls=3;db.commit()
    with quota.acting_for(a.id):reserve(p,'A10',10)


def test_paid_spend_is_capped_per_person(db):
    from app.llm import reserve
    from app.models import Budget
    p=provider(db,free=False);u=make_user(db,'vera')
    db.get(Budget,'global').daily_limit=db.get(Budget,'global').monthly_limit=Decimal(1000)
    db.merge(AppSetting(key='llm',value={'enabled':True,'allow_paid_llm':True}));db.commit()
    with quota.acting_for(u.id):
        with pytest.raises(ValueError,match='費用上限'):reserve(p,'A10',2000)
    db.get(User,u.id).ai_monthly_usd=Decimal(500);db.commit()
    with quota.acting_for(u.id):reserve(p,'A10',2000)


def test_worker_runs_a_job_on_behalf_of_its_user(db,monkeypatch):
    from app import worker
    seen=[]
    monkeypatch.setattr(worker,'handle_job',lambda db,job:(seen.append(quota.acting_user()),{'ok':True})[1])
    db.add_all([Job(kind='rag_ask',queue='ledger',payload={'user_id':'u-1'},priority=1),Job(kind='rag_index',queue='ledger',payload={},priority=2)]);db.commit()
    assert worker.run_one('ledger') and worker.run_one('ledger')
    assert seen==['u-1',None] and quota.acting_user() is None


@real
def test_ask_is_refused_up_front_when_quota_is_used_up(db):
    from app.modules.ledger import settings as ledger_settings
    p=provider(db)
    ledger_settings.save(db,ledger_settings.LedgerSettings(advisor_route={'llm_mode':'local_only','local_provider_id':p.id}));db.commit()
    user=make_user(db,'wade');c=login('wade');admin=login(*OWNER_LOGIN)
    assert admin.put('/api/v1/settings/ai-quota',json={'member_daily_calls':1,'member_classify_calls':5,'member_monthly_usd':'0.5'},headers=H).status_code==200
    assert c.post('/api/v1/wealth/ask',json={'question':'本月花多少'},headers=H).status_code==202
    refused=c.post('/api/v1/market/rag/ask',json={'question':'台積電資本支出'},headers=H)  # one already waiting
    assert refused.status_code==429 and '額度' in refused.json()['detail']
    assert c.get('/api/v1/ai/quota').json()['daily_calls']=={'used':0,'limit':1}
    r=admin.patch('/api/v1/auth/users/'+user.id,json={'ai_daily_calls':10},headers=H)
    assert r.json()['ai_daily_calls']==10 and c.post('/api/v1/market/rag/ask',json={'question':'台積電資本支出'},headers=H).status_code==202
    assert admin.patch('/api/v1/auth/users/'+user.id,json={'ai_daily_calls':None},headers=H).json()['ai_daily_calls'] is None
    assert admin.get('/api/v1/ai/quota').json()['daily_calls']['limit'] is None


@real
def test_mcp_tools_follow_token_scopes(db,monkeypatch):
    from app import mcp_server
    monkeypatch.setattr(mcp_server.mcp,'_session_manager',None)  # a manager runs once per app
    make_user(db,'xena');c=login('xena')
    ledger,_=bearer(c,scopes=['ledger:read']);full,_=bearer(c,scopes=['ledger:write','wealth:read','research:read'])
    with TestClient(mcp_server.http_app(),base_url='http://127.0.0.1') as mcp:
        def call(token,method,params=None):
            r=mcp.post('/mcp',headers={'Authorization':'Bearer '+token['token'],'Accept':'application/json, text/event-stream','Content-Type':'application/json'},json={'jsonrpc':'2.0','id':1,'method':method,'params':params or {}})
            assert r.status_code==200,r.text
            return r.json()['result']
        names=lambda token:{t['name'] for t in call(token,'tools/list')['tools']}
        assert names(ledger)=={k for k,v in mcp_server.TOOL_SCOPES.items() if v==('ledger:read',)}
        assert names(full)==set(mcp_server.TOOL_SCOPES)
        assert not call(ledger,'tools/call',{'name':'categories','arguments':{}}).get('isError')
        for tool,args in (('net_worth',{}),('set_category',{'transaction_id':'x','category':'外食'})):
            denied=call(ledger,'tools/call',{'name':tool,'arguments':args})
            assert denied['isError'] and '權限' in denied['content'][0]['text'],tool
        monkeypatch.setattr(settings(),'mcp_read_only',True)
        assert 'set_category' not in names(full) and call(full,'tools/call',{'name':'set_category','arguments':{'transaction_id':'x','category':'外食'}})['isError']


def test_mcp_scope_table_and_hosts(monkeypatch):
    import asyncio
    from mcp.server.fastmcp import FastMCP
    from app import mcp_server
    registered={t.name for t in asyncio.run(FastMCP.list_tools(mcp_server.mcp))}
    assert registered==set(mcp_server.TOOL_SCOPES)
    monkeypatch.setattr(settings(),'mcp_allowed_hosts','wealth.tail1234.ts.net')
    assert {'127.0.0.1','localhost:*','wealth.tail1234.ts.net','wealth.tail1234.ts.net:*'}<=set(mcp_server.allowed_hosts())


@real
def test_policy_uses_the_routed_path_not_the_host_header(db):
    scope={'type':'http','method':'GET','path':'/api/v1/storage','query_string':b'','scheme':'http','server':('api',8000),'client':('1.1.1.1',1),'headers':[(b'host',b'x/api/v1/auth/status?')]}
    with pytest.raises(Exception) as caught:A.auth(HTTPConnection(scope))
    assert caught.value.status_code==401
