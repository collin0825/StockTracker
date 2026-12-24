"""Forward outcomes and same-rule historical replay, using completed sessions only."""
from collections import defaultdict
from datetime import date,datetime,time
from sqlalchemy import select,func
from .models import StrategySignal,SignalOutcome,Backtest,Instrument,Fact,Strategy
from .db import now
from .data import latest_bars,public,json_value
from .strategy_schema import StrategySpec,StrategyBacktestInput
from .strategy_engine import evaluate
from .strategy_service import sessions_after,completed_session,trading_day,context_for,TZ
from .engine import run_backtest,execution_price,commission


def update_outcomes(db,limit=500):
    day=completed_session(db);changed=0;bars_cache={};index={b['date']:b for b in latest_bars(db,'TWSE:TAIEX',limit=None)}
    # Retry the oldest unfinished work fairly; an empty future window remains pending.
    pending=list(db.scalars(select(StrategySignal).outerjoin(SignalOutcome,(SignalOutcome.signal_id==StrategySignal.id)&(SignalOutcome.engine_version=='signal-next-open-1')).group_by(StrategySignal.id).having(func.count(SignalOutcome.id).filter(SignalOutcome.status.in_(['evaluated','untradeable']))<3).order_by(func.coalesce(func.max(SignalOutcome.updated_at),StrategySignal.created_at),StrategySignal.id).limit(limit)))
    for signal in pending:
        if signal.instrument_id not in bars_cache:bars_cache[signal.instrument_id]={b['date']:b for b in latest_bars(db,signal.instrument_id,limit=None)}
        bars=bars_cache[signal.instrument_id];sessions=sessions_after(db,signal.signal_date,20)
        for horizon in (5,10,20):
            row=db.scalar(select(SignalOutcome).where(SignalOutcome.signal_id==signal.id,SignalOutcome.horizon==horizon,SignalOutcome.engine_version=='signal-next-open-1'))
            if row and row.status=='evaluated':continue
            if not row:row=SignalOutcome(signal_id=signal.id,horizon=horizon);db.add(row)
            entry_day=sessions[0];end_day=sessions[horizon-1];required=[str(d) for d in sessions[:horizon]]
            if end_day>day or any(d not in bars for d in required):
                row.status='pending';row.result={'entry_date':str(entry_day),'end_date':str(end_day),'reason':'等待完整交易日行情；缺少進場日不順延至其他價格'};row.updated_at=now();continue
            entry=bars[str(entry_day)];end=bars[str(end_day)];buy=execution_price(entry['open'],'buy',10);sell=execution_price(end['close'],'sell',10);lot=1000
            if buy>float(entry['high']) or buy<float(entry['low']) or float(entry['high'])==float(entry['low']):
                row.status='untradeable';row.result={'reason':'日線模型的進場價超出範圍或單一價格，無法驗證成交'};row.updated_at=now();continue
            cost=lot*buy+commission(lot*buy,14.25);proceeds=lot*sell-commission(lot*sell,14.25)-__import__('math').ceil(lot*sell*.003)
            benchmark=(index[str(end_day)]['close']/index[str(entry_day)]['open']-1) if str(entry_day) in index and str(end_day) in index else None
            returns=[float(bars[d]['close'])/buy-1 for d in required]
            peak=buy;drawdown=0
            for d in required:
                price=float(bars[d]['close']);peak=max(peak,price);drawdown=min(drawdown,price/peak-1)
            row.status='evaluated';row.updated_at=now();row.result={'entry_date':str(entry_day),'end_date':str(end_day),'entry_open_model':buy,'exit_close_model':sell,'gross_return':float(end['close'])/float(entry['open'])-1,'net_return':proceeds/cost-1,'benchmark_return':benchmark,'excess_return':proceeds/cost-1-benchmark if benchmark is not None else None,'max_drawdown':drawdown,'max_adverse_return':min(returns),'max_favorable_return':max(returns),'basis':'假設一張持有期效度追蹤，10bps滑價、14.25bps手續費(最低20元)、30bps賣出稅；非實際帳戶成交，原始價格未含息。','digests':[bars[d]['digest'] for d in required]}
            changed+=1
    return {'evaluated':changed,'signals_checked':len(pending),'as_of':str(day)}


def scorecard(db,sid=None,user_id=None):
    q=select(StrategySignal,SignalOutcome).join(SignalOutcome,SignalOutcome.signal_id==StrategySignal.id)
    if user_id:q=q.where(StrategySignal.strategy_id.in_(select(Strategy.id).where(Strategy.user_id==user_id)))
    if sid:q=q.where(StrategySignal.strategy_id==sid)
    groups=defaultdict(list)
    for signal,outcome in db.execute(q):groups[(signal.strategy_id,signal.version,outcome.horizon,outcome.engine_version)].append(outcome)
    result=[]
    for (strategy_id,version,horizon,engine),rows in groups.items():
        evaluated=[r.result for r in rows if r.status=='evaluated'];n=len(evaluated)
        result.append({'strategy_id':strategy_id,'version':version,'horizon':horizon,'engine_version':engine,'evaluated':n,'pending':sum(r.status=='pending' for r in rows),'untradeable':sum(r.status=='untradeable' for r in rows),'sample_status':'sufficient' if n>=30 else 'insufficient','mean_net_return':sum(r['net_return'] for r in evaluated)/n if n else None,'win_rate':sum(r['net_return']>0 for r in evaluated)/n if n>=30 else None,'worst_drawdown':min((r['max_drawdown'] for r in evaluated),default=None),'mean_excess_return':sum(r['excess_return'] for r in evaluated if r['excess_return'] is not None)/sum(r['excess_return'] is not None for r in evaluated) if any(r['excess_return'] is not None for r in evaluated) else None})
    return {'groups':result,'minimum_samples':30,'note':'樣本依策略版本、持有期及引擎分組；未來行情不足保留待追蹤，不以零或其他版本績效替代。'}


def strategy_backtest(db,job):
    old=db.scalar(select(Backtest).where(Backtest.job_id==job.id))
    if old:return {'backtest_id':old.id}
    snapshot=job.payload['strategy_snapshot'];spec=StrategySpec.model_validate(snapshot['spec']);request=StrategyBacktestInput.model_validate(job.payload['request'])
    inst=db.get(Instrument,request.instrument_id)
    if not inst or inst.market not in ('TWSE','TPEX') or inst.kind!='stock':raise ValueError('版本策略回測僅支援真實台股普通股')
    bars=[b for b in latest_bars(db,inst.id,limit=None) if b['date']<=str(request.end or completed_session(db))]
    if len(bars)<=max(spec.slow,spec.min_bars)+3:raise ValueError('歷史資料不足以暖機及回測')
    facts=list(db.scalars(select(Fact).where(Fact.instrument_id==inst.id).order_by(Fact.ingested_at,Fact.id)))
    calendar={d:trading_day(db,d) for d in {date.fromisoformat(b['date']) for b in bars}}
    signals=[];holding=0;reference=None;missing_days=0
    index_bars=latest_bars(db,'TWSE:TAIEX',limit=None) if spec.market_filter else []
    for i,bar in enumerate(bars):
        day=date.fromisoformat(bar['date']);fund,chip,provenance,turnover=context_for(facts,inst.market,day,lambda d:calendar.get(d,d.weekday()<5))
        gates=[]
        if spec.min_turnover and (turnover is None or turnover<spec.min_turnover):gates.append('成交額不足')
        if spec.market_filter:
            idx=[b for b in index_bars if b['date']<=str(day)]
            if len(idx)<20 or idx[-1]['date']!=str(day) or idx[-1]['close']<sum(b['close'] for b in idx[-20:])/20:gates.append('大盤濾鏡未通過')
        window=max(120,spec.min_bars,spec.slow+35,spec.breakout_days+1)
        e=evaluate(bars[max(0,i-window+1):i+1],spec,fundamentals=fund,chip=chip,provenance=provenance,guard_reasons=gates)
        if e['missing']:missing_days+=1
        if holding:
            holding+=1
            if not e['matched'] or holding>=spec.hold_days or bar['close']<=reference*(1-spec.stop_pct/100) or bar['close']>=reference*(1+spec.target_pct/100):holding=0;reference=None
        elif e['matched']:
            holding=1;reference=bar['close']
        signals.append(bool(holding))
    params={'strategy':'versioned_rules','fast':spec.fast,'slow':max(spec.slow,spec.min_bars),'start':str(request.start) if request.start else None,'end':str(request.end) if request.end else None,'initial_cash':request.initial_cash or spec.capital,'commission_bps':request.commission_bps,'sell_tax_bps':request.sell_tax_bps,'slippage_bps':request.slippage_bps,'lot_size':spec.lot_size,'allocation':min(spec.max_position_pct/100,spec.risk_pct/spec.stop_pct),'max_volume_fraction':.01,'allow_unverified_events':request.allow_unverified_events}
    coverage=next((f for f in reversed(facts) if f.dataset=='corporate_event_coverage'),None)
    result=run_backtest(bars,params,event_coverage=bool(coverage and coverage.payload.get('verified')),signals=signals)
    data_snapshot=result.pop('snapshot');data_snapshot['strategy']=snapshot
    data_snapshot['financial_evidence']=[{'id':f.id,'digest':f.digest,'known_at':f.ingested_at.isoformat(),'payload':f.payload,'dataset':f.dataset,'source':f.source} for f in facts if f.dataset in ('monthly_revenue','income_statement','financial_statement','TaiwanStockFinancialStatements','fundamentals','financial_ratios','institutional_flows','stock_trading')]
    start_index=max(spec.min_bars,next((i for i,b in enumerate(bars) if not request.start or b['date']>=str(request.start)),len(bars)))
    split_index=start_index+int((len(bars)-start_index)*request.split_ratio)
    segments={}
    for name,start,end in [('in_sample',start_index,split_index-1),('out_of_sample',split_index,len(bars)-1)]:
        if end-start<3:segments[name]={'status':'insufficient'};continue
        p={**params,'start':bars[start]['date'],'end':bars[end]['date']}
        try:
            segment=run_backtest(bars,p,event_coverage=bool(coverage and coverage.payload.get('verified')),signals=signals)
            segments[name]={'status':'evaluated','start':p['start'],'end':p['end'],'metrics':segment['metrics']}
        except ValueError as exc:segments[name]={'status':'insufficient','reason':str(exc)}
    result['validation']={'split_ratio':request.split_ratio,'segments':segments,'parameters_frozen':True,'missing_fundamental_days':missing_days,'note':'固定參數時間切分，非最佳化績效。歷史財報僅用當時已入庫可知資料；無可知資料不產生相關進場。'}
    result['warnings']+=['停損／停利為收盤確認、次日開盤模型，沒有假設日內先後；分割／除權息未驗證。','產業／自選範圍為目前研究清單，未重建完整歷史上市下市股票池。']
    row=Backtest(user_id=job.payload.get('user_id') or snapshot.get('user_id'),job_id=job.id,instrument_id=inst.id,params={**params,'strategy_id':snapshot['id'],'strategy_version':snapshot['version']},result=json_value(result),data_snapshot=json_value(data_snapshot));db.add(row);db.flush()
    return {'backtest_id':row.id}
