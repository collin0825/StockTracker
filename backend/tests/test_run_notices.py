"""What the alert bot says about the flows that start by themselves: once, to those who want it, and nothing about stocks."""
from datetime import timedelta
import pytest
from sqlalchemy import select
from app import run_notices as N
from app.agent_schedule import dispatch_event
from app.core import alerts,catchup
from app.core.catchup import Due
from app.core.metrics import DatabaseCollector
from app.credentials import seal
from app.db import now
from app.models import Agent,AppSetting,Event,Job,Schedule,TradingDay,WorkflowEvent
from app.scheduler import tick_scheduler
from app.telegram_setup import ALERTS
from test_auth import H,make_user,signed_in as login
from test_catchup import MON,on,settings_for
from test_research_runs import NEWS,home,people,start,work   # noqa: F401  (fixtures)

SOON=timedelta(minutes=1)


class Phone:
    """The notifier with a phone that writes down what arrives: [(chat, text)]."""
    def __init__(self):self.got=[];self.broken=False;self.of=N.Notifier(self.take)
    def take(self,config,text):
        if self.broken:raise ValueError('Telegram：連不上')
        self.got.append((config['chat_id'],text))
    def after(self,stamp=None):self.got.clear();self.of.step(stamp or now()+SOON);return [t for _,t in self.got]


def connect(db,**choice):
    """The alert bot, with every named administrator connected to it."""
    row=db.get(AppSetting,ALERTS);value={'encrypted_token':seal('987654321:'+'b'*30),'username':'alert_bot','bot_id':9,'people':{uid:{'chat_id':'chat-'+uid,'name':uid,'level':'warning','runs':runs} for uid,runs in choice.items()}}
    if row:row.value=value
    else:db.add(AppSetting(key=ALERTS,value=value))
    db.commit()


@pytest.fixture
def phone(db,people,monkeypatch):
    monkeypatch.setattr('app.worker.send_outbox',lambda oid:{'status':'sent','parts':1});connect(db,owner='all');p=Phone();assert p.after(now()-SOON)==[];return p


def scheduled(db,late=False,flow='event-preopen',**kw):
    stamp=now();jobs=start(db,flow,manual=False,stamp=stamp,due=Due(stamp-timedelta(hours=3) if late else stamp,late),**kw);return jobs


def finish(db):
    for queue in ('research','monitor'):work(db,queue=queue)


def test_a_run_that_went_well_is_told_once(db,home,phone):
    scheduled(db);assert phone.after()==[];finish(db);text,=phone.after();lines=text.split('\n')
    assert lines[0]=='【排程成功】盤前研究' and lines[1].startswith('預定 ') and '開始，花了' in lines[1] and lines[2:]==['AI：有使用','報告：已送出給 2 人'] and phone.got[0][0]=='chat-owner'
    assert phone.after()==[] and Phone().after()==[]   # nor after a restart


def test_by_hand_or_without_a_report_nothing_is_told(db,home,phone):
    start(db);finish(db);flow=db.get(WorkflowEvent,'event-postclose');flow.agent_ids=['A3','A4'];db.commit();scheduled(db,flow='event-postclose');finish(db);assert phone.after()==[]


def test_without_ai_it_says_why_but_not_what_the_model_wrote(db,home,phone):
    home.report={**NEWS,'summary':'台積電是第一名，上漲 25%'};scheduled(db);finish(db);text,=phone.after()
    assert text.startswith('【排程完成，但有缺】盤前研究') and 'AI：有使用，但「綜合研判」寫的內容沒有通過檢查，沒有採用；報告改用程式整理的內容' in text and '報告：已送出給 2 人' in text
    assert '原因：「綜合研判」寫的內容沒有通過檢查（自己寫了數字、用了排名詞「第一名」）' in text
    assert not any(x in text for x in ('台積電','25%','晶圓','Second'))


def test_all_rejected_timeout_unreachable_retry_trim_and_send_wait_notices(db,home,phone):
    import httpx
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from app.research_runs import jobs_of,run_view,source_names
    TZ=ZoneInfo('Asia/Taipei')
    # 1) Both AI steps answered but rejected -> says 有執行 + lists BOTH steps + ranking word 「最高」
    home.digest={**NEWS,'summary':'外資買超最高'};home.report={**NEWS,'summary':'台積電上漲 3.5%'}
    jobs=scheduled(db);finish(db);text,=phone.after()
    assert 'AI：有執行，但「事件整理」「綜合研判」寫的內容沒有通過檢查，沒有採用；報告改用程式整理的內容' in text
    assert '「事件整理」寫的內容沒有通過檢查（用了排名詞「最高」）' in text
    assert '「綜合研判」寫的內容沒有通過檢查（自己寫了數字）' in text
    assert '3.5%' not in text and '台積電' not in text and '沒有使用' not in text
    # 2) Wait time before scheduled delivery is separated from work duration
    rid=jobs[0].payload['run_id'];run_jobs=jobs_of(db,rid)[rid]
    view=run_view(db,rid,run_jobs,'',now(),source_names(db))
    t0=datetime(2026,12,27,8,0,tzinfo=TZ);t1=datetime(2026,12,27,8,7,tzinfo=TZ);t2=datetime(2026,12,27,8,25,tzinfo=TZ)
    view['planned_at']=t0.isoformat();view['started_at']=t0.isoformat();view['ended_at']=t2.isoformat()
    for s in view['steps']:
        if s['kind']=='send':s['ended_at']=t2.isoformat()
        elif s.get('ended_at'):s['ended_at']=t1.isoformat()
    _,_,timed_text=N.result_of(view,run_jobs,source_names(db))
    assert '08:07 整理完成（花了 7 分鐘），08:25 依設定的時間寄出' in timed_text and '25 分鐘' not in timed_text and '26 分鐘' not in timed_text
    # 3) Timeout and connection error say 逾時 / 連不上模型 (not 沒有使用)
    home.digest=httpx.ReadTimeout('slow');home.report=httpx.ConnectError('down')
    scheduled(db,flow='event-postclose');finish(db);t_err,=phone.after()
    assert 'AI：「事件整理」逾時，「綜合研判」連不上模型；報告改用程式整理的內容' in t_err and '沒有使用' not in t_err
    assert '「事件整理」模型回應逾時' in t_err and '「綜合研判」連不上模型' in t_err
    # 4) Second-try pass and trimmed pass count as success with a brief note on the AI line
    step_view={'name':'休市日整理','trigger':'schedule','planned_at':t0.isoformat(),'started_at':t0.isoformat(),'ended_at':t1.isoformat(),'state':'ok','steps':[
        {'id':'digest','name':'事件整理','kind':'ai','ai':True,'state':'ok','notes':[],'ended_at':t1.isoformat(),'attempts':[{'status':'failed','check':'invalid_claims'},{'status':'ok'}],'again':'自己寫了數字或排名：「最高」'},
        {'id':'report','name':'綜合研判','kind':'ai','ai':True,'state':'ok','notes':[],'ended_at':t1.isoformat(),'attempts':[{'status':'failed','check':'invalid_claims'},{'status':'ok','trimmed':['總結 1 句']}],'again':'自己寫了數字或排名：「3.5%」','trimmed':['總結 1 句']},
        {'id':'send','name':'寄出','kind':'send','ai':False,'state':'ok','notes':[],'ended_at':t2.isoformat()},
    ]}
    fake_jobs=[Job(kind='event_digest',status='succeeded',payload={'step':'digest'},result={'mode':'llm'}),Job(kind='report',status='succeeded',payload={'step':'report'},result={'status':'ai_reviewed'}),Job(kind='send_report',status='succeeded',payload={'step':'send'},result={'status':'sent'})]
    lvl,_,ok_text=N.result_of(step_view,fake_jobs,{})
    assert lvl=='ok' and ok_text.startswith('【排程成功】休市日整理') and '「事件整理」第二次通過' in ok_text and '「綜合研判」第二次拿掉部分內容後採用' in ok_text


def test_ai_that_is_off_is_no_trouble_and_no_claim(db,home,phone):
    for x in db.scalars(select(WorkflowEvent)):x.config={**x.config,'agent_routes':{}}
    db.commit();scheduled(db);finish(db);text,=phone.after();assert text.startswith('【排程成功】') and 'AI：沒有使用，「事件整理」、「綜合研判」的 AI 沒有開啟，報告改用程式整理的內容\n報告：已送出給 2 人' in text and '原因' not in text


def test_nothing_to_read_is_not_the_same_as_switched_off(db,home,phone):
    db.query(Event).delete();db.commit();scheduled(db);finish(db);text,=phone.after();assert 'AI 沒有開啟' not in text and '事件整理' not in text


def test_sources_that_failed_are_counted(db,home,phone):
    jobs=scheduled(db);run=jobs[0].payload['run_id'];report=next(j for j in jobs if j.kind=='report' and not j.payload.get('user_id'))
    for i,(status,error) in enumerate((('succeeded',''),('succeeded',''),('failed','2330 的回應格式不對'),('pending','來源限額'))):db.add(Job(kind='source_sync',queue='data',status=status,error=error,payload={'run_id':run,'step':'us','source_id':'fred' if i==2 else f's{i}'},created_at=now(),updated_at=now(),scheduled_at=now()+timedelta(hours=2)))
    db.commit();finish(db);text,=phone.after();assert text.startswith('【排程完成，但有缺】') and '資料來源：2 個更新了，1 個失敗（FRED' in text and '1 個稍後才能再下載' in text and '2330' not in text and '原因' not in text and report


def test_a_source_that_has_to_wait_is_no_trouble(db,home,phone):
    run=scheduled(db)[0].payload['run_id']
    for status in ('succeeded','pending'):db.add(Job(kind='source_sync',queue='data',status=status,error='來源限額' if status=='pending' else '',payload={'run_id':run,'step':'us','source_id':'x'},created_at=now(),updated_at=now(),scheduled_at=now()+timedelta(hours=2)))
    db.commit();finish(db);text,=phone.after();assert text.startswith('【排程成功】') and '1 個更新了，1 個稍後才能再下載' in text


def test_a_message_that_did_not_go_out_is_a_failure(db,home,phone,monkeypatch):
    def broken(oid):raise ValueError('Telegram 交付未確認；保留狀態待核對')
    monkeypatch.setattr('app.worker.send_outbox',broken);scheduled(db);finish(db);text,=phone.after();assert text.startswith('【排程失敗】盤前研究') and '報告：沒有送出' in text and 'Telegram 交付未確認' in text


def test_one_of_two_messages(db,home,phone,monkeypatch):
    seen=[]
    def once(oid):
        seen.append(oid)
        if len(seen)>1:raise ValueError('Telegram：Bot 無法存取這個對話')
        return {'status':'sent'}
    monkeypatch.setattr('app.worker.send_outbox',once);connect(db);p=Phone();p.after(now()-SOON);scheduled(db);finish(db)
    text,=p.after();assert text.startswith('【排程完成，但有缺】') and '1 人已送出，1 人沒有送出' in text and p.got[0][0]=='123'   # a message was lost: the own bot says so too


def test_made_up_for_and_quiet(db,home,phone):
    scheduled(db,late=True,quiet=True);finish(db);text,=phone.after();assert text.startswith('【排程補跑成功】盤前研究') and '補跑，花了' in text and '報告：補跑時已經收盤，只留在網站' in text
    connect(db,owner='problems');scheduled(db,late=True,flow='event-postclose');finish(db);assert phone.after()[0].startswith('【排程補跑成功】')   # not at its time: that is no quiet success


def test_a_run_that_never_ends(db,home,phone):
    last=max(j.deadline_at for j in scheduled(db) if j.deadline_at);assert phone.after(last+timedelta(minutes=29))==[];text,=phone.after(last+timedelta(minutes=31));assert text.startswith('【排程失敗】') and 'AI：還沒有做完\n報告：沒有送出\n原因：過了最後期限還沒有做完，停在「' in text
    finish(db);assert phone.after(last+timedelta(minutes=35))==[]


# ---------- who hears it ----------

@pytest.mark.parametrize('choice,ok,gaps,failed',[('all',1,1,1),('problems',0,1,1),('none',0,0,0),(None,0,0,1)])
def test_what_everybody_wants(choice,ok,gaps,failed):
    config={'runs':choice} if choice else {}
    assert [N.wants(config,{'level':l,'always':l=='failed'}) for l in ('ok','gaps','failed')]==[bool(x) for x in (ok,gaps,failed)]


def test_the_own_bot_hears_of_failures_only(db,home,phone,monkeypatch):
    zoe=make_user(db,'zoe','admin');connect(db,**{zoe.id:'all'});scheduled(db);finish(db);phone.after();assert [c for c,_ in phone.got]==['chat-'+zoe.id]   # the owner is not connected
    def broken(oid):raise ValueError('x')
    monkeypatch.setattr('app.worker.send_outbox',broken);scheduled(db,flow='event-postclose');finish(db);phone.after();assert sorted(c for c,_ in phone.got)==['123','chat-'+zoe.id]


def test_a_failed_delivery_is_tried_again_for_this_person_only(db,home,phone):
    scheduled(db);finish(db);phone.broken=True;assert phone.after()==[];phone.broken=False
    assert phone.after(now()+SOON*2)==[] and len(phone.after(now()+SOON*4))==1 and phone.after(now()+SOON*5)==[]
    connect(db,owner='none');scheduled(db);finish(db);assert phone.after()==[] and db.get(AppSetting,N.KEY,populate_existing=True).value['waiting']==[]


def test_no_second_message_about_the_same_failure(db,home,phone,monkeypatch):
    def broken(oid):raise ValueError('x')
    monkeypatch.setattr('app.worker.send_outbox',broken);scheduled(db);finish(db);db.add(Job(kind='budget_alert',queue='ledger',status='failed',payload={},updated_at=now()));db.commit()
    recent=next(m for m in DatabaseCollector().collect() if m.name=='jobs_failed_recent');assert {(s.labels['kind'],s.labels['scheduled']):s.value for s in recent.samples}=={('send_report','true'):2,('budget_alert',''):1}
    alert=lambda **kw:{'severity':'warning',**kw};assert not alerts.wants({'runs':'all'},alert(scheduled=True)) and not alerts.wants({},alert(scheduled=True)) and alerts.wants({'runs':'none'},alert(scheduled=True)) and alerts.wants({'runs':'all'},alert())


@pytest.mark.real_auth
def test_the_choice_of_an_administrator(db,people):
    connect(db,owner='all');admin=login('owner','owner-test-passphrase');url='/api/v1/system/telegram';me=lambda:admin.get(url).json()['alerts']['me'];assert me()['runs']=='all'
    assert admin.put(url+'/alerts/me',json={'runs':'problems'},headers=H).status_code==200 and (me()['runs'],me()['level'])==('problems','warning') and admin.put(url+'/alerts/me',json={'level':'info'},headers=H).status_code==200 and (me()['runs'],me()['level'])==('problems','info')
    assert admin.put(url+'/alerts/me',json={'runs':'some'},headers=H).status_code==422


# ---------- what did not begin ----------

@pytest.fixture
def plan(db,phone):
    """One schedule of the flow at 05:05, on trading days, and a clock of its own."""
    for x in db.scalars(select(Schedule)):x.enabled=False
    db.add(AppSetting(key='retention',value={'enabled':False}));db.add(AppSetting(key='history_policy',value={'nightly_enabled':False}));settings_for(db)
    row=Schedule(name='盤前研究',event_id='event-preopen',time='05:05',timezone='Asia/Taipei',weekdays=[0,1,2,3,4],trading_days_only=True,action='event',source_ids=[],enabled=True,config={});db.add(row);db.commit();db.get(AppSetting,N.KEY).value={'since':on(MON,0,0).isoformat()};db.commit()
    phone.after(on(MON,5,0));return row


def looks(phone,day,hour,minute,n):
    """`n` looks, half a minute apart; everything that was said."""
    return [t for i in range(n) for t in phone.after(on(day,hour,minute)+timedelta(seconds=30*i))]


def test_a_start_that_does_not_come_is_noticed(db,phone,plan):
    assert looks(phone,MON,5,7,N.NOT_BEGUN-1)==[];text,=looks(phone,MON,5,15,4)
    assert text.startswith('【排程沒有執行】盤前研究\n預定 11/02 05:05\n原因：過了預定時間還沒有開始') and looks(phone,MON,6,0,40)==[]


def test_a_start_at_its_time_or_made_up_for_is_not_missed(db,phone,plan):
    tick_scheduler(on(MON,5,0));tick_scheduler(on(MON,5,5));assert looks(phone,MON,5,7,30)==[]
    assert looks(phone,MON+1,9,0,3)==[];tick_scheduler(on(MON+1,9,2));assert looks(phone,MON+1,9,3,30)==[]   # the computer was asleep


def test_days_without_trading_and_a_pause_are_quiet(db,phone,plan):
    db.add(TradingDay(date=on(MON,5,5).date(),is_open=False,note='休市') if hasattr(TradingDay,'note') else TradingDay(date=on(MON,5,5).date(),is_open=False));db.commit();assert looks(phone,MON,5,7,30)==[]
    settings_for(db,enabled=False);assert looks(phone,MON+1,5,7,30)==[];settings_for(db,since=on(MON+1,12,0).isoformat());assert looks(phone,MON+1,12,0,30)==[]
    db.get(WorkflowEvent,'event-preopen').enabled=False;db.commit();assert looks(phone,MON+2,5,7,30)==[]


def test_what_was_given_up_is_told_with_the_reason(db,phone,plan):
    settings_for(db,catch_up='off');tick_scheduler(on(MON,5,0));tick_scheduler(on(MON+2,9,0));text,=phone.after(on(MON+2,9,1));assert text=='【排程沒有執行】盤前研究\n預定 11/02 05:05、11/03 05:05、11/04 05:05\n原因：補跑已關閉' and looks(phone,MON+2,9,2,30)==[]
    catchup_note=lambda title:catchup.note(db,title,[on(MON+2,10,0)],'failed','無法排入工作：KeyError',on(MON+2,10,0));catchup_note('歷史行情補抓');db.commit();assert phone.after(on(MON+2,10,1))==[]


def test_nothing_from_before_and_a_new_time_starts_from_now(db,phone,plan):
    plan.time='04:00';db.commit();assert looks(phone,MON,5,30,40)==[]
    db.delete(db.get(AppSetting,N.KEY));db.commit();assert Phone().after(on(MON+1,8,0))==[]


def test_roles_that_are_closed_leave_nothing_to_start(db,phone,plan):
    """The scheduler was there, but no job came of it: that is a report nobody gets."""
    for a in db.scalars(select(Agent)):a.enabled=False
    db.commit();assert dispatch_event(db,plan,on(MON,5,5),due=Due(on(MON,5,5),False))==[];tick_scheduler(on(MON,5,0));tick_scheduler(on(MON,5,5));assert '還沒有開始' in looks(phone,MON,5,7,30)[0]
