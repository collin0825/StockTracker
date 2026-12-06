"""Strategy invariants: immutable versions, no stale signals or future financials."""
from datetime import date,datetime,timedelta,timezone
from types import SimpleNamespace
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select,func
from app.main import app
from app.models import Strategy,StrategyVersion,Instrument,Bar,Fact,ScreeningRun,StrategySignal,SignalOutcome,TradingDay,Provider,Job
from app.data import upsert_instrument,save_bar
from app.strategy_schema import StrategySpec,StrategyInput,FactorRule,DraftRequest
from app.strategy_engine import evaluate,check_rule,risk_card
from app.strategy_service import save_strategy,run_screen,completed_session,context_for,persist_screen,sessions_after,TZ
from app.strategy_performance import update_outcomes,strategy_backtest,scorecard
from app.strategy_api import rules_draft,create_draft
from app.db import now


def days_before(day,n):
    result=[]
    while len(result)<n:
        if day.weekday()<5:result.append(day)
        day-=timedelta(days=1)
    return list(reversed(result))


def bars_for(day=None,n=130):
    days=days_before(day or date(2026,6,30),n)
    return [{'date':str(day),'open':100+i,'high':102+i,'low':99+i,'close':101+i,'volume':1000000} for i,day in enumerate(days)]


def one_rule(**kwargs):return StrategySpec(factors=[{'factor':'trend','threshold':1,'weight':100}],**kwargs)


def install_bars(db,iid,day,n=130):
    rows=bars_for(day,n)
    for b in rows:save_bar(db,iid,date.fromisoformat(b['date']),b['open'],b['high'],b['low'],b['close'],b['volume'],'fixture')
    db.flush();return rows


def test_strategy_schema_blocks_code_duplicate_and_invalid_weights():
    with pytest.raises(ValueError):StrategySpec(factors=[{'factor':'__import__','weight':100}])
    with pytest.raises(ValueError):StrategySpec(factors=[{'factor':'trend','weight':30}])
    with pytest.raises(ValueError):StrategySpec(factors=[{'factor':'trend','weight':50},{'factor':'trend','weight':50}])
    with pytest.raises(ValueError):FactorRule(factor='volume_ratio',threshold=float('nan'))
    with pytest.raises(ValueError):StrategySpec(universe='industry',factors=[{'factor':'trend'}])


def test_factor_scores_explain_missing_without_inflating_weights():
    spec=StrategySpec(mode='any',factors=[{'factor':'trend','threshold':1,'weight':60},{'factor':'eps','op':'gt','threshold':0,'weight':40,'required':False}])
    r=evaluate(bars_for(),spec)
    assert r['matched'] and r['score']==60 and r['coverage_pct']==60
    spec.factors[1].required=True
    r=evaluate(bars_for(),spec)
    assert not r['matched'] and r['status']=='insufficient'
    assert sum(c['contribution'] for c in r['checks'])==r['score']
    spec.mode='all';spec.factors[1].required=False
    assert not evaluate(bars_for(),spec)['matched']


def test_volume_ratio_excludes_signal_day_and_risk_is_bounded():
    bars=bars_for();bars[-1]['volume']=3000000
    spec=StrategySpec(factors=[{'factor':'volume_ratio','threshold':1.5,'weight':100}])
    r=evaluate(bars,spec)
    assert r['values']['volume_ratio']==3
    risk=risk_card(bars[-1]['close'],spec,r['values'])
    assert risk['max_quantity']*bars[-1]['close']<=spec.capital*spec.max_position_pct/100


def test_versioned_strategy_api_preserves_original_snapshot(db):
    with TestClient(app) as c:
        rows=c.get('/api/v1/strategies').json();assert len(rows)==4
        old=next(x for x in rows if x['id']=='trend')
        data={k:old[k] for k in ['name','description','enabled','spec']};data['expected_version']=1;data['spec']['fast']=15
        changed=c.put('/api/v1/strategies/trend',json=data);assert changed.status_code==200 and changed.json()['version']==2
        assert c.put('/api/v1/strategies/trend',json=data).status_code==422
        versions=c.get('/api/v1/strategies/trend/versions').json()
        assert len(versions)==2 and versions[-1]['snapshot']['spec']['fast']==20


def test_freshness_and_historical_holes_exclude_results(db):
    day=completed_session(db)
    fresh=upsert_instrument(db,'1101','fixture','TWSE');stale=upsert_instrument(db,'1102','old','TWSE');gap=upsert_instrument(db,'1103','gap','TWSE')
    install_bars(db,fresh,day);install_bars(db,stale,days_before(day,2)[0]);rows=install_bars(db,gap,day)
    db.query(Bar).filter(Bar.instrument_id==gap,Bar.date==date.fromisoformat(rows[-4]['date'])).delete();db.flush()
    snapshot={'id':'trend','version':1,'spec':one_rule().model_dump(mode='json')}
    result=run_screen(db,snapshot,day);by={r['instrument']['id']:r for r in result['rows']}
    assert by[fresh]['matched'] and by[stale]['status']=='excluded' and by[gap]['status']=='excluded'
    assert all(r['date']==str(day) for r in result['rows'] if r['matched'])


def test_financials_first_seen_after_signal_date_cannot_leak(db):
    day=date(2026,6,30);cutoff=datetime(2026,7,1,tzinfo=timezone.utc)
    future=SimpleNamespace(ingested_at=cutoff,payload={'eps':9},dataset='fundamentals',source='fixture')
    current=SimpleNamespace(ingested_at=cutoff-timedelta(days=2),payload={'營業收入-去年同月增減(%)':0},dataset='monthly_revenue',source='fixture')
    fund,chip,provenance,_=context_for([future,current],'TWSE',day,lambda d:d.weekday()<5)
    assert 'eps' not in fund and fund['revenue_yoy']==0
    assert chip['foreign5'] is None


def test_old_manual_replay_does_not_create_retroactive_forward_signals(db):
    day=date(2026,6,30);iid=upsert_instrument(db,'1101','fixture','TWSE');install_bars(db,iid,day)
    strategy=db.get(Strategy,'trend');strategy.spec=one_rule().model_dump(mode='json');db.flush()
    job=SimpleNamespace(id=str(uuid4()),payload={'strategy_snapshot':{'id':strategy.id,'version':strategy.version,'spec':strategy.spec},'as_of':str(day)})
    r=persist_screen(db,job)
    assert db.get(ScreeningRun,r['run_id']).result['summary']['matched']==1
    assert db.scalar(select(func.count()).select_from(StrategySignal))==0
    assert persist_screen(db,job)['run_id']==r['run_id']


def test_outcomes_wait_for_exact_entry_session_and_immutable_completed_results(db):
    signal_day=date(2026,6,1);iid=upsert_instrument(db,'1101','fixture','TWSE');sessions=sessions_after(db,signal_day,20)
    signal=StrategySignal(strategy_id='trend',version=1,instrument_id=iid,signal_date=signal_day,snapshot={});db.add(signal);db.flush()
    for i,day in enumerate(sessions[1:]):save_bar(db,iid,day,100+i,103+i,99+i,102+i,100000,'fixture')
    db.flush();update_outcomes(db)
    rows=list(db.scalars(select(SignalOutcome)));assert len(rows)==3 and all(r.status=='pending' for r in rows)
    save_bar(db,iid,sessions[0],100,103,99,102,100000,'fixture');db.flush();update_outcomes(db)
    rows=list(db.scalars(select(SignalOutcome)));assert all(r.status=='evaluated' for r in rows)
    assert rows[0].result['entry_date']==str(sessions[0])
    before=rows[0].result.copy();save_bar(db,iid,sessions[0],500,503,499,502,100000,'revision');db.flush();update_outcomes(db)
    assert rows[0].result==before
    group=scorecard(db)['groups'][0];assert group['win_rate'] is None and group['sample_status']=='insufficient'


def test_rules_draft_is_disabled_and_validation_rejects_bad_risk():
    draft=rules_draft('只看自選股放量突破，停損5%，停利12%，持有10日')
    assert not draft['enabled'] and draft['spec']['stop_pct']==5 and draft['spec']['universe']=='watchlist'
    with pytest.raises(ValueError):rules_draft('趨勢停損999%')


def test_strategy_backtest_uses_saved_rules_costs_and_time_split(db):
    iid=upsert_instrument(db,'1101','fixture','TWSE');install_bars(db,iid,date(2026,6,30),200)
    snapshot={'id':'trend','version':1,'spec':one_rule(lot_size=1).model_dump(mode='json')}
    job=SimpleNamespace(id=str(uuid4()),payload={'strategy_snapshot':snapshot,'request':{'instrument_id':iid,'allow_unverified_events':True}})
    result=strategy_backtest(db,job);row=db.get(__import__('app.models',fromlist=['Backtest']).Backtest,result['backtest_id'])
    assert row.result['metrics']['costs']>0 and row.params['strategy_version']==1
    assert row.params['allocation']==.125 and row.params['initial_cash']==1000000
    assert row.result['validation']['parameters_frozen']
    assert row.data_snapshot['strategy']==snapshot
    assert all(f['signal_date']<f['date'] for f in row.result['fills'])


def test_draft_generation_uses_provider_adapter_schema_and_caps(db,monkeypatch):
    from app.llm import analyze,build_request
    from app.config import settings
    import httpx,json
    p=Provider(name='draft fixture',kind='ollama',base_url='http://127.0.0.1:11434',model='fixture',enabled=True,is_free=True,max_input_tokens=20000,max_output_tokens=-1,daily_calls=10)
    db.add(p);db.flush();db.get(__import__('app.models',fromlist=['Agent']).Agent,'A6').llm_enabled=True;db.commit()
    expected=rules_draft('放量突破停損5%')
    transport=httpx.MockTransport(lambda request:httpx.Response(200,json={'message':{'content':json.dumps(expected)},'prompt_eval_count':100,'eval_count':200,'done_reason':'stop'}))
    with httpx.Client(transport=transport) as client:
        result=analyze('A6',{'items':[{'id':'request','text':'test'}]},http=client,provider_id=p.id,local_only=True,output_model=StrategyInput,system_prompt='test schema')
    assert result['spec']['stop_pct']==5
    request=build_request(p,'test','test',schema=StrategyInput.model_json_schema())[2]
    assert 'spec' in request['format']['properties'] and request['options']['num_predict']==-1


def test_draft_route_failure_returns_honest_disabled_rules_draft(db,monkeypatch):
    def fail(*a,**kw):raise ValueError('unavailable')
    monkeypatch.setattr('app.strategy_api.analyze_routed',fail)
    r=create_draft(db,DraftRequest(prompt='放量突破',use_llm=True,route={'llm_mode':'local_only','local_provider_id':'fixture'}))
    assert r['mode']=='rules' and not r['strategy']['enabled'] and 'AI未完成' in r['note']


def test_strategy_retention_is_bounded_and_does_not_delete_versions(db):
    from app.retention import cleanup
    old=now()-timedelta(days=731)
    signal=StrategySignal(strategy_id='trend',version=1,instrument_id='TWSE:1101',signal_date=old.date(),snapshot={},created_at=old);db.add(signal);db.flush()
    db.add(SignalOutcome(signal_id=signal.id,horizon=5,result={}));db.flush()
    result=cleanup(db)
    assert result['strategy_removed']['signals']==1 and result['strategy_removed']['signal_outcomes']==1
    assert db.scalar(select(func.count()).select_from(StrategyVersion))==4


def test_csv_export_neutralizes_formula_and_run_api_has_version_snapshot(db):
    from app.models import ScreeningRun
    db.add(ScreeningRun(id='csv-fixture',job_id=str(uuid4()),strategy_id='trend',version=1,as_of=date(2026,6,1),snapshot={},result={'summary':{},'rows':[{'instrument':{'code':'0011','name':'=HYPERLINK("bad")'},'industry':'測試','date':'2026-06-01','status':'candidate','score':100,'coverage_pct':100,'close':10,'reasons':['test']}]}));db.commit()
    with TestClient(app) as c:
        r=c.get('/api/v1/screening-runs/csv-fixture/export')
        assert r.status_code==200 and "'=HYPERLINK" in r.text and 'text/csv' in r.headers['content-type']


def test_finmind_night_keeps_session_and_nearest_month_without_fake_open(db,monkeypatch):
    from app.models import Source
    from app.connectors import sync_source
    import httpx
    source=db.get(Source,'finmind_night');source.enabled=True;db.commit()
    monkeypatch.setattr('app.connectors.api_key',lambda ref:'fake-token')
    monkeypatch.setattr('app.connectors.fetch',lambda source,params:httpx.Response(200,json={'status':200,'data':[{'date':'2026-12-07','trading_session':'position','contract_date':'202612','close':100},{'date':'2026-12-07','trading_session':'after_market','contract_date':'202612','open':100,'close':102},{'date':'2026-12-07','trading_session':'after_market','contract_date':'202701','open':100,'close':103}]}))
    assert sync_source(db,'finmind_night')['inserted']==1
    fact=db.scalar(select(Fact).where(Fact.dataset=='night_session'))
    assert fact.payload['close']==102 and fact.payload['trading_session']=='after_market' and fact.payload['date']=='2026-12-07'


def test_growth_snapshot_reads_latest_financial_rows_with_json_type_partition(db):
    day=completed_session(db);iid=upsert_instrument(db,'1101','fixture','TWSE');install_bars(db,iid,day)
    known=datetime.combine(day,datetime.min.time(),TZ)-timedelta(days=1)
    db.add(Fact(instrument_id=iid,dataset='monthly_revenue',source='fixture',digest='rev-latest',ingested_at=known,payload={'營業收入-去年同月增減(%)':20}))
    db.add(Fact(instrument_id=iid,dataset='income_statement',source='fixture',digest='eps-latest',ingested_at=known,payload={'基本每股盈餘（元）':3}))
    db.flush();strategy=db.get(Strategy,'growth')
    result=run_screen(db,{'id':strategy.id,'version':1,'spec':strategy.spec},day)
    row=result['rows'][0]
    assert row['matched'] and row['values']['revenue_yoy']==20 and row['values']['eps']==3


def test_market_wide_gap_is_explicit_not_an_individual_price_invention(db):
    day=completed_session(db);iid=upsert_instrument(db,'1101','fixture','TWSE');bars=install_bars(db,iid,day)
    missing=date.fromisoformat(bars[-5]['date']);db.query(Bar).filter(Bar.date==missing).delete();db.flush()
    r=run_screen(db,{'id':'trend','version':1,'spec':one_rule().model_dump(mode='json')},day)
    assert str(missing) in r['summary']['market_missing_dates']['TWSE']
    assert r['rows'][0]['matched'] and r['rows'][0]['quality_notes']


def test_nonfinite_source_numbers_remain_unknown():
    from app.data import number
    assert number('NaN') is None and number('inf') is None and number('0')==0


def test_explicit_user_constraints_override_semantically_wrong_ai_defaults(db,monkeypatch):
    from app.strategy_api import constrain_draft
    wrong=rules_draft('趨勢多頭');wrong['spec'].update(stop_pct=8,target_pct=16,risk_pct=5,max_position_pct=10)
    for f in wrong['spec']['factors']:
        if f['factor'] in ('trend','volume_ratio'):f['threshold']=0
    monkeypatch.setattr('app.strategy_api.analyze_routed',lambda *a,**kw:(wrong,[]))
    result=create_draft(db,DraftRequest(prompt='自選股趨勢多頭，短均線20、長均線60，量比至少1，停損5%，停利10%，持有20個交易日',use_llm=True,route={'llm_mode':'local_only'}))
    spec=result['strategy']['spec']
    assert spec['universe']=='watchlist' and spec['stop_pct']==5 and spec['target_pct']==10
    assert spec['risk_pct']==1 and spec['max_position_pct']==20 and not result['strategy']['enabled']
    assert all(f['threshold']==1 for f in spec['factors'] if f['factor'] in ('trend','volume_ratio'))
    assert result['mode']=='ai' and result['constraints_applied']
