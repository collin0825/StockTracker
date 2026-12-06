"""Deterministic daily-bar research engine. Signals at close; execution next open."""
import hashlib
import json
import math
import statistics
from datetime import date
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR

ENGINE_VERSION = 'daily-next-open-1.0'


def moving_average(values, period):
    out, total = [], 0.0
    for i, value in enumerate(values):
        total += float(value)
        if i >= period:
            total -= float(values[i-period])
        out.append(total / period if i >= period-1 else None)
    return out


def rsi(values, period=14):
    result = [None] * len(values)
    for i in range(period, len(values)):
        changes = [float(values[j])-float(values[j-1]) for j in range(i-period+1, i+1)]
        gain = sum(max(c, 0) for c in changes)/period
        loss = sum(max(-c, 0) for c in changes)/period
        result[i] = 100-100/(1+gain/loss) if loss else (100 if gain else 50)
    return result


def tick(price):
    return next(step for ceiling, step in [(10, .01), (50, .05), (100, .1), (500, .5), (1000, 1), (float('inf'), 5)] if price < ceiling)


def execution_price(open_price, side, slippage_bps):
    price = Decimal(str(open_price)) * (1 + Decimal(str(slippage_bps))/10000 * (1 if side == 'buy' else -1))
    step = Decimal(str(tick(float(price))))
    rounded = (price/step).to_integral_value(rounding=ROUND_CEILING if side == 'buy' else ROUND_FLOOR)*step
    return float(rounded)


def commission(notional, bps):
    return max(20, math.ceil(notional*bps/10000)) if bps > 0 else 0


def signal_series(bars, p):
    closes = [b['close'] for b in bars]
    fast, slow = moving_average(closes, p['fast']), moving_average(closes, p['slow'])
    target, signals = False, []
    for i, b in enumerate(bars):
        if i >= p['slow']:
            if p['strategy'] == 'ma_cross':
                if fast[i] > slow[i] and fast[i-1] <= slow[i-1]: target = True
                elif fast[i] < slow[i] and fast[i-1] >= slow[i-1]: target = False
            else:
                if float(b['close']) > max(float(x['high']) for x in bars[i-p['fast']:i]): target = True
                elif float(b['close']) < min(float(x['low']) for x in bars[i-p['slow']:i]): target = False
        signals.append(target)
    return signals


def run_backtest(bars, params, *, event_coverage=False, signals=None):
    p = dict(params)
    if not event_coverage and not p.get('allow_unverified_events'):
        raise ValueError('公司事件完整性尚未驗證；請先補齊資料，或明確啟用「未驗證研究預覽」。')
    bars = [dict(b) for b in bars if not p.get('end') or str(b['date']) <= str(p['end'])]
    if len(bars) <= p['slow']+2: raise ValueError(f'至少需要 {p["slow"]+3} 根日 K，含指標暖機資料。')
    for i,b in enumerate(bars):
        if i and str(b['date']) <= str(bars[i-1]['date']): raise ValueError('行情日期必須嚴格遞增且不重複')
        if not (0 < float(b['low']) <= min(float(b['open']),float(b['close'])) <= max(float(b['open']),float(b['close'])) <= float(b['high'])):
            raise ValueError('行情 OHLC 不符合一致性檢查')
    start = next((i for i,b in enumerate(bars) if not p.get('start') or str(b['date']) >= str(p['start'])), len(bars))
    start = max(start, p['slow'])
    if start >= len(bars)-1: raise ValueError('指定期間沒有足夠的可交易資料')
    if signals is not None:
        signals=list(signals)[:len(bars)]
        if len(signals)!=len(bars):raise ValueError('訊號數量必須對應日線')
    else:signals = signal_series(bars,p)
    cash, shares, basis = float(p['initial_cash']), 0, 0.0
    equity, fills, skips = [], [], []
    lot, costs = p['lot_size'], 0.0
    benchmark_start = float(bars[start]['open'])
    for i in range(start,len(bars)):
        b = bars[i]
        desired = signals[i-1]  # Today's complete bar cannot affect today's opening fill.
        side = 'buy' if desired and shares == 0 else ('sell' if not desired and shares > 0 else None)
        if side:
            price = execution_price(float(b['open']),side,p['slippage_bps'])
            capacity = int(int(b['volume'])*p['max_volume_fraction']//lot)*lot
            quantity = int((cash*p['allocation']/price)//lot)*lot if side == 'buy' else shares
            quantity = min(quantity,capacity)
            if float(b['high']) == float(b['low']) or not float(b['low']) <= price <= float(b['high']):
                skips.append({'date':str(b['date']),'side':side,'reason':'單一價格或滑價後超出日內範圍，保守不成交'})
                quantity=0
            if side=='buy':
                while quantity>0 and quantity*price+commission(quantity*price,p['commission_bps'])>cash: quantity-=lot
            if quantity>0:
                notional=quantity*price
                fee=commission(notional,p['commission_bps'])
                tax=math.ceil(notional*p['sell_tax_bps']/10000) if side=='sell' else 0
                pnl=None
                if side=='buy':
                    cash-=notional+fee
                    shares+=quantity
                    basis+=notional+fee
                else:
                    assigned=basis*quantity/shares
                    pnl=notional-fee-tax-assigned
                    basis-=assigned
                    shares-=quantity
                    cash+=notional-fee-tax
                costs+=fee+tax
                fills.append({'date':str(b['date']),'signal_date':str(bars[i-1]['date']),'side':side,'quantity':quantity,'price':price,'commission':fee,'tax':tax,'pnl':round(pnl,4) if pnl is not None else None})
            elif capacity==0:
                skips.append({'date':str(b['date']),'side':side,'reason':'成交量參與上限不足一個交易單位'})
        equity.append({'date':str(b['date']),'equity':round(cash+shares*float(b['close']),4),'cash':round(cash,4),'shares':shares,'benchmark':round(p['initial_cash']*float(b['close'])/benchmark_start,4)})
    values=[float(p['initial_cash'])]+[x['equity'] for x in equity]
    peak, drawdown=max(values[0],1),0.0
    for v in values:
        peak=max(peak,v)
        drawdown=min(drawdown,v/peak-1)
    returns=[values[i]/values[i-1]-1 for i in range(1,len(values)) if values[i-1]>0]
    vol=statistics.stdev(returns)*math.sqrt(252) if len(returns)>1 else 0
    days=max((date.fromisoformat(str(bars[-1]['date']))-date.fromisoformat(str(bars[start]['date']))).days,1)
    exits=[f['pnl'] for f in fills if f['pnl'] is not None]
    warnings=['日 K 撮合為近似模型，未模擬盤中先後、排隊、部分時段與逐筆委託。','基準為同期原始價格買進持有，不含股利及交易成本。','年化波動採 252 日，Sharpe 的無風險利率假設為 0。','手續費每筆最低 20 元；交易稅與交易單位由本次參數指定，需依商品及日期核對。']
    if not event_coverage: warnings.insert(0,'研究預覽：公司事件完整性未驗證，結果不得視為已驗證的含息績效。')
    if shares: warnings.append('期末仍有持倉，以最後收盤價評價；未假造期末已成交出場。')
    manifest=[{k:b[k] for k in ['date','open','high','low','close','volume','source','digest'] if k in b} for b in bars]
    return {'engine_version':ENGINE_VERSION,'metrics':{'total_return':values[-1]/p['initial_cash']-1,'cagr':(values[-1]/p['initial_cash'])**(365.25/days)-1,'max_drawdown':drawdown,'annual_volatility':vol,'sharpe':statistics.mean(returns)*252/vol if vol else 0,'fills':len(fills),'closed_exits':len(exits),'win_rate':sum(x>0 for x in exits)/len(exits) if exits else None,'costs':costs,'ending_equity':values[-1],'benchmark_return':equity[-1]['benchmark']/p['initial_cash']-1},'equity':equity,'fills':fills,'skipped_orders':skips[:200],'warnings':warnings,'snapshot':{'digest':hashlib.sha256(json.dumps(manifest,sort_keys=True,default=str).encode()).hexdigest(),'bars':manifest,'event_coverage_verified':event_coverage}}
