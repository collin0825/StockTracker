"""Pure factors, explanations and bounded research risk calculations."""
import math
from .engine import moving_average,rsi
from .strategy_schema import StrategySpec,FACTOR_CATALOG


def ema(values,period):
    result=[];value=None
    for x in values:
        value=float(x) if value is None else float(x)*2/(period+1)+value*(1-2/(period+1))
        result.append(value)
    return result


def factor_values(bars,spec,fundamentals=None,chip=None):
    fundamentals=fundamentals or {};chip=chip or {}
    if not bars:return {}
    closes=[float(b['close']) for b in bars];close=closes[-1]
    fast=moving_average(closes,spec.fast)[-1];slow=moving_average(closes,spec.slow)[-1]
    prior=bars[-21:-1];mean_volume=sum(float(b['volume']) for b in prior)/20 if len(prior)==20 else None
    dif=[a-b for a,b in zip(ema(closes,12),ema(closes,26))]
    hist=dif[-1]-ema(dif,9)[-1] if len(closes)>=35 else None
    trs=[max(float(bars[i]['high'])-float(bars[i]['low']),abs(float(bars[i]['high'])-closes[i-1]),abs(float(bars[i]['low'])-closes[i-1])) for i in range(max(1,len(bars)-14),len(bars))]
    atr=sum(trs)/14 if len(trs)==14 else None
    return {
      'trend':float(close>fast>slow) if fast is not None and slow is not None else None,
      'breakout':float(close>max(float(b['high']) for b in bars[-spec.breakout_days-1:-1])) if len(bars)>spec.breakout_days else None,
      'pullback':float(abs(close/fast-1)<=.03 and fast>slow) if fast and slow else None,
      'volume_ratio':float(bars[-1]['volume'])/mean_volume if mean_volume else None,
      'rsi14':rsi(closes)[-1] if len(closes)>14 else None,'macd':hist,
      'return20':(close/closes[-21]-1)*100 if len(closes)>20 else None,
      'atr_pct':atr/close*100 if atr is not None else None,
      **{k:fundamentals.get(k) for k in ['revenue_yoy','eps','roe']},**chip,
      '_atr':atr,'_ma_fast':fast,'_ma_slow':slow}


def check_rule(rule,value):
    if value is None or not math.isfinite(float(value)):return None,0
    v=float(value);t=rule.threshold
    passed={'gt':lambda:v>t,'gte':lambda:v>=t,'lt':lambda:v<t,'lte':lambda:v<=t,'between':lambda:t<=v<=rule.upper}[rule.op]()
    if rule.factor in ('trend','breakout','pullback'):score=100 if passed else 0
    elif rule.op=='between':
        half=max((rule.upper-t)/2,.001);mid=(t+rule.upper)/2
        score=max(0,min(100,100-abs(v-mid)/half*50))
    else:
        direction=1 if rule.op in ('gt','gte') else -1
        score=max(0,min(100,50+direction*(v-t)/max(abs(t),1)*50))
    return passed,round(score,2)


def evaluate(bars,spec,*,fundamentals=None,chip=None,provenance=None,guard_reasons=None):
    if not isinstance(spec,StrategySpec):spec=StrategySpec.model_validate(spec)
    values=factor_values(bars,spec,fundamentals,chip);checks=[]
    for rule in spec.factors:
        value=values.get(rule.factor);passed,score=check_rule(rule,value)
        label,group,unit=FACTOR_CATALOG[rule.factor]
        checks.append({'factor':rule.factor,'label':label,'group':group,'unit':unit,'op':rule.op,'threshold':rule.threshold,'upper':rule.upper,'value':value,'weight':rule.weight,'score':score,'contribution':round(score*rule.weight/100,2),'required':rule.required,'status':'missing' if passed is None else 'pass' if passed else 'fail','source':(provenance or {}).get(rule.factor,{'type':'price','date':str(bars[-1]['date']) if bars else None}),'quality':'unknown' if passed is None else 'observed'})
    missing=[x['label'] for x in checks if x['status']=='missing' and x['required']]
    gates=list(guard_reasons or [])
    needed=max(spec.min_bars,spec.slow,spec.breakout_days+1 if any(x.factor=='breakout' for x in spec.factors) else 0)
    if len(bars)<needed:gates.append(f'歷史不足：{len(bars)}/{needed}筆日線')
    known=[x['status']=='pass' for x in checks]
    condition=all(known) if spec.mode=='all' else any(known)
    score=round(sum(x['contribution'] for x in checks),2)
    matched=not gates and not missing and condition and score>=spec.min_score
    coverage=round(sum(x['weight'] for x in checks if x['status']!='missing'),2)
    status='excluded' if gates else 'insufficient' if missing else 'candidate' if matched else 'watch' if score>=spec.min_score else 'skip'
    return {'matched':matched,'status':status,'score':score,'coverage_pct':coverage,'checks':checks,'missing':missing,'guard_reasons':gates,'reasons':[x['label'] for x in checks if x['status']=='pass'],'why_selected':[{'text':x['label'],'value':x['value'],'contribution':x['contribution'],'quality':x['quality'],'source':x['source']} for x in sorted(checks,key=lambda c:c['contribution'],reverse=True) if x['contribution']>0], 'values':values}


def risk_card(close,spec,values):
    stop=close*(1-spec.stop_pct/100);target=close*(1+spec.target_pct/100)
    risk_budget=spec.capital*spec.risk_pct/100
    by_risk=risk_budget/(close-stop);by_capital=spec.capital*spec.max_position_pct/100/close
    quantity=int(min(by_risk,by_capital)//spec.lot_size)*spec.lot_size
    return {'reference_price':close,'stop_reference':round(stop,4),'target_reference':round(target,4),'reward_risk':round(spec.target_pct/spec.stop_pct,2),'risk_budget_twd':risk_budget,'max_quantity':quantity,'lot_size':spec.lot_size,'capital':spec.capital,'atr14':values.get('_atr'),'ma_support_reference':values.get('_ma_fast'),'invalidation':f'收盤確認跌破參考停損或不再符合策略，次一交易日開盤模型處理；最長持有{spec.hold_days}交易日。','basis':'原始收盤價的研究參考；不是即時報價、委託或保證成交價；未驗證除權息／分割。'}
