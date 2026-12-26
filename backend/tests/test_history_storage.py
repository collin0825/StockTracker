from datetime import timedelta
import httpx
from fastapi.testclient import TestClient
from sqlalchemy import select,func
from app.main import app
from app.db import now
from app.data import aggregate_bars,research,save_bar,upsert_instrument
from app.connectors import save_event,save_fact,sync_source
from app.models import Bar,Fact,Job
from app.strategy_reports import report_section


def test_period_candles_aggregate_ohlcv_without_duplicating_storage():
    bars=[{'date':'2025-12-31','open':10,'high':14,'low':9,'close':12,'volume':100},
          {'date':'2026-01-02','open':12,'high':16,'low':11,'close':15,'volume':200},
          {'date':'2026-01-05','open':15,'high':17,'low':13,'close':14,'volume':300}]
    months=aggregate_bars(bars,'month')
    assert len(months)==2
    assert (months[1]['open'],months[1]['high'],months[1]['low'],months[1]['close'],months[1]['volume'])==(12,17,11,14,500)
    assert months[1]['first_date']=='2026-01-02' and months[1]['last_date']=='2026-01-05'
    weeks=aggregate_bars(bars,'week')
    assert len(weeks)==2 and weeks[0]['volume']==300
    assert [b['date'] for b in aggregate_bars(bars,'year')]==['2025-01-01','2026-01-01']


def test_etf_history_api_and_annual_average(db,monkeypatch):
    iid=upsert_instrument(db,'0050','元大台灣50','TWSE','etf');db.commit()
    with TestClient(app) as client:
        response=client.post('/api/v1/instruments/TWSE:0050/history',json={'months':18})
        assert response.status_code==202
        assert response.json()['payload']['instrument_id']=='TWSE:0050'
        assert response.json()['payload']['months']==18
        assert client.post('/api/v1/instruments/TWSE:0050/history',json={'months':18}).json()['id']==response.json()['id']
        for i in range(245):
            close=100+i
            save_bar(db,iid,(now()-timedelta(days=300-i)).date(),close,close+1,close-1,close,100000,'fixture')
        db.commit()
        daily=client.get('/api/v1/instruments/TWSE:0050/research').json()
        assert daily['indicators']['ma240'][238] is None
        assert daily['indicators']['ma240'][239]==sum(range(100,340))/240
        before=db.scalar(select(func.count()).select_from(Bar))
        monthly=client.get('/api/v1/instruments/TWSE:0050/research?timeframe=month').json()
        assert monthly['coverage']['display_bars']<daily['coverage']['display_bars']
        assert db.scalar(select(func.count()).select_from(Bar))==before
        assert client.get('/api/v1/instruments/TWSE:0050/research?timeframe=invalid').status_code==422


def test_a_stock_comes_with_its_own_news_and_how_much_history_is_on_its_way(db):
    chip=upsert_instrument(db,'2330','台積電','TWSE');other=upsert_instrument(db,'2317','鴻海','TWSE')
    for hours,title,tags in ((5,'台積電法說會釋出展望',[]),(4,'晶圓代工（2330）今天除息',[]),(3,'重大訊息公告',[chip]),(2,'指數站上 23300 點',[]),(1,'鴻海公告十一月營收',[]),(6,'100% 的人看好',[])):save_event(db,'測試',title,'','https://example.com/'+str(hours),now()-timedelta(hours=hours),tags)
    save_event(db,'測試','2330 沒有發布時間的公告','','https://example.com/0')
    month=lambda n,iid,status:Job(kind='source_sync',queue='data',dedup_key=f'history-month:{iid}:{n}',status=status,payload={'instrument_id':iid})
    db.add_all([month(1,chip,'pending'),month(2,chip,'running'),month(3,chip,'succeeded'),month(1,other,'pending'),Job(kind='source_sync',queue='data',dedup_key='prices',status='pending',payload={'instrument_id':chip})]);db.commit()
    with TestClient(app) as client:
        about=client.get(f'/api/v1/instruments/{chip}/research').json();assert about['filling']==2
        assert [x['title'] for x in about['events']]==['2330 沒有發布時間的公告','重大訊息公告','晶圓代工（2330）今天除息','台積電法說會釋出展望'] and all(x['at'] and x['url'] for x in about['events'])   # not the index at 23300 points
        assert [x['title'] for x in client.get(f'/api/v1/instruments/{other}/research').json()['events']]==['鴻海公告十一月營收']
    # A name of one letter, or one with a sign that means something to the database, finds nothing by accident.
    odd=upsert_instrument(db,'9999','%','TWSE');percent=upsert_instrument(db,'9998','%%','TWSE');db.commit()
    with TestClient(app) as client:assert all(client.get(f'/api/v1/instruments/{x}/research').json()['events']==[] for x in (odd,percent))


def test_a_report_says_in_words_whether_there_is_a_night_session(db):
    night=lambda:next(x for x in report_section(db,now(),'owner')[0] if x.startswith('夜盤'))
    assert night()=='夜盤：尚無資料；未到齊時不推估開盤。'
    save_fact(db,'test','night_session',{'date':(now()-timedelta(days=9)).date().isoformat()});db.flush();assert night().startswith('夜盤：資料較舊')


def test_etf_monthly_connector_extends_coverage_and_skips_complete_months(db,monkeypatch):
    iid=upsert_instrument(db,'0050','元大台灣50','TWSE','etf');db.commit()
    calls=[]
    def fetch(source,params):
        calls.append(params['date'])
        month=params['date']
        day=f'{int(month[:4])-1911:03d}/{month[4:6]}/01'
        return httpx.Response(200,json={'stat':'OK','data':[[day,'100,000','0','100','102','99','101']]})
    monkeypatch.setattr('app.connectors.fetch',fetch)
    monkeypatch.setattr('app.connectors.time.sleep',lambda _:None)
    assert sync_source(db,'twse_history',{'codes':['0050'],'months':4})['inserted']==4
    db.commit();calls.clear()
    sync_source(db,'twse_history',{'codes':['0050'],'months':6})
    assert len(calls)==4  # Two previously uncovered months plus latest two refreshes.
    assert db.scalar(select(func.count()).select_from(Fact).where(Fact.dataset=='history_month_coverage'))==6


def test_storage_reports_measurements_and_news_retention(db):
    with TestClient(app) as client:
        result=client.get('/api/v1/storage')
        assert result.status_code==200
        state=result.json()
        assert state['database_bytes']>0 and state['planning_bytes_per_bar']>=1024
        assert state['automatic_deletion_enabled']
        assert any(x['type']=='新聞與公告摘要' and x['retention']=='180 天' for x in state['policies'])
        assert any(x['name']=='daily_bar_versions' for x in state['tables'])
