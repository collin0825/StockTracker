"""Schedules while the computer was off, with a made-up clock: what is made up for, what is not, and nothing twice."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date,datetime,timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from app.core import catchup
from app.db import transaction
from app.main import app
from app.models import AppSetting,Job,Report,Schedule,TradingDay
from app.modules.jobs import maintenance,snapshot_all
from app.scheduler import tick_scheduler
from app.workflows import create_outbox,handle_job

TPE=ZoneInfo('Asia/Taipei')
MON=2   # 2026-11-02 is a Monday


def on(day,hour,minute,second=5):return datetime(2026,11,day,hour,minute,second,tzinfo=TPE)


@pytest.fixture(autouse=True)
def only_mine(db):
    """The seeded schedules and the site's own nightly jobs are not what is tested here."""
    for x in db.scalars(select(Schedule)):x.enabled=False
    db.add(AppSetting(key='retention',value={'enabled':False}));db.add(AppSetting(key='history_policy',value={'nightly_enabled':False}));db.commit()


def add(db,clock='05:05',action='quality',**kw):
    row=Schedule(**{'name':'測試排程','time':clock,'timezone':'Asia/Taipei','weekdays':list(range(7)),'action':action,'source_ids':[],'enabled':True,**kw})
    db.add(row);db.commit();return row


def jobs(db,*kinds):
    db.expire_all();return [j for j in db.scalars(select(Job).order_by(Job.created_at)) if not kinds or j.kind in kinds]


def written(db):
    db.expire_all();return [(x['result'],x['reason'],len(x['planned'])) for x in catchup.log(db)]


def settings_for(db,**value):
    row=db.get(AppSetting,'scheduler') or AppSetting(key='scheduler');row.value={'enabled':True,**value};db.add(row);db.commit()


def test_off_for_five_minutes_and_restarted_twice(db):
    add(db);tick_scheduler(on(MON,5,3));assert jobs(db)==[]
    for stamp in (on(MON,5,8),on(MON,5,8,20),on(MON,5,8,35),on(MON,5,30)):tick_scheduler(stamp)
    assert len(jobs(db))==1 and written(db)==[('caught_up','',1)]
    tick_scheduler(on(MON+1,5,5));assert len(jobs(db))==2 and len(written(db))==1   # the next day is on time again


def test_a_slow_minute_is_not_called_late(db):
    add(db);tick_scheduler(on(MON,5,4,50));tick_scheduler(on(MON,5,6,30))
    assert len(jobs(db))==1 and written(db)==[]


def test_two_schedulers_at_the_same_moment(db):
    add(db);add(db,'05:06',name='第二個');tick_scheduler(on(MON,5,0))
    with ThreadPoolExecutor(2) as pool:list(pool.map(tick_scheduler,[on(MON,5,20,1),on(MON,5,20,2)]))
    assert len(jobs(db))==2 and len(written(db))==2


def test_after_midnight_the_day_is_over_unless_hours_are_allowed(db):
    add(db,'23:58');tick_scheduler(on(MON,23,50));tick_scheduler(on(MON+1,0,10));tick_scheduler(on(MON+1,0,11))
    assert jobs(db)==[] and written(db)==[('skipped','超過補跑期限',1)]
    settings_for(db,catch_up=6);tick_scheduler(on(MON+1,23,50));tick_scheduler(on(MON+2,0,10));tick_scheduler(on(MON+2,0,11))
    assert len(jobs(db))==1 and ':2026-11-03:' in jobs(db)[0].dedup_key   # filed under the day it belongs to


def test_three_days_off_run_only_the_latest(db):
    add(db);tick_scheduler(on(MON,5,0));tick_scheduler(on(MON+3,10,0));tick_scheduler(on(MON+3,10,1))
    assert [j.dedup_key.split(':')[1] for j in jobs(db)]==['2026-11-05'] and written(db)==[('caught_up','',1),('skipped','只補最近一次',3)]


def test_switched_off(db):
    settings_for(db,catch_up='off');add(db);tick_scheduler(on(MON,5,0));tick_scheduler(on(MON,5,20))
    assert jobs(db)==[] and written(db)==[('skipped','補跑已關閉',1)]
    tick_scheduler(on(MON+1,5,5));assert len(jobs(db))==1   # on time is not making up


def test_holidays_and_other_weekdays_were_not_missed(db):
    db.add(TradingDay(date=date(2026,11,2),is_open=False,note='休市'));db.commit()
    add(db,trading_days_only=True);add(db,name='週五',weekdays=[4]);tick_scheduler(on(1,22,0));tick_scheduler(on(MON,9,0))
    assert jobs(db)==[] and written(db)==[]


def test_a_single_date_that_passed_is_put_away(db):
    row=add(db,config={'run_date':'2026-11-02'});tick_scheduler(on(MON,5,0));tick_scheduler(on(MON+1,8,0));db.refresh(row)
    assert jobs(db)==[] and row.enabled is False and written(db)==[('skipped','超過補跑期限',1)]


def test_us_close_follows_daylight_saving(db):
    add(db,'05:15',config={'after_us_close':True,'us_close_offset_minutes':15})
    tick_scheduler(datetime(2026,10,30,4,0,tzinfo=TPE));tick_scheduler(datetime(2026,10,30,4,30,tzinfo=TPE))   # 04:15 in summer
    assert len(jobs(db))==1 and '10/30 04:15' in catchup.Due(datetime.fromisoformat(catchup.log(db)[0]['planned'][0]),True).title('x')


def test_new_changed_and_switched_on_schedules_have_missed_nothing(db):
    tick_scheduler(on(MON,4,0));row=add(db);tick_scheduler(on(MON,9,0));assert jobs(db)==[]          # made after its time
    row.time='08:00';db.commit();tick_scheduler(on(MON,9,1));assert jobs(db)==[]                       # moved to an earlier time
    row.enabled=False;db.commit();tick_scheduler(on(MON+1,7,0));row.enabled=True;db.commit()
    tick_scheduler(on(MON+1,9,0));assert jobs(db)==[]                                                 # was off at 08:00
    row.time='09:01';db.commit();tick_scheduler(on(MON+1,9,1));assert len(jobs(db))==1 and written(db)==[]


def test_the_engine_was_switched_off_on_purpose(db,monkeypatch):
    with TestClient(app) as c:
        put=lambda **kw:c.put('/api/v1/settings/scheduler',json=kw)
        assert put(enabled=True).json()['catch_up']=='day';add(db);tick_scheduler(on(MON,5,0))
        put(enabled=False);assert put(enabled=True,catch_up=3).json()['catch_up']==3
        tick_scheduler(on(MON,6,0));assert jobs(db)==[]
        assert put(enabled=True).json()['catch_up']==3 and put(enabled=True,catch_up=2).status_code==422 and put(enabled='x').status_code==422
        tick_scheduler(on(MON+1,7,0));state=c.get('/api/v1/settings/scheduler').json()
        assert len(jobs(db))==1 and state['log'][0]['result']=='caught_up' and state['log'][0]['title']=='測試排程'


def test_a_broken_schedule_does_not_hold_up_the_others(db,monkeypatch):
    from app import scheduler
    real=scheduler.dispatch
    def fails(db,schedule,*a,**kw):
        if schedule.name=='壞掉':raise KeyError('x')
        return real(db,schedule,*a,**kw)
    monkeypatch.setattr(scheduler,'dispatch',fails)
    add(db,'05:01',name='壞掉');add(db);tick_scheduler(on(MON,5,0));tick_scheduler(on(MON,5,20))
    assert len(jobs(db))==1 and ('failed','無法排入工作：KeyError',1) in written(db)


# ---------- reports ----------

@pytest.fixture
def everybody_wants_reports(monkeypatch):
    for place in ('app.scheduler','app.agent_schedule'):monkeypatch.setattr(place+'.recipients',lambda db,kind:[('owner',{}),('friend',{})])


def morning(db,clock='05:05'):
    """The seeded everyday event, without sources."""
    from app.models import WorkflowEvent
    event=db.scalar(select(WorkflowEvent).where(WorkflowEvent.enabled.is_(True)).limit(1));event.source_ids=[];event.agent_ids=['A6','A7']
    return add(db,clock,'event',event_id=event.id,trading_days_only=True)


def test_a_late_morning_report_is_marked_and_sent_soon(db,everybody_wants_reports):
    morning(db);tick_scheduler(on(MON,5,0));tick_scheduler(on(MON,8,50));tick_scheduler(on(MON,8,51))
    mine,friends=jobs(db,'report');sent,=jobs(db,'send_report')
    assert mine.payload['report_label'].endswith('（補跑，原定 11/02 05:05）') and friends.payload['report_label']==mine.payload['report_label'] and friends.payload['send_after']
    assert sent.scheduled_at==on(MON,8,55) and sent.payload['dependencies']==[mine.id]   # five minutes to collect, then at once
    title=handle_job(db,mine) and db.get(Report,mine.id).title
    assert '補跑，原定 11/02 05:05' in title


def test_after_the_close_a_morning_report_stays_on_the_website(db,everybody_wants_reports):
    morning(db);tick_scheduler(on(MON,5,0));tick_scheduler(on(MON,14,0))
    assert jobs(db,'send_report')==[] and [j.payload.get('send_after',False) for j in jobs(db,'report')]==[False,False]


def test_an_evening_report_is_still_sent_in_the_night(db,everybody_wants_reports):
    morning(db,'17:50');tick_scheduler(on(MON,17,0));tick_scheduler(on(MON,22,0))
    assert len(jobs(db,'send_report'))==1


def test_the_old_chain_sends_one_message_each(db,everybody_wants_reports):
    """Report 08:30, message 08:40, second attempt 08:45, all missed: one report, one message per person."""
    early=add(db,'08:15',name='更新')
    for clock,action in (('08:30','report'),('08:40','send_report'),('08:45','send_report')):add(db,clock,action,name=clock+action)
    tick_scheduler(on(MON,8,0));tick_scheduler(on(MON,9,30));tick_scheduler(on(MON,9,31))
    reports=jobs(db,'report');mine=[j for j in reports if not j.payload.get('user_id')];first,=jobs(db,'agent_run')
    assert len(mine)==1 and len(reports)==2 and first.id in mine[0].payload['dependencies'] and mine[0].payload.get('cutoff') is None
    sent,=jobs(db,'send_report');assert sent.payload['from_job']==mine[0].id and '補跑，原定 11/02 08:30' in mine[0].payload['report_label']


def test_a_report_that_was_made_in_time_is_only_sent(db,everybody_wants_reports):
    add(db,'08:40','send_report');tick_scheduler(on(MON,8,0))
    db.add(Report(id='made',user_id='owner',title='x',content='x',cutoff=on(MON,8,30)));db.commit()
    tick_scheduler(on(MON,9,30));sent=[j.payload for j in jobs(db,'send_report')]
    assert sent==[{'report_id':'made'}] and create_outbox(db,db.get(Report,'made')) is create_outbox(db,db.get(Report,'made'))


# ---------- upkeep ----------

def upkeep(stamp):
    with transaction() as db:maintenance(db,stamp)


def test_upkeep_is_made_up_for_the_same_day(db):
    upkeep(on(MON,23,40));upkeep(on(MON,23,55));upkeep(on(MON,23,56))
    assert [j.payload for j in jobs(db,'net_worth_snapshot')]==[{'day':'2026-11-02'}] and written(db)==[('caught_up','',1)]


def test_yesterdays_net_worth_stays_empty(db):
    upkeep(on(MON,23,40));upkeep(on(MON+1,0,20))
    assert jobs(db,'net_worth_snapshot')==[] and written(db)==[('skipped','已經跨日，不能用今天的數字代替',1)]
    from app.modules.wealth.models import NetWorthSnapshot
    assert snapshot_all(db,'2026-11-02')['status']=='skipped' and db.scalar(select(NetWorthSnapshot)) is None   # queued in time, but only worked on now
    assert snapshot_all(db)['snapshots']>=1


def test_one_backup_however_long_it_was_off(db):
    upkeep(on(MON,3,0));upkeep(on(MON+4,2,0));upkeep(on(MON+4,2,1))
    first,=jobs(db,'database_backup');assert first.queue=='backup' and '2026-11-05' in first.dedup_key
    upkeep(on(MON+4,4,0));assert len(jobs(db,'database_backup'))==2


def test_backups_every_week_or_never(db):
    def often(**rule):db.merge(AppSetting(key='backup',value=rule));db.commit()
    often(often='weekly',weekday=2);upkeep(on(MON,3,0))
    for day in range(MON,MON+7):upkeep(on(day,4,0))
    only,=jobs(db,'database_backup');assert '2026-11-04' in only.dedup_key                            # Wednesday
    upkeep(on(MON+12,9,0));assert len(jobs(db,'database_backup'))==2                                   # was off on that Wednesday
    often(often='off');upkeep(on(MON+13,3,0));upkeep(on(MON+16,9,0));assert len(jobs(db,'database_backup'))==2
    often(often='daily');upkeep(on(MON+16,9,1));assert len(jobs(db,'database_backup'))==2              # not made up for while it was off
    upkeep(on(MON+17,4,0));assert len(jobs(db,'database_backup'))==3


def test_another_backup_time_starts_from_now(db):
    upkeep(on(MON,3,0));db.add(AppSetting(key='backup',value={'time':'02:00'}));db.commit()
    upkeep(on(MON,3,1));assert jobs(db,'database_backup')==[]
    upkeep(on(MON+1,2,0));assert len(jobs(db,'database_backup'))==1
