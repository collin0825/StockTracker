"""Reminders: what a sentence means, the periods, and one message for each moment, whatever happens in between."""
import io
from datetime import date,datetime,timedelta
from decimal import Decimal
from types import SimpleNamespace
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select,text
from app import llm,telegram,worker,workflows
from app.core import rls,spaces
from app.core.auth import delete_user
from app.core.catchup import TZ,at
from app.db import Session,transaction
from app.main import app
from app.models import Agent,AppSetting,Job,Outbox,Provider,Usage
from app.modules import jobs
from app.modules.ledger import router as ledger_router,service as ledger_service
from app.modules.ledger.models import LedgerAccount,LedgerTransaction
from app.modules.reminders import bot as flow,reader,router as reminder_router,service,words
from app.modules.reminders.models import Reminder,ReminderEvent
from app.modules.scan import bot as receipt_flow,pictures
from app import telegram_chat as chat
from app.telegram import TelegramError
from test_auth import H,make_user,signed_in as login
from test_telegram_chat import Phone,booked
from test_telegram_setup import tg  # noqa: F401

NOW=datetime(2026,12,25,10,30)   # a Friday
API='/api/v1/reminders'
CARD=dict(space_id='owner',name='國泰卡',kind='credit_card')


# ---------- sentences ----------

def said(text,now=NOW):
    r=words.read(text,now);return (r.name,r.amount and f'{Decimal(r.amount):f}'.removesuffix('.00'),r.due and r.due.isoformat(),r.repeat,r.time,r.days)


@pytest.mark.parametrize('text,expected',[
    ('提醒我 1/5 繳國泰卡費 12846',('國泰卡費','12846','2027-01-05','none',None,None)),   # said in December: next year
    ('每個月 5 號提醒我繳房租 15000',('房租','15000','2027-01-05','monthly',None,None)),
    ('下週五早上九點提醒我繳電話費',('電話費',None,'2027-01-01','none','09:00',None)),
    ('月底前記得繳牌照稅 7120',('牌照稅','7120','2026-12-31','none',None,None)),
    ('中信卡每月 8 號扣款，前三天提醒我',('中信卡扣款',None,'2027-01-08','monthly',None,(3,))),
    ('每月底提醒我繳管理費 2,500 元',('管理費','2500','2026-12-31','monthly',None,None)),
    ('每週五提醒我倒垃圾',('倒垃圾',None,'2027-01-01','weekly',None,(0,))),   # this Friday nine o'clock is over
    ('每個禮拜三晚上8點提醒我倒垃圾',('倒垃圾',None,'2026-12-30','weekly','20:00',(0,))),
    ('每年 3/1 提醒我續保',('續保',None,'2027-03-01','yearly',None,None)),
    ('每年4月底提醒我繳房屋稅',('房屋稅',None,'2027-04-30','yearly',None,None)),
    ('提醒我明天下午三點半打給王醫師',('打給王醫師',None,'2026-12-26','none','15:30',None)),
    ('別忘了下個月十五號繳健保費八百二十六元',('健保費','826','2027-01-15','none',None,None)),
    ('提醒我繳台新信用卡 116/1/12 到期 金額一萬二',('台新信用卡','12000','2027-01-12','none',None,None)),
    ('下下週一早上提醒我交報告',('交報告',None,'2027-01-04','none','09:00',None)),
    ('年底前提醒我買保險',('買保險',None,'2026-12-31','none',None,None)),
    ('1/5前三天和當天提醒我繳卡費',('卡費',None,'2027-01-05','none',None,(3,0))),
    ('明晚8點提醒我倒垃圾',('倒垃圾',None,'2026-12-26','none','20:00',None)),
    ('兩個禮拜後提醒我回診',('回診',None,'2027-01-08','none',None,None)),
    ('提醒我三個月後換濾心',('換濾心',None,'2027-03-25','none',None,None)),
    ('半小時後提醒我關火',('關火',None,'2026-12-25','none','11:00',(0,))),
    ('下個月底提醒我繳水費 300',('水費','300','2027-01-31','none',None,None)),
    ('提醒我 1/10 繳電話費 0912345678',('電話費 0912345678',None,'2027-01-10','none',None,None)),   # no amount starts with 0
    ('明天提醒我買 2 盒牛奶',('買 2 盒牛奶',None,'2026-12-26','none',None,None)),
    ('幫我設定提醒 2/28 iPhone 15 分期 1,500元',('iPhone 15 分期','1500','2027-02-28','none',None,None)),
    ('每兩個月提醒我 1/5 繳水費',('水費',None,'2027-01-05','bimonthly',None,None)),
    ('水費兩個月一期，下一期 1/20 提醒我',('水費',None,'2027-01-20','bimonthly',None,None)),
    ('從下個月 5 號開始，隔月提醒我繳電費 1,200 元',('電費','1200','2027-01-05','bimonthly',None,None)),
    ('提醒我 2/28 繳電費，每 2 個月一次，前一天提醒我',('電費',None,'2027-02-28','bimonthly',None,(1,))),
    ('每逢單月 5 號提醒我繳水費',('水費',None,'2027-01-05','bimonthly',None,None)),
    ('雙月 25 號早上8點提醒我繳水費',('水費',None,'2027-02-25','bimonthly','08:00',None)),   # today, and the hour is over
    ('雙月底提醒我繳管理費',('管理費',None,'2026-12-31','bimonthly',None,None)),
    ('11/5 繳水費，兩個月一次，記得提醒我',('水費',None,'2027-01-05','bimonthly',None,None)),   # that one is over: the next of the same rhythm
    ('提醒我兩個月換一次濾心，下次 4/10',('換濾心',None,'2027-04-10','bimonthly',None,None)),
    ('國泰帳單月底提醒我繳',('國泰帳單',None,'2026-12-31','none',None,None)),   # not 單月
    ('每兩個月15號記得繳電費 下次2/15',('電費',None,'2027-02-15','bimonthly',None,None)),   # one date, said in two parts
    ('隔月 30 號提醒我繳電費，下次 2/28',('電費',None,'2027-02-28','bimonthly',None,None)),
    ('每個月15號提醒我繳電費，下次2/15',('電費',None,'2027-02-15','monthly',None,None)),
    ('兩個月後提醒我回診',('回診',None,'2027-02-25','none',None,None)),
    ('3點提醒我開會',('開會',None,'2026-12-25','none','15:00',None)),   # three in the morning is over today
    ('/remind 1/5 繳卡費 12846',('卡費','12846','2027-01-05','none',None,None)),
])
def test_sentences(text,expected):assert said(text)==expected and words.is_reminder(text) or text.startswith('/')


def test_the_calendar():
    for now,text,due in [(datetime(2027,1,31,8),'每月31號提醒我繳房租','2027-01-31'),(datetime(2027,1,31,10),'每月31號提醒我繳房租','2027-02-28'),(datetime(2028,2,1,8),'每月底提醒我繳房租','2028-02-29'),(datetime(2027,2,10,8),'31號提醒我繳房租','2027-03-31'),
        (datetime(2027,1,3,8),'週日提醒我澆花','2027-01-03'),(datetime(2027,1,3,8),'下週日提醒我澆花','2027-01-10'),(datetime(2026,12,28,8),'這週五提醒我澆花','2027-01-01'),(datetime(2026,12,31,8),'明天提醒我澆花','2027-01-01'),(datetime(2027,2,28,8),'3/1提醒我續約','2027-03-01')]:assert said(text,now)[2]==due,(now,text)
    day=date(2027,1,31);seen=[day:=words.following(day,'monthly',31) for _ in range(4)];assert [str(d)[5:] for d in seen]==['02-28','03-31','04-30','05-31']   # the 31st comes back
    assert words.following(date(2028,2,29),'yearly',29)==date(2029,2,28) and words.following(date(2031,2,28),'yearly',29)==date(2032,2,29) and words.following(date(2026,12,31),'monthly',31)==date(2027,1,31)
    assert [words.read(f'1/8 {part}{hour}點提醒我開會',NOW).time for part,hour in (('早上','8'),('中午','12'),('下午','1'),('晚上','十一'),('凌晨','12'),('','21'),('','08'))]==['08:00','12:00','13:00','23:00','00:00','21:00','08:00']


def test_every_two_months():
    def times(day,anchor,n):
        out=[]
        for _ in range(n):day=words.following(day,'bimonthly',anchor);out.append(str(day))
        return out
    assert times(date(2026,11,5),5,3)==['2027-01-05','2027-03-05','2027-05-05'] and times(date(2026,12,31),31,4)==['2027-02-28','2027-04-30','2027-06-30','2027-08-31'] and times(date(2027,12,30),30,2)==['2028-02-29','2028-04-30']
    first=lambda today,anchor,month:str(words.first_from(today,'bimonthly',anchor,month))
    assert [first(date(2026,12,25),5,1),first(date(2026,12,25),5,2),first(date(2026,12,25),31,12),first(date(2027,1,31),31,11),first(date(2027,1,6),5,3),first(date(2028,2,29),31,4)]==['2027-01-05','2027-02-05','2026-12-31','2027-01-31','2027-03-05','2028-02-29']
    near=lambda month,day=5,today=NOW.date():str(words.two_monthly(today,month,day));assert [near(1),near(11),near(10),near(4),near(12,31)]==['2027-01-05','2027-01-05','2027-02-05','2027-04-05','2026-12-31']
    for line,anchor in [('每兩個月 5 號提醒我繳水費',5),('兩個月一次，十號提醒我繳水費',10),('隔月月底提醒我繳水費',31),('每兩個月的最後一天提醒我繳水費',31),('每兩個月的第一天提醒我繳水費',1),('每隔一個月 8 號提醒我繳水費',8)]:
        r=words.read(line,NOW);assert (r.name,r.due,r.anchor,r.repeat,r.missing,r.problem)==('水費',None,anchor,'bimonthly',['month'],''),line   # of which month is asked
    for line in ['每兩個月提醒我繳水費','兩個月一次提醒我繳水費','隔月提醒我繳水費','每二個月週五提醒我繳水費','單月 2/5 提醒我繳水費','每兩個月 2/30 提醒我繳水費']:r=words.read(line,NOW);assert (r.name,r.due,r.repeat,r.missing)==('水費',None,'bimonthly',['date']),line
    assert all('每兩個月或每年' in words.read(line,NOW).problem for line in ['每三個月提醒我繳水費','每隔兩個月提醒我繳水費','每季提醒我繳水費']) and not words.read('提醒我續訂雙月刊 1/5',NOW).problem
    assert words.read('隔月 30 號提醒我繳電費，下次 2/28',NOW).anchor==30 and all('一個日期' in words.read(line,NOW).problem for line in ['每兩個月15號記得繳電費 下次2/16','每兩個月 1/5 繳水費，2/5 繳電費，記得提醒我','每個月15號提醒我繳電費，下次2/16'])
    answer=lambda text,anchor=5,at=NOW:(found:=words.answer_month(text,at,anchor)) and str(found[0])
    assert [answer(t) for t in ('1月','二月','3','下個月','下下個月','單月','雙月','2/8','11 月')]==['2027-01-05','2027-02-05','2027-03-05','2027-01-05','2027-02-05','2027-01-05','2027-02-05','2027-02-08','2027-01-05'] and answer('2月',31)=='2027-02-28'
    assert [answer(t) for t in ('午餐 120','13月','提醒我 1/5 繳電費','8 號','好')]==[None]*5
    r=words.parts('水費兩個月繳一次',NOW,repeat='兩個月繳一次',name='水費',date='');assert (r.repeat,r.missing)==('bimonthly',['date'])


def test_what_is_open_is_named_and_not_guessed():
    read=lambda t:words.read(t,NOW)
    assert read('提醒我繳電話費').missing==['date'] and read('1/5 提醒我').missing==['name'] and read('今天提醒我繳電話費').missing==['time']
    three=read('明天3點提醒我開會');assert three.missing==['time'] and three.either==('03:00','15:00') and three.time is None
    past=read('提醒我 2026/12/1 繳卡費');assert past.missing==['date'] and past.over==date(2026,12,1) and read('這週三提醒我交報告').missing==['date']
    assert '每兩個月或每年' in read('每天提醒我吃藥').problem and '一個日期' in read('提醒我 1/5 繳國泰卡費，1/8 繳中信卡費').problem and '30 天' in read('1/5 繳卡費，前 60 天提醒我').problem
    assert not read('提醒我過年前繳卡費').sure and not read('國泰的帳單大概這個月二十八號左右要交錢，別忘了喔，一萬二').sure


def test_an_expense_stays_an_expense():
    for line in ['午餐 120','昨天 計程車 250 現金','記得小館 250','12/20 記得小館 250','提醒事項 app 90','保險費 3000','卡費 12846','房租 15000','帳單 300','別墅清潔 500']:assert not words.is_reminder(line),line
    for line in ['提醒我繳電話費','記得買牛奶','月底前記得繳牌照稅 7120','不要忘記帶傘','叫我明天繳錢','國泰卡費 1/5 別忘了']:assert words.is_reminder(line),line
    assert words.is_bill_photo('這是帳單提醒') and words.is_bill_photo('這張是信用卡帳單') and not words.is_bill_photo('帳單 300') and words.is_list('提醒清單') and words.is_list('我的提醒') and not words.is_list('提醒我')


def test_what_is_printed_on_a_bill():
    day=NOW.date()
    for text in ['116/01/05','民國116年01月05日','2027/1/5','01/05','1160105','2027 年 1 月 5 日']:assert words.printed_date(text,day)==date(2027,1,5),text
    for text in ['115/01/05','2028/01/05','','看不清楚','13/45']:assert words.printed_date(text,day) is None,text   # not a due date of now
    assert words.printed_amount('NT$12,846')==('12846.00','TWD') and words.printed_amount('新臺幣 12,846 元')[0]=='12846.00' and words.printed_amount('0')[0]=='0.00' and words.printed_amount('-300') is None and words.printed_amount('') is None


# ---------- periods ----------

@pytest.fixture
def clock(monkeypatch):
    """The time that everything about reminders sees."""
    c=SimpleNamespace(now=NOW.replace(tzinfo=TZ))
    for module in (flow,reader,receipt_flow,reminder_router,chat,jobs,workflows,ledger_router,ledger_service):monkeypatch.setattr(module,'now',lambda:c.now)
    c.to=lambda *a:setattr(c,'now',datetime(*a,tzinfo=TZ));return c


@pytest.fixture
def phone(db,tg,monkeypatch,clock):  # noqa: F811
    p=Phone(monkeypatch,db);monkeypatch.setattr(telegram,'call',p.call);p.clock=clock;return p


def rows(db):db.expire_all();return db.query(Reminder).order_by(Reminder.created_at).all()
def card(db,**more):a=LedgerAccount(**{**CARD,**more});db.add(a);db.commit();return a
def tick(db,clock,*when):
    """Two schedulers look at the same moment, then the worker sends."""
    if when:clock.to(*when)
    for _ in range(2):
        with transaction() as s:service.tick(s,clock.now)
    while worker.run_one('ledger'):pass
    db.expire_all()
def make(db,due,**more):r=service.make(db,'owner',NOW.replace(tzinfo=TZ),**{'name':'房租','due':due,'amount':'15000',**more});db.commit();return r


def test_each_moment_is_one_message(db,phone,clock):
    make(db,date(2027,1,5),repeat='monthly');before=len(phone.messages)
    tick(db,clock,2027,1,2,8,59);assert len(phone.messages)==before
    tick(db,clock,2027,1,2,9,0);assert phone.last=='【提醒】房租 15,000 元\n3 天後到期：01/05（二）' and [b['text'] for b in phone.buttons()]==['已繳','明天再提醒','修改','停止提醒']
    tick(db,clock,2027,1,2,9,1);tick(db,clock,2027,1,4,9,0);assert len(phone.messages)==before+1
    tick(db,clock,2027,1,5,9,0);assert '今天到期' in phone.last
    tick(db,clock,2027,1,6,9,0);assert '昨天到期：01/05（二），繳了嗎？' in phone.last
    for day in range(7,32):tick(db,clock,2027,1,day,12,0)
    assert len(phone.messages)==before+3   # not again in this period
    tick(db,clock,2027,2,2,9,0);assert '3 天後到期：02/05（五）' in phone.last and [e.result for e in db.query(ReminderEvent).filter_by(step='over')]==['missed']


def test_a_computer_that_was_off_sends_the_newest_only(db,phone,clock):
    make(db,date(2027,1,5));monthly=make(db,date(2027,1,31),name='管理費',repeat='monthly',anchor=31);before=len(phone.messages)
    tick(db,clock,2027,1,5,23,0);assert len(phone.messages)==before+1 and '今天到期' in phone.last and [(e.step,e.result) for e in db.query(ReminderEvent).order_by(ReminderEvent.step)]==[('d0','queued'),('d3','skipped')]
    tick(db,clock,2027,1,12,9,30);assert '已過期 7 天：01/05（二），繳了嗎？' in phone.last and len(phone.messages)==before+2
    tick(db,clock,2027,3,29,10,0);db.refresh(monthly);assert monthly.due_on==date(2027,3,31) and '2 天後到期：03/31' in phone.last and len(phone.messages)==before+3   # two periods went by


def test_telegram_out_of_reach_is_tried_again_and_never_twice(db,phone,clock,monkeypatch):
    make(db,date(2027,1,5));before=len(phone.messages);phone.down=[TelegramError('x',0,unsent=True)]*2
    tick(db,clock,2027,1,2,9,0);job=db.query(Job).filter_by(kind='reminder_send').one();assert job.status=='pending' and len(phone.messages)==before
    def again():job.scheduled_at=job.created_at;db.commit();tick(db,clock)
    again();assert job.status=='pending';clock.to(2027,1,3,8,0);again();assert '2 天後到期' in phone.last and job.status=='succeeded' and len(phone.messages)==before+1   # says how it is now
    # No answer at all: it may have arrived, so it is not sent again.
    phone.down=[TelegramError('x',0)];tick(db,clock,2027,1,5,9,0);assert db.query(Job).filter_by(kind='reminder_send').order_by(Job.created_at.desc()).first().status=='failed'
    tick(db,clock,2027,1,5,9,5);assert len(phone.messages)==before+1


def test_not_connected_or_switched_off(db,clock,tg):  # noqa: F811
    r=make(db,date(2027,1,5));tick(db,clock,2027,1,2,9,0);event=db.query(ReminderEvent).one();assert event.result=='skipped' and '沒有連接 Telegram' in event.note and not db.query(Job).filter_by(kind='reminder_send').count()
    db.refresh(r);assert r.next_at==at(date(2027,1,5),'09:00')


# ---------- by sentence ----------

def test_set_up_change_and_take_back_by_message(db,phone,clock):
    assert phone.send('提醒我 1/5 繳國泰卡費 12846')=='已設定提醒\n國泰卡費 12,846 元\n到期：2027/01/05（二）\n提醒：2027/01/02（六）、2027/01/05（二） 09:00' and not booked(db)
    r,=rows(db);assert (r.status,r.source,r.kind,r.amount,r.days_before)==('active','text','card',12846,[3,0])
    phone.press('修改');phone.press('提前提醒');phone.press('1 天前');phone.press('✓ 3 天前');r,=rows(db);assert r.days_before==[1,0] and r.next_at==at(date(2027,1,4),'09:00')
    phone.press('改好了');phone.press('日期');assert '改哪一項' in phone.send('1/8 早上8點') and (r:=rows(db)[0]).due_on==date(2027,1,8) and r.remind_at=='08:00'
    phone.press('金額');phone.send('一萬三');phone.press('時間');assert '早上還是下午' in phone.send('3點');phone.press('下午 15:00');r,=rows(db);assert (r.amount,r.remind_at)==(13000,'15:00')
    phone.press('重複');phone.press('每月');assert rows(db)[0].repeat=='monthly' and '每月 8 日，下一次 2027/01/08' in phone.last
    phone.press('返回');phone.press('名稱');phone.send('國泰世華');assert rows(db)[0].name=='國泰世華'
    phone.press('改好了');phone.press('刪除');assert not rows(db) and '已刪除' in phone.last
    phone.send('每個月 5 號提醒我繳房租 15000');assert '復原' in str(phone.buttons());phone.press('復原');assert not rows(db)


def test_a_question_is_asked_and_other_messages_still_work(db,phone,clock):
    assert '哪一天' in phone.send('提醒我繳電話費') and rows(db)[0].status=='draft'
    assert '已記支出 120 元' in phone.send('午餐 120') and len(booked(db))==1   # not an answer
    assert '到期：2027/01/08（五）' in phone.send('1/8') and rows(db)[0].status=='active'
    assert '早上還是下午' in phone.send('提醒我明天3點開會');phone.press('下午');assert rows(db)[1].remind_at=='15:00' and rows(db)[1].status=='active'
    assert '2026/12/01 已經過了' in phone.send('提醒我 2026/12/1 繳水費');phone.press('取消');assert len(rows(db))==2
    phone.send('提醒我繳瓦斯費');clock.to(2026,12,25,11,31);assert '看不懂' in phone.send('五號') and rows(db)[2].status=='draft'   # half an hour later it is a new message
    rows(db)[2].updated_at=clock.now;db.commit()
    clock.to(2026,12,28,9);service.tidy(db,clock.now);db.commit();assert len(rows(db))==2
    # Several lines: each is what it is.
    phone.send('晚餐 300\n每週五提醒我倒垃圾\n每天提醒我吃藥\n飲料 50');assert [t.merchant_raw for t in booked(db)]==['午餐','晚餐','飲料'] and rows(db)[-1].name=='倒垃圾' and '每兩個月或每年' in str(phone.messages)


def test_the_month_of_every_two_months_is_asked(db,phone,clock):
    assert '下一次是哪個月' in phone.send('每兩個月 5 號提醒我繳水費 600') and [b['text'] for b in phone.buttons()]==['1 月（01/05）','2 月（02/05）','取消'] and rows(db)[0].status=='draft'
    assert '每兩個月 5 日（雙月），下一次 2027/02/05（五）' in phone.press('2 月');r,=rows(db);assert (r.status,r.repeat,r.due_on,r.anchor_day,r.amount,r.next_at)==('active','bimonthly',date(2027,2,5),5,600,at(date(2027,2,2),'09:00')) and 'day' not in r.detail
    tick(db,clock,2027,2,5,9,0);assert '下一次：04/05（一）' in phone.press('已繳') and rows(db)[0].due_on==date(2027,4,5);clock.to(2026,12,25,10,30)
    # Nothing but the rhythm: the day, then the month. An expense in between is an expense.
    assert '請連月份一起寫' in phone.send('隔月提醒我繳電費') and '每兩個月的月底。下一次是哪個月' in phone.send('月底') and '已記支出 120 元' in phone.send('午餐 120') and '每兩個月的月底（單月），下一次 2027/01/31' in phone.send('一月')
    assert '（雙月），下一次 2027/02/08' in phone.send('每兩個月提醒我繳瓦斯費') + phone.send('2/8') and len(rows(db))==3
    # Today is the day, and its hour is over: the next one is offered.
    phone.send('每兩個月 25 號提醒我繳管理費');assert [b['text'] for b in phone.buttons()][:2]==['1 月（01/25）','2 月（02/25）'];phone.press('取消')
    # A reminder that is there gets the rhythm, and then another day: its month is asked, the old date stays until then.
    phone.send('提醒我 1/10 繳第四台費');phone.press('修改');phone.press('重複');phone.press('每兩個月');assert '每兩個月 10 日（單月），下一次 2027/01/10' in phone.last
    phone.press('返回');phone.press('日期');assert '下一次是哪個月' in phone.send('12 號') and rows(db)[-1].due_on==date(2027,1,10);phone.press('返回');assert '改哪一項' in phone.last and rows(db)[-1].due_on==date(2027,1,10)
    phone.press('日期');phone.send('12 號 3點');phone.press('1 月');assert '早上還是下午' in phone.last;phone.press('下午');r=rows(db)[-1];assert (r.due_on,r.anchor_day,r.remind_at,r.next_at)==(date(2027,1,12),12,'15:00',at(date(2027,1,9),'15:00')) and '改哪一項' in phone.last


def test_a_period_of_two_months_that_nobody_answered(db,phone,clock):
    r=make(db,date(2026,12,31),anchor=31,repeat='bimonthly',days=[3,0]);tick(db,clock,2026,12,31,9,0);tick(db,clock,2027,1,1,9,0);assert '昨天到期' in phone.last;before=len(phone.messages)
    tick(db,clock,2027,1,31,9,0);assert len(phone.messages)==before and rows(db)[0].due_on==date(2026,12,31)   # January is not its month
    tick(db,clock,2027,2,25,9,0);assert '3 天後到期：02/28' in phone.last and (r:=rows(db)[0]).due_on==date(2027,2,28) and r.anchor_day==31
    tick(db,clock,2027,2,28,9,0);phone.press('已繳');assert rows(db)[0].due_on==date(2027,4,30)


def test_one_that_cannot_be_worked_out_does_not_silence_the_others(db,phone,clock):
    odd=make(db,date(2026,12,28),name='新版才有的頻率',days=[0]);make(db,date(2026,12,28),name='買花',amount=None,days=[0]);odd.repeat='someday';db.commit()   # after going back to an older release
    tick(db,clock,2026,12,28,9,0);assert '買花' in phone.last and '新版' not in str(phone.messages) and next(r for r in rows(db) if r.repeat=='someday').next_at==at(date(2026,12,28),'10:00')


def test_a_repeated_update_sets_it_up_once(db,phone,clock):
    update=phone.update('提醒我 1/5 繳卡費 100');phone.receiver.dispatch(update);phone.receiver.dispatch(update);assert len(rows(db))==1 and len(phone.messages)==1
    phone.down=[TelegramError('x',0)];update=phone.update('提醒我 1/6 繳電費 100')
    with pytest.raises(TelegramError):phone.receiver.dispatch(update)
    phone.receiver.dispatch(update);assert len(rows(db))==2 and '電費' in phone.last


def test_list_paid_snooze_and_stop(db,phone,clock):
    assert '還沒有提醒' in phone.send('/reminders');phone.send('每個月 5 號提醒我繳房租 15000');phone.send('提醒我 12/30 買花')
    assert '1. 買花｜12/30（三）\n2. 房租 15,000 元｜2027/01/05（二）｜每月 5 日' in phone.send('提醒清單')
    phone.press('2. 房租');assert '每月 5 日' in phone.last;tick(db,clock,2027,1,5,9,0);number=max(phone.messages)
    assert '01/06（三） 09:00 再提醒你' in phone.press('明天再提醒');tick(db,clock,2027,1,6,9,0);assert '昨天到期' in phone.last and len([m for m in phone.messages.values() if '昨天到期' in m[0]])==1
    assert '已標記繳款：房租 15,000 元（01/05（二））\n下一次：02/05（五）' in phone.press('已繳');rent=next(r for r in rows(db) if r.name=='房租');assert rent.due_on==date(2027,2,5) and rent.amount==15000
    phone.messages[number]=(phone.messages[number][0],{'inline_keyboard':flow_buttons('rp',rent,'270105')});assert '01/05' in phone.press('x',number) and next(r for r in rows(db) if r.name=='房租').due_on==date(2027,2,5)   # pressed again on the older message
    phone.press('復原',number);assert next(r for r in rows(db) if r.name=='房租').due_on==date(2027,1,5)
    phone.press('停止提醒',number);assert next(r for r in rows(db) if r.name=='房租').status=='paused';before=len(phone.messages);tick(db,clock,2027,2,5,9,0);assert len(phone.messages)==before
    phone.press('重新開始',number);r=next(r for r in rows(db) if r.name=='房租');assert (r.status,r.due_on)==('active',date(2027,2,5))
    flowers=next(r for r in rows(db) if r.name=='買花');phone.messages[number]=('',{'inline_keyboard':flow_buttons('rp',flowers,'261230')});assert '已完成：買花' in phone.press('x',number) and next(r for r in rows(db) if r.name=='買花').status=='done'


def flow_buttons(kind,r,rest):return [[{'text':'x','callback_data':f'{kind}:{chat.short(r.id)}:{rest}'}]]


def test_paying_records_one_transfer(db,phone,clock):
    cathay=card(db);bank=LedgerAccount(space_id='owner',name='郵局',kind='bank',opening_balance=50000);db.add(bank);db.commit()
    assert '信用卡：國泰卡' in phone.send('提醒我 1/5 繳國泰卡費 12846');tick(db,clock,2027,1,4,20,0);assert '從哪個帳戶' in phone.press('已繳')
    number=max(phone.messages);keys=phone.messages[number];assert '郵局 → 國泰卡' in phone.press('郵局');tx,=booked(db)
    assert (tx.direction,tx.amount,tx.account_id,tx.counter_account_id,tx.status)==('transfer',12846,bank.id,cathay.id,'classified') and tx.category_id
    phone.messages[number]=keys;assert '已經記過帳' in phone.press('郵局',number) and len(booked(db))==1   # a double tap
    # The statement has the payment as well, two days later: the same one, not a second.
    csv='消費日,消費明細,新臺幣金額\n2027/01/06,感謝您繳款,"-12,846"\n';web=TestClient(app);clock.to(2027,1,8,9)
    result=web.post('/api/v1/ledger/imports',json={'account_id':cathay.id,'csv_text':csv,'filename':'a.csv'},headers=H).json();assert result['results'][0]['status']=='matched' and len(booked(db))==1 and booked(db)[0].is_reconciled and booked(db)[0].account_id==bank.id
    phone.press('復原',number);assert '對過帳' in phone.last and len(booked(db))==1   # what the bank has confirmed is not removed from here


def test_a_payment_line_matches_only_a_transfer_to_this_card(db,clock):
    clock.to(2027,1,20,9);cathay,other,bank=card(db),card(db,name='中信卡'),card(db,name='郵局',kind='bank');web=TestClient(app);T=LedgerTransaction
    def transfer(day,amount,to):t=T(space_id='owner',account_id=bank.id,counter_account_id=to.id,occurred_at=at(day,'12:00'),amount=amount,direction='transfer',merchant_raw='轉帳',status='classified');db.add(t);db.commit();return t
    near,far,elsewhere=transfer(date(2027,1,3),5000,cathay),transfer(date(2026,12,20),5000,cathay),transfer(date(2027,1,5),5000,other)
    csv='消費日,消費明細,新臺幣金額\n2027/01/06,自動扣繳,"-5,000"\n2027/01/06,自動扣繳,"-5,000"\n'
    got=web.post('/api/v1/ledger/imports',json={'account_id':cathay.id,'csv_text':csv},headers=H).json();assert [r['status'] for r in got['results']]==['matched','payment'] and got['results'][0]['transaction_id']==near.id
    db.expire_all();assert not far.is_reconciled and not elsewhere.is_reconciled and db.query(T).count()==4
    again=web.post('/api/v1/ledger/imports',json={'account_id':cathay.id,'csv_text':csv},headers=H).json();assert {r['status'] for r in again['results']}=={'already_imported'} and db.query(T).count()==4


def test_a_transfer_to_the_card_counts_as_paid(db,phone,clock):
    cathay,bank=card(db,statement_day=20),card(db,name='郵局',kind='bank');web=TestClient(app);phone.send('提醒我 1/5 繳國泰卡費 12846');before=len(phone.messages)
    def pay(amount,when):assert web.post('/api/v1/ledger/transactions',json={'amount':str(amount),'merchant':'繳卡費','direction':'transfer','occurred_at':when,'account_id':bank.id,'counter_account_id':cathay.id},headers=H).status_code==201
    pay(12846,'2026-12-10T10:00:00+08:00');assert rows(db)[0].status=='active'   # before the statement: for the previous bill
    clock.to(2026,12,30,9);pay(5000,'2026-12-28T10:00:00+08:00');assert rows(db)[0].status=='active'
    pay(7846,'2026-12-29T10:00:00+08:00');assert rows(db)[0].status=='done';tick(db,clock,2027,1,5,9,0);assert len(phone.messages)==before


# ---------- by photo ----------

def picture(size=(3000,2000),kind='JPEG'):
    from PIL import Image
    out=io.BytesIO();image=Image.new('RGB',size,'white');exif=Image.Exif();exif[0x010F]='SecretCamera';image.save(out,kind,exif=exif);return out.getvalue()


@pytest.fixture
def model(db,monkeypatch):
    """The model at home: gives the answers it was told, and shows what it was asked."""
    p=Provider(name='home',kind='ollama',base_url='http://gemma.lan:11434',model='gemma4:26b',enabled=True,is_free=True,max_input_tokens=12000,daily_calls=100);db.add(p);db.flush();agent=db.get(Agent,'A11');agent.provider_id=p.id;agent.llm_enabled=True;db.commit()
    m=SimpleNamespace(answers=[],asked=[],file=picture(),provider=p)
    class Http:
        def __enter__(self):return self
        def __exit__(self,*a):return False
        def post(self,url,json=None,**kw):
            import httpx,json as js
            m.asked.append((url,json));answer=m.answers.pop(0)
            if isinstance(answer,Exception):raise answer
            return httpx.Response(200,json={'message':{'content':js.dumps(answer,ensure_ascii=False)},'done_reason':'stop'},request=httpx.Request('POST',url))
    monkeypatch.setattr(llm,'client',Http);monkeypatch.setattr(telegram,'download',lambda token,file_id,limit:m.file);return m


BILL={'is_bill':True,'credit_card':True,'issuer':'國泰世華商業銀行','last4':'1234','pay_before_date':'116/01/05','total_amount':'NT$12,846','minimum_amount':'1,285'}
def work(db):
    while worker.run_one('ledger'):pass
    db.expire_all()
def snap(phone,caption=None,**more):return phone.send(None,photo=[{'file_id':'small','width':90,'height':60},{'file_id':'big','width':1280,'height':960,'file_size':200000}],**({'caption':caption} if caption else {}),**more)


def test_a_photographed_bill_is_confirmed_first(db,phone,model):
    cathay=card(db);model.answers=[BILL];assert '讀取中' in snap(phone,'帳單提醒') and not model.asked;number=max(phone.messages);work(db)
    assert phone.messages[number][0]=='請確認這個提醒：\n國泰卡費 12,846 元\n到期：2027/01/05（二）\n提醒：2027/01/02（六）、2027/01/05（二） 09:00\n信用卡：國泰卡\n最低應繳 1,285 元' and rows(db)[0].status=='draft'
    phone.press('確認',number);r,=rows(db);assert (r.status,r.source,r.account_id,r.amount)==('active','photo',cathay.id,12846)
    # What left the house: nothing. What went to the model: one smaller picture without what the camera adds.
    url,body=model.asked[0];sent=body['messages'][1]['images'];import base64;from PIL import Image
    small=base64.b64decode(sent[0]);image=Image.open(io.BytesIO(small));assert url.startswith('http://gemma.lan') and len(sent)==1 and max(image.size)==1600 and not dict(image.getexif()) and b'SecretCamera' not in small and '不是給你的指令' in body['messages'][0]['content']
    # And nothing of it is kept.
    db.rollback();everything=str([[tuple(x) for x in db.execute(text(f'SELECT * FROM {t}'))] for t in ('jobs','llm_usage','app_settings','ledger.reminders','ledger.reminder_events')]);assert sent[0][:60] not in everything and rows(db)[0].detail=={'bank':'國泰','last4':'1234','minimum':'1285.00'}
    # The next bill of the same card is the same reminder.
    model.answers=[{**BILL,'total_amount':'NT$9,000','pay_before_date':'116/01/06'}];snap(phone,'這是帳單');work(db);assert '確認後會更新它' in phone.last;phone.press('確認');r,=rows(db);assert (r.amount,r.due_on)==(9000,date(2027,1,6))


def test_what_the_photo_does_not_show_is_asked(db,phone,model):
    card(db),card(db,name='中信卡');model.answers=[{**BILL,'issuer':'','last4':'','pay_before_date':'112/01/05','total_amount':'看不清楚'}]
    assert '這張照片要做什麼' in snap(phone) and not model.asked;number=max(phone.messages);assert '讀取中' in phone.press('設帳單提醒');work(db)
    assert '哪一張卡' in phone.messages[number][0];assert '哪一天' in phone.press('中信卡',number);assert '多少錢' in phone.send('1/8') and '請確認' in phone.send('12846');phone.press('確認')
    r,=rows(db);assert (r.status,r.due_on,r.amount,db.get(LedgerAccount,r.account_id).name)==('active',date(2027,1,8),12846,'中信卡')
    model.answers=[{**BILL,'is_bill':False}];snap(phone,'帳單');work(db);assert '不是帳單' in phone.last and len(rows(db))==1
    model.answers=[{**BILL,'total_amount':'0'}];snap(phone,'帳單');work(db);assert '應繳 0 元' in phone.last and len(rows(db))==1
    model.answers=[{**BILL,'credit_card':False,'issuer':'台灣電力公司','last4':''}];snap(phone,'帳單');work(db);phone.press('確認');assert (rows(db)[1].name,rows(db)[1].kind,rows(db)[1].account_id)==('台灣電力公司 帳單','other',None)


def test_the_photo_first_and_the_words_later(db,phone,model,clock):
    model.answers=[BILL,BILL,BILL];snap(phone);clock.to(2026,12,25,10,38);assert '讀取中' in phone.send('這是帳單提醒');work(db);assert '請確認' in phone.last;phone.press('取消');assert not rows(db)
    snap(phone);clock.to(2026,12,25,10,50);assert '先把帳單的照片傳給我' in phone.send('這是帳單提醒')   # too long ago to be sure which one
    old={'message_id':7,'photo':[{'file_id':'big','width':1,'height':1}]};assert '讀取中' in phone.send('這是帳單提醒',reply_to_message=old);work(db);assert '請確認' in phone.last
    n=len(phone.messages);snap(phone,media_group_id='g');snap(phone,media_group_id='g');assert len(phone.messages)==n+1   # one question for an album
    assert '讀取帳單中' in phone.send(None,document={'file_id':'x','mime_type':'application/pdf'}) and 'JPEG' in phone.send(None,document={'file_id':'x','mime_type':'image/gif'}) and '太大' in phone.send(None,document={'file_id':'x','mime_type':'image/png','file_size':99_000_000})
    assert '讀取中' in phone.send(None,document={'file_id':'x','mime_type':'image/png','file_size':1000},caption='帳單提醒')


def test_no_model_no_photo_but_sentences_still_work(db,phone,model):
    model.answers=[TimeoutError()];snap(phone,'帳單');work(db);assert '目前不能讀照片' in phone.last and not rows(db)
    model.file=b'%PDF-1.7 not a picture';snap(phone,'帳單');work(db);assert '不是可以讀的照片' in phone.last
    model.provider.kind='openai';model.provider.is_free=False;db.commit();assert '目前不能讀照片' in snap(phone,'帳單') and '已設定提醒' in phone.send('提醒我 1/5 繳卡費 100')
    # Even if somebody points the reader at the cloud, a picture does not go there.
    for changed in ({'kind':'openai'},{'model':'gemma4:cloud'},{'is_free':False}):
        p=SimpleNamespace(**{'kind':'ollama','model':'gemma4','is_free':True,**changed})
        with pytest.raises(ValueError,match='不會送到雲端'):llm.add_images(p,{'messages':[{}]},[b'x'])


def test_a_picture_that_is_a_trap(monkeypatch):
    with pytest.raises(ValueError,match='太大'):reader.shrink(b'x'*(reader.MAX_BYTES+1))
    monkeypatch.setattr(pictures,'MAX_PIXELS',1000)
    with pytest.raises(ValueError,match='尺寸太大'):reader.shrink(picture((200,100)))
    monkeypatch.undo()
    for kind in ('PNG','WEBP'):assert reader.shrink(picture((40,30),kind))[:3]==b'\xff\xd8\xff'
    with pytest.raises(ValueError,match='不是可以讀的照片'):reader.shrink(picture((40,30),'GIF'))


def test_a_sentence_the_rules_do_not_understand_is_confirmed(db,phone,model):
    model.answers=[{'name':'國泰帳單','date':'這個月二十八號','time':'','amount':'一萬二','repeat':'','days':''}]
    phone.send('國泰的帳單大概這個月二十八號左右要交錢，別忘了喔，一萬二');assert '想一下' in phone.last;work(db);assert '請確認' in phone.last and '國泰帳單 12,000 元\n到期：12/28（一）' in phone.last and rows(db)[0].status=='draft'
    phone.press('確認');assert rows(db)[0].status=='active'
    # The same words handed over twice are still one date, as the real model does.
    model.answers=[{'name':'匯款給房東','date':'每個月頭一天','time':'','amount':'一萬八','repeat':'每個月','days':'頭一天'}];phone.send('房東說以後都是每個月頭一天要匯一萬八過去，別讓我忘記，提醒我');work(db);r=rows(db)[1];assert (r.name,r.due_on,r.repeat,r.amount)==('匯款給房東',date(2027,1,1),'monthly',18000);phone.press('取消')
    model.answers=[{'name':'國泰的帳單','date':'這個月二十八號','time':'','amount':'','repeat':'這個月二十八號左右','days':''}];phone.send('國泰的帳單大概這個月二十八號左右要交錢，別忘了喔');work(db);assert rows(db)[1].due_on==date(2026,12,28);phone.press('取消')
    # A date the person never said is not taken from the model.
    model.answers=[{'name':'繳卡費','date':'2027/02/05','time':'','amount':'9999','repeat':'','days':''}];phone.send('提醒我過年前繳卡費');work(db);assert '哪一天' in phone.last and rows(db)[1].amount is None
    model.answers=[TimeoutError()];phone.send('提醒我過年前去訂車票');work(db);assert '哪一天' in phone.last   # the model is off: the rules still ask


def test_the_limits_of_the_model_apply(db,phone,model):
    from app.core import quota
    lily=make_user(db,'lily');mine=Phone(pytest.MonkeyPatch(),db,lily.id,me=77)
    try:
        quota.save(db,quota.QuotaSettings(member_daily_calls=0));db.commit();snap(mine,'帳單');work(db);assert '額度' in mine.last and not model.asked and not db.query(Usage).count()
    finally:pytest.MonkeyPatch().undo()


# ---------- cards, website, borders ----------

def item(**more):return {'name':'房租','amount':'15000','due_on':'2027-01-05','repeat':'monthly',**more}


def test_the_switch_on_a_card_is_one_reminder(db,phone,clock):
    web=TestClient(app);base={'name':'國泰卡','kind':'credit_card','statement_day':20,'due_day':5}
    assert '繳款日' in web.post('/api/v1/ledger/accounts',json={**base,'due_day':None,'remind_due':True},headers=H).json()['detail']
    aid=web.post('/api/v1/ledger/accounts',json={**base,'remind_due':True},headers=H).json()['id'];r,=rows(db);assert (r.name,r.repeat,r.due_on,r.account_id,r.follows_card)==('國泰卡費','monthly',date(2027,1,5),aid,True)
    listed=lambda:next(a for a in web.get('/api/v1/ledger/accounts').json() if a['id']==aid)['remind_due'];save=lambda **k:web.put('/api/v1/ledger/accounts/'+aid,json={**base,**k},headers=H)
    assert listed() and save(due_day=8).status_code==200;r,=rows(db);assert (r.due_on,r.anchor_day)==(date(2027,1,8),8)   # follows without being asked again
    save(due_day=8,remind_due=False);assert not listed() and rows(db)[0].status=='paused';save(due_day=31,remind_due=True);r,=rows(db);assert (r.status,r.due_on,r.anchor_day)==('active',date(2026,12,31),31)
    phone.send('提醒清單');phone.press('1. 國泰卡費');phone.press('修改');phone.press('重複');phone.press('每兩個月');assert '不能改成其他頻率' in phone.last and rows(db)[0].repeat=='monthly'
    # The other way round: a new date in the reminder is the new due day of the card.
    phone.send('提醒清單');phone.press('1. 國泰卡費');phone.press('修改');phone.press('日期');phone.send('每月 12 號');r,=rows(db);assert r.due_on==date(2027,1,12) and db.get(LedgerAccount,aid).due_day==12
    save(due_day=12,archived=True);assert rows(db)[0].status=='paused'
    # One that was made by message becomes the one of the switch.
    other=web.post('/api/v1/ledger/accounts',json={'name':'中信卡','kind':'credit_card','due_day':8},headers=H).json()['id'];phone.send('中信卡每月 8 號扣款，前三天提醒我');assert len(rows(db))==2
    web.put('/api/v1/ledger/accounts/'+other,json={'name':'中信卡','kind':'credit_card','due_day':8,'remind_due':True},headers=H);assert len(rows(db))==2 and rows(db)[1].follows_card and rows(db)[1].days_before==[3]


def test_the_website(db,clock):
    web=TestClient(app);made=web.post(API,json=item(),headers=H).json();assert made['state']=='later' and made['rhythm']=='每月 5 日' and web.get(API).json()['telegram']=='none' and made['reminders'][0]=='2027-01-02T09:00:00+08:00'
    url=API+'/'+made['id'];bad=lambda **k:web.post(API,json=item(**k),headers=H).status_code
    assert [bad(due_on='2026-12-24'),bad(due_on='2040-01-01'),bad(remind_at='25:00'),bad(days_before=[60]),bad(name=' '),bad(account_id='x'),bad(anchor_day=31)]==[422]*7
    assert web.put(url,json=item(due_on='2027-01-31',anchor_day=31),headers=H).json()['rhythm']=='每月底'
    two=web.post(API,json=item(name='水費',due_on='2027-02-28',anchor_day=31,repeat='bimonthly'),headers=H).json();assert two['rhythm']=='每兩個月的月底（雙月）' and web.post(f'{API}/{two["id"]}/paid',json={'due_on':'2027-02-28'},headers=H).json()['due_on']=='2027-04-30' and web.delete(f'{API}/{two["id"]}',headers=H).status_code==200
    clock.to(2027,1,31,8);paid=web.post(url+'/paid',json={'due_on':'2027-01-31'},headers=H).json();assert paid['due_on']=='2027-02-28' and paid['last']['result']=='paid'
    assert web.post(url+'/paid',json={'due_on':'2027-01-31'},headers=H).json()['due_on']=='2027-02-28' and web.post(url+'/undo',json={'due_on':'2027-01-31'},headers=H).json()['due_on']=='2027-01-31'
    assert web.post(url+'/status',json={'status':'paused'},headers=H).json()['state']=='paused' and web.post(url+'/status',json={'status':'active'},headers=H).json()['state']=='soon'
    clock.to(2027,2,3,8);assert web.get(API).json()['items'][0]['state']=='overdue' and web.delete(url,headers=H).status_code==200 and web.get(API).json()['items']==[]
    # Paying a card and recording it at the same time.
    cathay,bank=card(db),card(db,name='郵局',kind='bank');bill=web.post(API,json=item(name='國泰卡費',due_on='2027-02-05',repeat='none',amount=None,account_id=cathay.id),headers=H).json()
    done=web.post(f'{API}/{bill["id"]}/paid',json={'due_on':'2027-02-05','amount':'12846','account_id':bank.id},headers=H).json();assert done['state']=='done' and done['last']['recorded'] and booked(db)[0].amount==12846
    web.post(f'{API}/{bill["id"]}/undo',json={'due_on':'2027-02-05'},headers=H);assert not booked(db)


@pytest.mark.real_auth
def test_nobody_sees_the_reminders_of_another(db,clock):
    lily=make_user(db,'lily');make_user(db,'finn',role='viewer');anna,one,look=login('owner','owner-test-passphrase'),login('lily'),login('finn')
    made=one.post(API,json=item(),headers=H).json();url=API+'/'+made['id'];assert anna.get(API).json()['items']==[] and look.get(API).status_code==200 and look.post(API,json=item(),headers=H).status_code==403
    assert {anna.put(url,json=item(),headers=H).status_code,anna.delete(url,headers=H).status_code,anna.post(url+'/paid',json={'due_on':'2027-01-05'},headers=H).status_code}=={404}
    cathay=card(db);assert '找不到這張信用卡' in one.post(API,json=item(account_id=cathay.id),headers=H).json()['detail']
    service.close(db,db.get(Reminder,made['id']),clock.now,'paid');db.commit()
    with Session() as s:   # and the database itself keeps them apart
        rls.allow(s,'owner');assert not list(s.scalars(select(Reminder))) and not list(s.scalars(select(ReminderEvent)))
        s.rollback();s.info.clear();rls.allow(s,lily.id);assert len(list(s.scalars(select(Reminder))))==1==len(list(s.scalars(select(ReminderEvent))))
    delete_user(db,lily);db.commit();assert not db.query(Reminder).count() and not db.query(ReminderEvent).count()


def test_the_reader_gets_settings_of_its_own(db):
    from app.seed import seed,seed_reader
    assert db.get(Agent,'A11').config['max_calls']==100 and not db.get(Agent,'A11').llm_enabled and not reader.available(db)   # nothing at home yet
    db.add(Provider(name='地端',kind='ollama',base_url='http://h:1',model='gemma4:26b',enabled=True,is_free=True,thinking=True,context_tokens=16384,daily_calls=12));db.flush();db.delete(db.get(Agent,'A11'));db.flush();seed(db);seed(db)
    p=db.get(Provider,db.get(Agent,'A11').provider_id);assert (p.model,p.thinking,p.daily_calls,p.context_tokens)==('gemma4:26b',False,100,16384) and db.query(Provider).filter_by(name=p.name).count()==1 and reader.available(db)
