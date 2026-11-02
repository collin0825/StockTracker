import math
from datetime import date,timedelta
import pytest
from app.engine import run_backtest,execution_price
from app.schemas import BacktestRequest


def bars():
    result=[]
    for i in range(180):
        op=100+math.sin(i/9)*12+i*.03
        result.append({'date':str(date(2025,1,1)+timedelta(days=i)),'open':op,'high':op+3,'low':op-3,'close':op+math.sin(i/3),'volume':1_000_000,'source':'fixture','digest':str(i)})
    return result


def params():
    return BacktestRequest(instrument_id='TWSE:2330',fast=5,slow=15,lot_size=1).model_dump(mode='json')


def test_only_next_session_can_fill():
    b=bars();r=run_backtest(b,params(),event_coverage=True)
    assert len(r['fills'])>3
    for fill in r['fills']:
        i=next(i for i,x in enumerate(b) if x['date']==fill['date'])
        assert fill['signal_date']==b[i-1]['date']


def test_future_changes_cannot_change_past_trades():
    original=bars();changed=[dict(x) for x in original]
    for b in changed[120:]:
        for key in ['open','high','low','close']:b[key]*=1.4
    a=run_backtest(original,params(),event_coverage=True)
    b=run_backtest(changed,params(),event_coverage=True)
    cutoff=original[120]['date']
    assert [x for x in a['fills'] if x['date']<cutoff]==[x for x in b['fills'] if x['date']<cutoff]
    assert [x for x in a['equity'] if x['date']<cutoff]==[x for x in b['equity'] if x['date']<cutoff]


def test_unverified_corporate_actions_require_explicit_preview():
    with pytest.raises(ValueError,match='公司事件'):run_backtest(bars(),params())
    p=params();p['allow_unverified_events']=True
    r=run_backtest(bars(),p)
    assert '研究預覽' in r['warnings'][0]
    assert not r['snapshot']['event_coverage_verified']


def test_costs_and_volume_limits_are_material():
    p=params();a=run_backtest(bars(),p,event_coverage=True)
    p.update(commission_bps=0,sell_tax_bps=0,slippage_bps=0)
    b=run_backtest(bars(),p,event_coverage=True)
    assert a['metrics']['costs']>0 and b['metrics']['costs']==0
    tiny=[{**x,'volume':1} for x in bars()]
    c=run_backtest(tiny,params(),event_coverage=True)
    assert c['metrics']['fills']==0
    assert c['metrics']['ending_equity']==params()['initial_cash']


def test_tick_rounding_and_parameter_validation():
    assert execution_price(49.99,'buy',0)==50.0
    assert execution_price(50.04,'sell',0)==50.0
    with pytest.raises(ValueError):BacktestRequest(instrument_id='x',fast=60,slow=20)


def test_snapshot_and_results_reproduce():
    a=run_backtest(bars(),params(),event_coverage=True)
    b=run_backtest(a['snapshot']['bars'],params(),event_coverage=True)
    assert a==b
