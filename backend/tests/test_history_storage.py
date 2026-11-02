from datetime import timedelta
import httpx
from fastapi.testclient import TestClient
from sqlalchemy import select,func
from app.main import app
from app.db import now
from app.data import aggregate_bars,research,save_bar,upsert_instrument
from app.connectors import sync_source
from app.models import Bar,Fact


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
