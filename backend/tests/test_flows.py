"""Institutional flows: the arithmetic, what is refused from the exchanges, and which days are fetched again."""
from datetime import date,datetime,timedelta
from zoneinfo import ZoneInfo
import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func,select
from app.connectors import save_fact,sync_source
from app.data import save_bar,upsert_instrument
from app.main import app
from app.models import Fact,Job
from app.modules.flows import calc,service,sources
from app.modules.flows.models import InstitutionalTrade as T
from app.workflows import enqueue

TZ=ZoneInfo('Asia/Taipei')
DAY=date(2026,12,24)       # a Thursday
API='/api/v1/market/flows'


# ---------- arithmetic ----------

def test_amounts_use_the_close_of_the_day():
    assert calc.values([1000,-2000,0],[10,11,12])==[10000,-22000,0]
    assert calc.values([1000,1000,1000],[10,None,12])==[10000,10000,12000]      # no close that day: the last one before
    assert calc.values([0,1000],[None,12])==[0,12000] and calc.values([1000],[None]) is None   # never guessed


def test_strength_compares_five_days_with_twenty():
    even=calc.summary([10]*20);assert (even['sum5'],even['sum20'],even['avg5'],even['avg20'],even['strength'])==(50,200,10,10,0)
    late=calc.summary([0]*15+[20]*5);assert (late['avg5'],late['avg20'],late['strength'])==(20,5,3.0) and calc.quadrant(late['sum5'],late['strength'])=='buying_more'
    fading=calc.summary([20]*15+[4]*5);assert fading['strength']<0 and calc.quadrant(fading['sum5'],fading['strength'])=='buying_less'
    easing=calc.summary([-20]*15+[-4]*5);assert easing['strength']>0 and calc.quadrant(easing['sum5'],easing['strength'])=='selling_less'
    worse=calc.summary([0]*15+[-20]*5);assert worse['strength']==-3.0 and calc.quadrant(worse['sum5'],worse['strength'])=='selling_more'
    big=calc.summary([0]*15+[20e9]*5);assert big['strength']==late['strength']   # the size of a group does not matter
    none=calc.summary([0]*20);assert none['strength']==0 and calc.quadrant(0,0)=='flat' and [calc.quadrant(1,.05),calc.quadrant(-1,-.05),calc.quadrant(1,.1),calc.quadrant(-1,-.1)]==['buying_on','selling_on','buying_more','selling_more']


def test_streaks():
    assert [calc.streak(x) for x in ([1,2,3],[-1,2,3],[1,-2,-3,-4],[1,2,0],[],[5],[0,-1])]==[3,2,-3,0,0,1,-1]


def test_only_days_in_a_row_count():
    d=lambda n:DAY-timedelta(days=n);week={d(n) for n in range(5)}
    assert calc.unbroken(week,week)==(sorted(week),None)
    assert calc.unbroken(week,week-{d(0)})==([d(4),d(3),d(2),d(1)],None)        # today is not out yet
    assert calc.unbroken(week,week-{d(2)})==([d(1),d(0)],d(2)) and calc.unbroken(week,set())==([],None)


# ---------- the exchanges ----------

def twse(day,*rows):
    fields=['證券代號','證券名稱','外陸資買進股數(不含外資自營商)','外陸資賣出股數(不含外資自營商)','外陸資買賣超股數(不含外資自營商)','外資自營商買進股數','外資自營商賣出股數','外資自營商買賣超股數','投信買進股數','投信賣出股數','投信買賣超股數','自營商買賣超股數',
        '自營商買進股數(自行買賣)','自營商賣出股數(自行買賣)','自營商買賣超股數(自行買賣)','自營商買進股數(避險)','自營商賣出股數(避險)','自營商買賣超股數(避險)','三大法人買賣超股數']
    line=lambda code,f,own,t,d,total=None:[code,'名稱  ','0','0',f'{f:,}','0','0',f'{own:,}','0','0',f'{t:,}',f'{d:,}','0','0','0','0','0','0',f'{f+own+t+d if total is None else total:,}']
    return {'stat':'OK','date':day.strftime('%Y%m%d'),'fields':fields,'data':[line(*r) for r in rows]} if rows else {'stat':'很抱歉，沒有符合條件的資料!','total':0}


def tpex(day,*rows,fields=None):
    line=lambda code,f,t,d,total=None:[code,'名稱',*['0']*8,f'{f:,}','0','0',f'{t:,}',*['0']*8,f'{d:,}',f'{f+t+d if total is None else total:,}']
    return {'stat':'ok','date':day.strftime('%Y%m%d'),'tables':[{'fields':fields or sources.TPEX,'data':[line(*r) for r in rows]},{}]}


@pytest.fixture
def exchange(monkeypatch):
    """What the exchanges answer: {(market, day): rows}; `asked` are the requests."""
    class Fake:
        def __init__(self):self.days={};self.asked=[];self.answer=None
        def __call__(self,source,params=None):
            one=source.id.startswith('twse');day=datetime.strptime(params['date'],'%Y%m%d' if one else '%Y/%m/%d').date();self.asked.append((source.id,day))
            return httpx.Response(200,json=self.answer or (twse if one else tpex)(day,*self.days.get(('TWSE' if one else 'TPEX',day),[])))
    fake=Fake();monkeypatch.setattr('app.connectors.fetch',fake);monkeypatch.setattr(sources,'now',lambda:at(18));monkeypatch.setattr(service,'now',lambda:at(18));return fake


def at(hour,day=DAY):return datetime(day.year,day.month,day.day,hour,tzinfo=TZ)
def fetch(db,market,day):r=sync_source(db,market.lower()+'_institutional_history',{'date':day.isoformat()})['inserted'];db.commit();return r
def kept(db,iid,day=DAY):db.expire_all();x=db.get(T,(iid,day));return x and (x.foreign_net,x.trust_net,x.dealer_net,x.total_net)


def test_one_day_of_each_market(db,exchange):
    exchange.days={('TWSE',DAY):[('2330',-15_452_905,100,3_383_133,5_184_878),('0050',5,0,0,0),('030001',9,0,0,0)],('TPEX',DAY):[('6488',-434_263,-560_338,279_159)]}
    assert fetch(db,'TWSE',DAY)==2 and fetch(db,'TPEX',DAY)==1                 # no warrants
    assert kept(db,'TWSE:2330')==(-15_452_805,3_383_133,5_184_878,-6_884_794) and kept(db,'TPEX:6488')==(-434_263,-560_338,279_159,-715_442)   # foreign with the dealers of foreign brokers
    assert fetch(db,'TWSE',DAY)==0                                            # the same day again: nothing twice
    exchange.days['TWSE',DAY][0]=('2330',-15_000_000,100,3_383_133,5_184_878);assert fetch(db,'TWSE',DAY)==1 and kept(db,'TWSE:2330')[0]==-14_999_900 and db.scalar(select(func.count()).select_from(T))==3   # corrected by the exchange


def test_what_does_not_fit_is_not_stored(db,exchange):
    def refused(market,answer,words,day=DAY):
        exchange.answer=answer
        with pytest.raises(ValueError,match=words):fetch(db,market,day)
        db.rollback();assert not db.scalar(select(func.count()).select_from(T))
    other=DAY-timedelta(days=1)
    refused('TWSE',twse(other,('2330',1,0,1,1)),'日期不符');refused('TPEX',tpex(other,('6488',1,1,1)),'日期不符')
    refused('TWSE',twse(DAY,('2330',1,0,1,1,99),('2317',1,0,1,1,99)),'對不起來');refused('TPEX',tpex(DAY,('6488',1,1,1),fields=['代號','名稱','買進股數']),'欄位')
    refused('TWSE',{'stat':'系統忙碌中'},'未正常回覆');refused('TPEX',{'stat':'error'},'未正常回覆');refused('TWSE',None,'來源沒有',DAY-timedelta(days=30))
    exchange.answer=None;assert fetch(db,'TWSE',DAY)==0 and fetch(db,'TPEX',DAY)==0   # today: not published yet
    with pytest.raises(ValueError,match='指定日期'):sync_source(db,'twse_institutional_history',{})
    with pytest.raises(ValueError,match='未來'):sources.store(db,'TWSE',DAY+timedelta(days=1),{'2330':dict.fromkeys(sources.KEYS,0)},'x')


def test_the_daily_update_fills_the_same_table(db,monkeypatch):
    monkeypatch.setattr(sources,'now',lambda:at(18))
    monkeypatch.setattr('app.connectors.fetch',lambda s,p=None:httpx.Response(200,json=twse(DAY,('2330',5,0,3,1)) if s.id=='twse_institutional' else [{'Date':'1151224','SecuritiesCompanyCode':'6488','ForeignInvestorsIncludeMainlandAreaInvestors-Difference':'-7','SecuritiesInvestmentTrustCompanies-Difference':'2','Dealers-Difference':'1','TotalDifference':'-4'}]))
    sync_source(db,'twse_institutional');sync_source(db,'tpex_institutional');db.commit();assert kept(db,'TWSE:2330')==(5,3,1,9) and kept(db,'TPEX:6488')==(-7,2,1,-4)
    assert db.scalar(select(func.count()).select_from(Fact).where(Fact.dataset=='institutional_flows'))==2   # reports read their versions as before
    monkeypatch.setattr('app.connectors.fetch',lambda s,p=None:httpx.Response(200,json=twse(DAY,('2330',6,0,3,1,999),('2317',6,0,3,1,999))));assert sync_source(db,'twse_institutional')['inserted']==2 and kept(db,'TWSE:2330')==(5,3,1,9)   # wrong for this page, still an update


# ---------- which days ----------

def weekdays(n,last=DAY):
    out=[];d=last
    while len(out)<n:
        if d.weekday()<5:out.append(d)
        d-=timedelta(days=1)
    return out[::-1]


def prices(db,days,codes=(('TWSE','2330',100),('TWSE','2317',50),('TPEX','6488',20))):
    for market,code,close in codes:
        iid=upsert_instrument(db,code,'股票'+code,market)
        for i,d in enumerate(days):save_bar(db,iid,d,close,close+1,close-1,close,1000,'fixture')
    db.commit()


def test_the_plan_asks_for_missing_days_once(db,exchange):
    days=weekdays(62);prices(db,days);service.plan(db);db.query(Job).update({'scheduled_at':at(0)});jobs=service.plan(db);db.commit();db.expire_all();rows=db.scalars(select(Job).where(Job.dedup_key.like('flow-day:%'))).all()
    asked=lambda sid:sorted(j.payload['date'] for j in rows if j.payload['source_id']==sid);assert asked('twse_institutional_history')==[d.isoformat() for d in days[-60:]]==asked('tpex_institutional_history') and len(jobs)==120
    twse_jobs=sorted((j for j in rows if j.payload['source_id'].startswith('twse')),key=lambda j:j.scheduled_at);assert twse_jobs[0].payload['date']==DAY.isoformat() and (twse_jobs[-1].scheduled_at-twse_jobs[0].scheduled_at).total_seconds()>=59*service.SPACING-1   # newest first, slowly
    assert len(service.plan(db))==120 and db.scalar(select(func.count()).select_from(Job).where(Job.dedup_key.like('flow-day:%')))==120
    # Two days arrive; the next evening only what is missing, the new day, and the last one once more.
    for d in days[-60:]:
        if d!=days[-10]:sources.store(db,'TWSE',d,{'2330':{'foreign_net':1,'trust_net':0,'dealer_net':0,'total_net':1}},'x')
    db.query(Job).delete();db.commit();service.plan(db);left=[j.payload['date'] for j in db.scalars(select(Job)) if j.payload['source_id'].startswith('twse')];assert left==[days[-10].isoformat()]


def test_a_holiday_is_asked_for_a_week_and_then_never_again(db,exchange,monkeypatch):
    days=weekdays(12);friday=DAY+timedelta(days=1);prices(db,days)
    for market in ('TWSE','TPEX'):
        for d in days:sources.store(db,market,d,{'2330':dict.fromkeys(sources.KEYS,0)},'x')
    db.commit()
    def planned(when):monkeypatch.setattr(service,'now',lambda:when);db.query(Job).delete();service.plan(db);db.commit();return {j.payload['date'] for j in db.scalars(select(Job))}
    assert planned(at(18))==set() and planned(at(12,friday))=={DAY.isoformat()}   # before the lists are out: only the last day once more
    assert planned(at(18,friday))=={friday.isoformat(),DAY.isoformat()} and friday.isoformat() in planned(at(18,friday+timedelta(days=5)))
    assert friday.isoformat() not in planned(at(18,friday+timedelta(days=8)))


def test_a_failed_day_is_tried_again_on_another_day(db,exchange,monkeypatch):
    prices(db,weekdays(20));service.plan(db);db.commit();job=db.scalar(select(Job).where(Job.payload['date'].astext==weekdays(15)[0].isoformat()).limit(1));job.status='failed';job.attempts=3;job.error='來源忙碌';job.updated_at=at(18);db.commit()
    service.plan(db);db.commit();db.refresh(job);assert job.status=='failed'
    monkeypatch.setattr(service,'now',lambda:at(18,DAY+timedelta(days=1)));service.plan(db);db.commit();db.refresh(job);assert (job.status,job.attempts)==('pending',0)


def test_an_ordinary_update_leaves_the_history_out(db):
    web=TestClient(app);H={'X-Requested-With':'wos'};ids={x['source_id'] for x in web.post('/api/v1/sources/sync-free',headers=H).json()['jobs']};assert 'twse_institutional' in ids and not any(x.endswith('_history') for x in ids)
    assert web.post('/api/v1/sources/twse_institutional_history/sync',headers=H).json()['kind']=='history_plan'


# ---------- the page ----------

def fill(db,days,rows):
    """rows: {iid: (foreign, trust, dealer) of a day, or a function of its position}."""
    for i,d in enumerate(days):
        for market in ('TWSE','TPEX'):
            found={}
            for iid,x in rows.items():
                if iid.startswith(market):f,t,o=x(i) if callable(x) else x;found[iid.split(':')[1]]={'foreign_net':f,'trust_net':t,'dealer_net':o,'total_net':f+t+o}
            sources.store(db,market,d,found or {'9999':dict.fromkeys(sources.KEYS,0)},'fixture')
    db.commit()


def industry(db,**names):
    for iid,name in names.items():save_fact(db,'fixture','company_profile',{'industry_name':name},iid.replace('_',':'))
    db.commit()


def test_too_few_days_draw_nothing(db,exchange):
    web=TestClient(app);empty=web.get(API).json();assert empty['sessions']=={'have':0,'need':20,'missing':20,'ready':False,'first':None,'last':None,'gap':None,'dates':[]} and empty['groups']==[]
    days=weekdays(30);prices(db,days);fill(db,days[-17:],{'TWSE:2330':(1000,1000,0)});few=web.get(API).json()
    assert (few['sessions']['have'],few['sessions']['missing'],few['sessions']['ready'],few['sessions']['gap'])==(17,3,False,days[-18].isoformat()) and few['groups']==[] and few['together']['buy'][0]['code']=='2330' and few['runs']['buy'][0]['days']==17
    fill(db,days[-20:],{'TWSE:2330':(1000,1000,0)});assert web.get(API).json()['sessions']['ready']
    db.query(T).filter(T.date==days[-6]).delete();db.commit();assert web.get(API).json()['sessions']['have']==5   # a hole: only what comes after it


def test_groups_lists_and_what_they_add_up_to(db,exchange):
    days=weekdays(25);prices(db,days);industry(db,TWSE_2330='半導體業',TPEX_6488='半導體業',TWSE_2317='其他電子業')
    fill(db,days,{'TWSE:2330':lambda i:(1000,500,-200) if i>=20 else (-1000,500,0),'TPEX:6488':(0,-100,0),'TWSE:2317':(-2000,-1000,0)})
    web=TestClient(app);seen=web.get(API+'?who=foreign').json();assert seen['sessions']['have']==25 and seen['who_name']=='外資' and seen['stocks']==3
    chips,other=(next(g for g in seen['groups'] if g['name']==n) for n in ('半導體業','其他電子業'))
    assert (chips['sum5'],chips['sum20'],chips['stocks'],chips['quadrant'],chips['id'])==(5*1000*100,(5-15)*1000*100,2,'buying_more','industry:半導體業') and chips['strength']==pytest.approx((100000-(-50000))/100000)   # five days up, twenty down
    assert (other['sum5'],other['quadrant'])==(-5*2000*50,'selling_on') and chips['daily'][-1]==100000 and len(chips['daily'])==20 and [t['code'] for t in chips['top']]==['2330']
    total=web.get(API).json();mine=next(g for g in total['groups'] if g['name']=='半導體業');assert mine['sum5']==5*(1300*100-100*20)
    assert [(x['code'],x['both5'],x['foreign5'],x['trust5']) for x in seen['together']['buy']]==[('2330',5*1500*100,500000,250000)] and [x['code'] for x in seen['together']['sell']]==['2317']
    assert [(x['code'],x['days'],x['amount']) for x in seen['runs']['buy']]==[('2330',5,500000)] and seen['runs']['sell'][0]['days']==20
    assert [x['code'] for x in web.get(API+'?who=trust').json()['runs']['sell']]==['2317','6488'] and web.get(API+'?who=dealer').status_code==422
    assert any('不是投資建議' in x for x in seen['notes']) and any('估算' in x for x in seen['notes'])


def test_a_new_close_or_a_correction_shows_at_once(db,exchange,monkeypatch):
    days=weekdays(20);prices(db,days);fill(db,days,{'TWSE:2330':(1000,0,0)});web=TestClient(app);amount=lambda:web.get(API).json()['groups'][0]['sum5'];assert amount()==500000
    save_bar(db,'TWSE:2330',days[-1],200,201,199,200,1000,'later');db.commit();assert amount()==600000
    monkeypatch.setattr(sources,'now',lambda:at(19));sources.store(db,'TWSE',days[-1],{'2330':{'foreign_net':0,'trust_net':0,'dealer_net':0,'total_net':0}},'fixture');db.commit();assert amount()==400000


def test_stocks_without_a_price_and_etfs_are_left_out(db,exchange):
    days=weekdays(20);prices(db,days);upsert_instrument(db,'0050','元大台灣50','TWSE','etf');upsert_instrument(db,'1234','沒有行情','TWSE');db.commit()
    fill(db,days,{'TWSE:2330':(1000,0,0),'TWSE:0050':(9,9,9),'TWSE:1234':(9,9,9)});seen=TestClient(app).get(API).json();assert seen['stocks']==1 and seen['unpriced']==1


def test_the_flows_of_one_stock(db,exchange):
    days=weekdays(22);prices(db,days);fill(db,days,{'TWSE:2330':lambda i:(1000,-500,i),'TWSE:2317':(1,1,1),'TPEX:6488':(1,1,1)});db.query(T).filter(T.instrument_id=='TWSE:2330',T.date==days[20]).delete();db.commit()
    web=TestClient(app);x=web.get('/api/v1/instruments/TWSE:2330/flows').json();assert len(x['rows'])==20 and x['rows'][0]=={'date':DAY.isoformat(),'close':100.0,'listed':True,'foreign':1000,'trust':-500,'dealer':21,'total':521}
    assert x['rows'][1]=={'date':days[20].isoformat(),'close':100.0,'listed':False,'foreign':0,'trust':0,'dealer':0,'total':0}   # not on the list of that day
    assert x['summary']['foreign']=={'sum5':4000,'sum20':19000,'streak':1} and x['summary']['trust']['streak']==-1 and x['sessions']['have']==22
    upsert_instrument(db,'TAIEX','加權指數','TWSE','index');db.commit();assert web.get('/api/v1/instruments/TWSE:TAIEX/flows').json()['supported'] is False and web.get('/api/v1/instruments/TWSE:9/flows').status_code==422


def test_the_last_close_of_the_market(db):
    web=TestClient(app);index=lambda:web.get('/api/v1/market/index').json();upsert_instrument(db,'TAIEX','加權指數','TWSE','index');db.commit();assert index() is None
    save_bar(db,'TWSE:TAIEX',DAY-timedelta(days=3),20000,20000,20000,20000,1,'t');db.commit();assert index()=={'date':'2026-12-21','close':20000.0,'change':None}
    save_bar(db,'TWSE:TAIEX',DAY,20100,20100,20100,20100,1,'t');db.commit();assert index()=={'date':'2026-12-24','close':20100.0,'change':pytest.approx(.005)}
    save_bar(db,'TWSE:TAIEX',DAY,19900,19900,19900,19900,1,'later');db.commit();assert index()['change']==pytest.approx(-.005)      # a correction


def test_the_nightly_plan_includes_the_flows(db,exchange):
    from app.history import plan_history
    prices(db,weekdays(5));result=plan_history(db);db.commit();assert result['flow_jobs']>0 and enqueue(db,'history_plan',{}).kind=='history_plan'
