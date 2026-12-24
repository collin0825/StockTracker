"""Everyone's own Telegram bot, private reports and jobs, and system alerts to administrators."""
from datetime import datetime,timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo
from cryptography.fernet import Fernet
import pytest
from sqlalchemy import select
from app import telegram,worker
from app.agent_schedule import dispatch_event
from app.config import settings
from app.core import alerts
from app.credentials import seal
from app.data import upsert_instrument
from app.db import Session,now
from app.models import AppSetting,Job,Outbox,Report,Schedule,WorkflowEvent
from app.modules.jobs import maintenance,snapshot_all
from app.research_context import set_watch
from app.workflows import create_outbox,send_outbox
from test_auth import H,make_user,signed_in as login

real=pytest.mark.real_auth


@pytest.fixture(autouse=True)
def key(monkeypatch):monkeypatch.setattr(settings(),'credential_encryption_key',Fernet.generate_key().decode())


def bot(db,user_id,chat,**extra):
    token='123456789:'+(chat*30)[:30]
    db.add(AppSetting(key=telegram.key_for(user_id),value={'enabled':True,'chat_id':chat,'encrypted_token':seal(token),**extra}));db.commit();return token


@pytest.fixture
def sent(monkeypatch):
    log=[]
    def fake(token,method,payload=None,photo=None):log.append((token,payload['chat_id'],payload.get('text') or payload.get('caption')));return {'message_id':len(log)}
    monkeypatch.setattr('app.telegram.call',fake);return log


@real
def test_each_person_manages_only_their_own_bot(db,monkeypatch):
    make_user(db,'vera');vera,admin=login('vera'),login('owner','owner-test-passphrase')
    token='987654321:'+'v'*30
    saved=vera.put('/api/v1/me/telegram',json={'enabled':True,'bot_token':token,'chat_id':'42'},headers=H).json()
    assert saved['token_configured'] and saved['chat_id']=='42' and token not in str(saved)
    other=admin.get('/api/v1/me/telegram').json()
    assert not other['token_configured'] and other['chat_id']==''
    assert vera.get('/api/v1/system').json()['telegram_enabled'] and not admin.get('/api/v1/system').json()['telegram_enabled']
    assert vera.get('/api/v1/settings/telegram').status_code in (403,404)


def test_env_bot_belongs_to_the_system_owner_only(db,monkeypatch):
    user=make_user(db,'walt')
    for name,value in (('telegram_bot_token','1234567:'+'e'*30),('telegram_chat_id','7'),('telegram_enabled',True)):monkeypatch.setattr(settings(),name,value)
    assert telegram.configuration(db,'owner')['chat_id']=='7' and telegram.configuration(db,user.id)=={**telegram.configuration(db,user.id),'token':'','chat_id':'','enabled':False}


def test_recipients_respect_role_choice_and_state(db):
    member=make_user(db,'xena');off=make_user(db,'yuri','admin');quiet=make_user(db,'zoe','admin');gone=make_user(db,'abby','admin')
    for uid,extra in (('owner',{}),(member.id,{}),(off.id,{'enabled':False}),(quiet.id,{'system_alerts':False}),(gone.id,{})):bot(db,uid,'5',**extra)
    gone.active=False;db.commit()
    assert [uid for uid,_ in telegram.recipients(db,'system_alerts')]==['owner']
    assert {uid for uid,_ in telegram.recipients(db,'reports')}=={'owner',member.id,quiet.id}
    row=db.get(AppSetting,telegram.key_for('owner'));row.value={**row.value,'encrypted_token':'broken'};db.commit()
    assert {uid for uid,_ in telegram.recipients(db,'reports')}=={member.id,quiet.id}  # one bad token silences only its owner


def test_scheduled_event_sends_everyone_their_own_report(db,sent):
    user=make_user(db,'bela');silent=make_user(db,'cleo')
    mine,theirs=bot(db,'owner','1'),bot(db,user.id,'2')
    for uid,code,name in (('owner','2330','台積電'),(user.id,'2317','鴻海')):set_watch(db,uid,upsert_instrument(db,code,name,'TWSE'),True)
    event=WorkflowEvent(name='盤前',agent_ids=['A6','A7'],source_ids=[],config={'collection_minutes':0,'delivery_minutes':0,'deadline_minutes':50});db.add(event);db.flush()
    schedule=Schedule(name='盤前',event_id=event.id,time='08:00',action='event',source_ids=[],config={});db.add(schedule);db.commit()
    ids=dispatch_event(db,schedule,now());db.commit()
    assert dispatch_event(db,schedule,now()) and len(set(ids))==len(ids);db.commit()  # same occurrence: nothing is queued twice
    kinds=[(j.kind,j.payload.get('user_id')) for j in db.scalars(select(Job))]
    assert sorted(kinds,key=str)==sorted([('report',None),('send_report',None),('report',user.id)],key=str)
    for _ in range(12):
        for queue in ('research','monitor'):worker.run_one(queue)
        db.expire_all()
        for job in db.scalars(select(Job).where(Job.status=='pending')):job.scheduled_at=now()-timedelta(seconds=1)
        db.commit()
    assert {j.status for j in db.scalars(select(Job))}=={'succeeded'}
    own=[t for token,chat,t in sent if token==mine and chat=='1'];hers=[t for token,chat,t in sent if token==theirs and chat=='2']
    assert len(own)+len(hers)==len(sent) and own and hers
    assert '台積電' in ''.join(own) and '鴻海' not in ''.join(own) and '鴻海' in ''.join(hers) and '台積電' not in ''.join(hers)
    assert {r.user_id for r in db.scalars(select(Report))}=={'owner',user.id} and {b.user_id for b in db.scalars(select(Outbox))}=={'owner',user.id}
    assert not db.scalar(select(Report).where(Report.user_id==silent.id))


def test_delivery_never_uses_someone_elses_bot(db,sent):
    user=make_user(db,'dora');bot(db,'owner','1')
    report=Report(user_id=user.id,title='R',content='私人');db.add(report);db.flush();box=create_outbox(db,report);db.commit()
    with pytest.raises(ValueError,match='已關閉'):send_outbox(box.id)
    assert not sent


def test_budget_alerts_go_to_each_persons_own_bot_once(db,sent):
    from decimal import Decimal
    from app.modules.ledger.models import Category,LedgerAccount,LedgerTransaction
    user=make_user(db,'emil')
    for uid,chat in (('owner','1'),(user.id,'2')):
        bot(db,uid,chat)
        account=LedgerAccount(space_id=uid,name='a',kind='cash');cat=db.scalar(select(Category).where(Category.space_id==uid,Category.parent_id.is_not(None),Category.kind=='expense').limit(1))
        cat.monthly_budget=100;cat.name='分類'+chat;db.add(account);db.flush()
        db.add(LedgerTransaction(space_id=uid,account_id=account.id,category_id=cat.id,amount=Decimal(150),direction='expense',occurred_at=now(),merchant_norm='m',status='classified'))
    db.commit()
    evening=datetime.now(ZoneInfo('Asia/Taipei')).replace(hour=21,minute=0)
    maintenance(db,evening);maintenance(db,evening);db.commit()
    assert {j.payload['user_id'] for j in db.scalars(select(Job).where(Job.kind=='budget_alert'))}=={'owner',user.id}
    while worker.run_one('ledger'):pass
    texts={chat:t for _,chat,t in sent if '預算提醒' in t}
    assert len(sent)==2 and '分類1' in texts['1'] and '分類2' in texts['2'] and '分類1' not in texts['2']
    maintenance(db,evening+timedelta(days=1));db.commit()
    while worker.run_one('ledger'):pass
    assert len(sent)==2  # the same threshold is announced once a month


@real
def test_admins_do_not_see_what_other_people_asked(db):
    user=make_user(db,'finn');admin,member=login('owner','owner-test-passphrase'),login('finn')
    job=Job(kind='rag_ask',queue='ledger',status='failed',error='模型逾時',payload={'question':'我的秘密問題','user_id':user.id},result={'answer':'秘密答案'});db.add(job);db.commit()
    for path in ('/jobs','/jobs/'+job.id,'/dashboard'):
        text=admin.get('/api/v1'+path).text;assert '秘密' not in text and '模型逾時' in text,path
    seen=admin.get('/api/v1/jobs/'+job.id).json();assert seen['redacted'] and seen['kind']=='rag_ask'
    assert '秘密' not in admin.post(f'/api/v1/jobs/{job.id}/retry',headers=H).text
    assert '秘密問題' in member.get('/api/v1/jobs/'+job.id).text
    assert snapshot_all(db)=={'snapshots':2}


@real
def test_only_admins_choose_the_model(db):
    make_user(db,'gwen');member=login('gwen')
    body={'prompt':'趨勢多頭','use_llm':True}
    r=member.post('/api/v1/strategy-drafts',json={**body,'route':{'llm_mode':'local_only','local_provider_id':'x'}},headers=H);assert r.status_code==403
    r=member.post('/api/v1/strategy-drafts',json=body,headers=H);assert r.status_code==409 and '系統管理員' in r.json()['detail']
    db.add(AppSetting(key='ledger',value={'advisor_route':{'llm_mode':'local_only','local_provider_id':'x','cloud_provider_id':None}}));db.commit()
    assert member.post('/api/v1/strategy-drafts',json=body,headers=H).status_code==202
    assert member.post('/api/v1/strategy-drafts',json={'prompt':'趨勢多頭'},headers=H).status_code==202


@real
def test_deleting_an_account_removes_bot_reports_and_jobs(db):
    from app.core.auth import delete_user
    user=make_user(db,'hugo');uid=user.id;bot(db,uid,'9')
    db.add_all([Report(user_id=uid,title='R',content='c'),Outbox(user_id=uid,report_id='x',parts=['p']),Job(kind='rag_ask',queue='ledger',payload={'user_id':uid,'question':'q'})]);db.commit()
    delete_user(db,user);db.commit()
    assert not db.get(AppSetting,telegram.key_for(uid))
    for model in (Report,Outbox,Job):assert db.scalar(select(model)) is None

# ---------- system alerts ----------


def alert(name,severity='critical',summary='worker-data 沒有回應'):return {'name':name,'severity':severity,'summary':summary,'since':'2026-12-25T01:00:00Z'}


def test_alert_is_sent_once_and_recovery_follows(db):
    second=make_user(db,'iris','admin');bot(db,'owner','1');bot(db,second.id,'2',system_alert_level='info')
    firing={'a':alert('TargetDown'),'b':alert('Sync','info','來源失敗')};out=[]
    n=alerts.Notifier(fetch=lambda:dict(firing),send=lambda c,t:out.append((c['chat_id'],t)))
    n.step();n.step()
    texts=dict(out);assert len(out)==2 and '嚴重｜worker-data 沒有回應（自 12/25 09:00）' in texts['1'] and '來源失敗' not in texts['1'] and '來源失敗' in texts['2']
    # A restart of the scheduler must not repeat what was already announced.
    n=alerts.Notifier(fetch=lambda:dict(firing),send=lambda c,t:out.append((c['chat_id'],t)));n.step();assert len(out)==2
    firing.clear();n.step();n.step()
    assert len(out)==4 and all('【告警解除】' in t for _,t in out[2:]) and '來源失敗' not in dict(out[2:])['1']
    db.expire_all();state=alerts.status(db);assert state['running'] and state['active']==[] and state['recipients']==2


def test_failed_send_is_retried_without_repeating_for_others(db):
    second=make_user(db,'jack','admin');bot(db,'owner','1');bot(db,second.id,'2');out=[];down={'2'}
    def send(config,text):
        if config['chat_id'] in down:raise ValueError('Telegram：Bot Token 無效')
        out.append(config['chat_id'])
    n=alerts.Notifier(fetch=lambda:{'a':alert('X')},send=send);t=now()
    n.step(t);n.step(t+timedelta(seconds=30));assert out==['1'] and n.last_error
    down.clear();n.step(t+timedelta(seconds=60));assert out==['1']  # still pausing after the failure
    n.step(t+timedelta(minutes=3));assert out==['1','2']


def test_alerts_still_go_out_without_database_or_prometheus(db,monkeypatch):
    bot(db,'owner','1');out=[];state={'up':True}
    def fetch():
        if not state['up']:raise OSError('down')
        return {}
    n=alerts.Notifier(fetch=fetch,send=lambda c,t:out.append(t));n.step()
    monkeypatch.setattr(alerts,'transaction',lambda:(_ for _ in ()).throw(RuntimeError('database down')))
    state['up']=False
    for _ in range(alerts.UNREACHABLE_AFTER-1):n.step()
    assert out==[]
    n.step();n.step();assert len(out)==1 and 'Prometheus 沒有回應' in out[0]
    state['up']=True;n.step();assert len(out)==2 and '【告警解除】' in out[1]


def test_prometheus_payload_and_host_recipients(db,monkeypatch):
    import httpx
    payload={'status':'success','data':{'alerts':[{'state':'pending','labels':{'alertname':'A'}},{'state':'firing','labels':{'alertname':'TargetDown','severity':'critical','service':'api'},'annotations':{'summary':'api 沒有回應'},'activeAt':'2026-12-25T00:00:00.1234Z'}]}}
    client=httpx.Client(transport=httpx.MockTransport(lambda r:httpx.Response(200,json=payload)))
    monkeypatch.setattr(alerts.httpx,'Client',lambda **kw:client);monkeypatch.setattr(settings(),'prometheus_url','http://prometheus:9090')
    found=list(alerts.fetch_firing().values());assert [x['summary'] for x in found]==['api 沒有回應'] and alerts.clock(found[0]['since'])=='12/25 08:00'
    token=bot(db,'owner','1');assert alerts.host_recipients()==[{'token':token,'chat_id':'1'}]
