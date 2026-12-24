"""PostgreSQL strategy versions and source-aware screening snapshots."""
from collections import defaultdict,Counter
from datetime import date,datetime,timedelta,time
from zoneinfo import ZoneInfo
from sqlalchemy import select,func,or_,and_
from sqlalchemy.dialects.postgresql import insert
from .db import now
from .models import Strategy,StrategyVersion,ScreeningRun,StrategySignal,SignalOutcome,Instrument,Bar,Fact,Event,TradingDay,AppSetting
from .data import public,json_value,number,parse_date,digest,latest_bars
from .strategy_schema import StrategyInput,StrategySpec,TEMPLATES
from .strategy_engine import evaluate,risk_card
from .sector_analysis import institutional_row
from .research_context import industry_map,industry

TZ=ZoneInfo('Asia/Taipei')
SCREEN_ENGINE_VERSION='rule-factors-1.0'


def trading_day(db,day):
    record=db.get(TradingDay,day)
    return record.is_open if record else day.weekday()<5


def completed_session(db,stamp=None):
    local=(stamp or now()).astimezone(TZ);day=local.date()
    if local.time()<time(13,30):day-=timedelta(days=1)
    for _ in range(40):
        if trading_day(db,day):return day
        day-=timedelta(days=1)
    raise ValueError('交易日曆缺漏，無法判斷完成交易日')


def sessions_after(db,day,count):
    days=[]
    for n in range(1,count*5+50):
        d=day+timedelta(days=n)
        if trading_day(db,d):days.append(d)
        if len(days)==count:return days
    return days


def seed_strategies(db):
    """Fresh install only: unowned templates, claimed by the first admin (core.auth.claim_legacy)."""
    from .core.models import User
    if db.scalar(select(User.id).limit(1)):return
    for sid,name,description,factors in TEMPLATES:
        if db.get(Strategy,sid):continue
        data=StrategyInput(name=name,description=description,spec=StrategySpec(factors=factors))
        row=Strategy(id=sid,name=name,description=description,spec=data.spec.model_dump(mode='json'))
        db.add(row);db.flush()
        db.add(StrategyVersion(strategy_id=sid,version=1,snapshot=json_value(public(row))))


def seed_user_strategies(db,user_id):
    """Each account gets its own editable copy of the strategy templates."""
    if db.scalar(select(Strategy.id).where(Strategy.user_id==user_id).limit(1)):return 0
    for _,name,description,factors in TEMPLATES:
        data=StrategyInput(name=name,description=description,spec=StrategySpec(factors=factors))
        row=Strategy(user_id=user_id,name=name,description=description,spec=data.spec.model_dump(mode='json'))
        db.add(row);db.flush()
        db.add(StrategyVersion(strategy_id=row.id,version=1,snapshot=json_value(public(row))))
    return len(TEMPLATES)


def save_strategy(db,data,sid=None,user_id=None):
    row=db.scalar(select(Strategy).where(Strategy.id==sid).with_for_update()) if sid else None
    if sid and (not row or row.user_id!=user_id):raise ValueError('策略不存在')
    if row and data.expected_version!=row.version:raise ValueError('策略版本已更新，請重新載入後再儲存')
    if row:
        row.version+=1;row.updated_at=now()
        row.name=data.name;row.description=data.description;row.enabled=data.enabled;row.spec=data.spec.model_dump(mode='json')
    else:
        row=Strategy(user_id=user_id,name=data.name,description=data.description,enabled=data.enabled,spec=data.spec.model_dump(mode='json'));db.add(row)
    db.flush();db.add(StrategyVersion(strategy_id=row.id,version=row.version,snapshot=json_value(public(row))))
    return row


def _fact_date(fact):
    p=fact.payload
    value=p.get('date') or p.get('Date') or p.get('資料日期')
    try:return parse_date(value) if value else None
    except (ValueError,TypeError,AttributeError):return None


def _numeric(payload,keys):
    for k in keys:
        value=number(payload.get(k))
        if value is not None:return value
    return None


def context_for(facts,market,session,calendar):
    fundamentals={};provenance={};chip_rows={};turnover=None
    cutoff=datetime.combine(session,time.max,TZ)
    for fact in sorted(facts,key=lambda f:(f.ingested_at,getattr(f,'id',0) or 0)):
        # When a publication timestamp cannot be established, first ingestion is the
        # conservative earliest knowable time; never project today's financials backward.
        if fact.ingested_at>cutoff:continue
        d=_fact_date(fact)
        if d and d>session:continue
        p=fact.payload
        if fact.dataset=='monthly_revenue':
            value=_numeric(p,['revenue_yoy','營業收入-去年同月增減(%)','去年同月增減(%)','去年同月增減（％）','去年同月增減(％)','RevenueIncreaseRateComparedToLastYear'])
            if value is not None:fundamentals['revenue_yoy']=value;provenance['revenue_yoy']={'source':fact.source,'known_at':fact.ingested_at.isoformat(),'date':str(d) if d else None,'basis':'來源明列月營收年增率'}
        if fact.dataset in ('income_statement','financial_statement','TaiwanStockFinancialStatements','fundamentals','financial_ratios'):
            for field,aliases in [('eps',['eps','EPS','基本每股盈餘','基本每股盈餘（元）','基本每股盈餘(元)']),('roe',['roe','ROE','權益報酬率(%)'])]:
                value=_numeric(p,aliases)
                if p.get('type')=='EPS' and field=='eps':value=number(p.get('value'))
                if value is not None:fundamentals[field]=value;provenance[field]={'source':fact.source,'known_at':fact.ingested_at.isoformat(),'period':{k:p[k] for k in ['年度','季別','year','quarter'] if k in p},'basis':'來源公告期間數值；非自行推算TTM／年化'}
        if fact.dataset=='institutional_flows' and d:chip_rows[d]=(institutional_row(p,market),fact.source)
        if fact.dataset=='stock_trading' and d==session:turnover=number(p.get('turnover_twd'))
    expected=[];d=session
    for _ in range(60):
        if calendar(d):expected.append(d)
        if len(expected)==20:break
        d-=timedelta(days=1)
    chip={}
    for factor,key in [('foreign5','foreign_net_shares'),('trust5','trust_net_shares'),('institutional5','total_net_shares')]:
        rows=[chip_rows.get(d) for d in expected[:5]]
        chip[factor]=sum(row[0][key] for row in rows) if len(rows)==5 and all(row and row[0].get(key) is not None for row in rows) else None
        provenance[factor]={'source_ids':sorted({row[1] for row in rows if row}),'sessions':[str(d) for d in expected[:5]],'coverage':sum(bool(row and row[0].get(key) is not None) for row in rows)}
    streak=0;known=False
    for d in expected:
        row=chip_rows.get(d);value=row[0].get('foreign_net_shares') if row else None
        if value is None:break
        known=True
        if value<=0:break
        streak+=1
    chip['foreign_streak']=streak if known else None
    provenance['foreign_streak']={'source_ids':sorted({x[1] for x in chip_rows.values()}),'ending':str(session)}
    return fundamentals,chip,provenance,turnover


def market_context(db,as_of=None,cutoff=None):
    day=as_of or completed_session(db)
    cutoff=cutoff or (now() if day==completed_session(db) else datetime.combine(day,time.max,TZ))
    events=list(db.scalars(select(Event).where(Event.first_seen_at<=cutoff,Event.published_at.is_not(None),Event.published_at<=cutoff,Event.published_at>=cutoff-timedelta(days=7)).order_by(Event.published_at.desc()).limit(30)))
    observations=[]
    for iid in ['US:SPY','US:QQQ','US:SMH','US:TSM','US:NVDA','TWSE:TAIEX']:
        bars=[b for b in latest_bars(db,iid,limit=90) if b['date']<=day.isoformat()]
        observations.append({'instrument_id':iid,'date':bars[-1]['date'] if bars else None,'close':bars[-1]['close'] if bars else None,'change':bars[-1]['close']/bars[-2]['close']-1 if len(bars)>1 else None,'quality':'available' if bars and (day-date.fromisoformat(bars[-1]['date'])).days<=4 else 'stale' if bars else 'missing'})
    night=db.scalar(select(Fact).where(Fact.dataset=='night_session',Fact.ingested_at<=cutoff).order_by(Fact.ingested_at.desc()).limit(1))
    night_data=night.payload if night else None
    if night_data:
        d=_fact_date(night)
        night_status='available' if d==cutoff.astimezone(TZ).date() else 'stale'
    else:night_status='missing'
    macros=[]
    for fact in db.scalars(select(Fact).where(Fact.dataset.like('macro:%'),Fact.ingested_at<=cutoff).distinct(Fact.dataset).order_by(Fact.dataset,Fact.ingested_at.desc(),Fact.id.desc())):
        values=[]
        for observation in fact.payload.get('observations',[]):
            if not isinstance(observation,dict):continue
            try:observed_day=date.fromisoformat(str(observation.get('date','')))
            except ValueError:continue
            if observed_day<=cutoff.astimezone(TZ).date() and number(observation.get('value')) is not None:values.append(observation)
        latest=max(values,key=lambda v:v['date']) if values else None
        macros.append({'series':fact.payload.get('series_id') or fact.dataset.removeprefix('macro:'),'date':latest['date'] if latest else None,'value':number(latest['value']) if latest else None,'source':fact.source,'quality':'available' if latest and (cutoff.date()-date.fromisoformat(latest['date'])).days<=10 else 'stale' if latest else 'missing','basis':'來源實際發布序列，單位依來源；未推論其對台股的因果影響。'})
    return json_value({'as_of':day,'data_cutoff':cutoff,'observations':observations,'macros':macros,'events':[{'id':e.id,'title':e.title,'source':e.source,'url':e.url,'published_at':e.published_at,'tags':e.tags,'quality':'observed'} for e in events],'night_session':{'status':night_status,'data':night_data,'source':night.source if night else None,'note':'期貨與現貨分開；資料未到齊時不推估開盤方向。'},'missing':[x['instrument_id'] for x in observations if x['quality']!='available'],'methodology':'美股使用已入庫日線與實際交易日期；新聞只含有發布時間的近七日證據，未推估跨市場因果。'})


def run_screen(db,strategy_snapshot,day=None,data_cutoff=None):
    spec=StrategySpec.model_validate(strategy_snapshot['spec']);day=day or completed_session(db)
    if day>completed_session(db):raise ValueError('不可篩選尚未完成的交易日')
    cutoff=data_cutoff or now()
    q=select(Instrument).where(Instrument.market.in_(['TWSE','TPEX']),Instrument.kind=='stock')
    if spec.universe=='watchlist':
        # A strategy's watchlist is its owner's list, never the union of everyone's.
        from .models import WatchItem
        owner=strategy_snapshot.get('user_id')
        q=q.where(Instrument.id.in_(select(WatchItem.instrument_id).where(WatchItem.user_id==owner))) if owner else q.where(Instrument.watched.is_(True))
    instruments=list(db.scalars(q));mapping=industry_map(db,cutoff)
    if spec.universe=='industry':instruments=[i for i in instruments if industry(i,mapping) in spec.industries]
    ids=[i.id for i in instruments];bars_by=defaultdict(list);facts_by=defaultdict(list)
    if ids:
        versions=select(Bar).where(Bar.instrument_id.in_(ids),Bar.date<=day,Bar.ingested_at<=cutoff).distinct(Bar.instrument_id,Bar.date).order_by(Bar.instrument_id,Bar.date,Bar.ingested_at.desc(),Bar.id.desc()).subquery()
        ranked=select(versions,func.row_number().over(partition_by=versions.c.instrument_id,order_by=versions.c.date.desc()).label('recency')).subquery()
        window=max(120,spec.min_bars,spec.slow+35,spec.breakout_days+1)
        for row in db.execute(select(ranked).where(ranked.c.recency<=window)).mappings():bars_by[row['instrument_id']].append(dict(row))
        for values in bars_by.values():values.sort(key=lambda b:b['date'])
        names={f.factor for f in spec.factors}
        required=[]
        if 'revenue_yoy' in names:required.append('monthly_revenue')
        if names & {'eps','roe'}:required+=['income_statement','financial_statement','TaiwanStockFinancialStatements','fundamentals','financial_ratios']
        if required:
            fact_type=Fact.payload['type'].astext
            qf=select(Fact).where(Fact.instrument_id.in_(ids),Fact.ingested_at<=min(cutoff,datetime.combine(day,time.max,TZ)),Fact.dataset.in_(required)).distinct(Fact.instrument_id,Fact.dataset,fact_type).order_by(Fact.instrument_id,Fact.dataset,fact_type,Fact.ingested_at.desc(),Fact.id.desc())
            for fact in db.scalars(qf):facts_by[fact.instrument_id].append(fact)
        recent=[and_(Fact.dataset=='stock_trading',Fact.payload['date'].astext==str(day))]
        if names & {'foreign5','trust5','institutional5','foreign_streak'}:recent.append(and_(Fact.dataset=='institutional_flows',Fact.ingested_at>=cutoff-timedelta(days=90)))
        for fact in db.scalars(select(Fact).where(Fact.instrument_id.in_(ids),Fact.ingested_at<=cutoff,or_(*recent)).order_by(Fact.ingested_at,Fact.id)):facts_by[fact.instrument_id].append(fact)
    # Calendar is read once for the batch, rather than per factor and instrument.
    calendar={x.date:x.is_open for x in db.scalars(select(TradingDay).where(TradingDay.date>=day-timedelta(days=1400),TradingDay.date<=day))}
    is_open=lambda d:calendar.get(d,d.weekday()<5)
    needed=max(spec.min_bars,spec.slow,spec.breakout_days+1 if any(f.factor=='breakout' for f in spec.factors) else 0)
    expected_dates=[];cursor=day
    while len(expected_dates)<needed:
        if is_open(cursor):expected_dates.append(cursor)
        cursor-=timedelta(days=1)
    market_dates=defaultdict(set)
    for market,d in db.execute(select(Instrument.market,Bar.date).join(Bar,Bar.instrument_id==Instrument.id).where(Instrument.market.in_(['TWSE','TPEX']),Instrument.kind=='stock',Bar.date.in_(expected_dates),Bar.ingested_at<=cutoff).distinct()):market_dates[market].add(d)
    market_missing={market:[str(d) for d in expected_dates if d not in market_dates[market]] for market in {i.market for i in instruments}}
    event_rows=market_context(db,day,cutoff);results=[]
    index=[b for b in latest_bars(db,'TWSE:TAIEX',limit=100) if b['date']<=day.isoformat()]
    market_ok=bool(len(index)>=20 and date.fromisoformat(index[-1]['date'])==day and index[-1]['close']>=sum(b['close'] for b in index[-20:])/20)
    for inst in instruments:
        bars=bars_by[inst.id];gates=[]
        if not bars or bars[-1]['date']!=day:gates.append('行情過期或缺少本交易日')
        missing_dates=set(expected_dates)-{b['date'] for b in bars[-needed:]}
        if len(bars)>=needed and missing_dates & market_dates[inst.market]:gates.append('日線區間存在個股交易日缺漏')
        fund,chip,provenance,turnover=context_for(facts_by[inst.id],inst.market,day,is_open)
        if spec.min_turnover and (turnover is None or turnover<spec.min_turnover):gates.append('官方成交額缺少或低於門檻')
        if spec.market_filter and not market_ok:gates.append('大盤資料不足或低於20日均線')
        result=evaluate(bars,spec,fundamentals=fund,chip=chip,provenance=provenance,guard_reasons=gates)
        row={**result,'instrument':public(inst),'industry':industry(inst,mapping),'date':str(bars[-1]['date']) if bars else None,'close':float(bars[-1]['close']) if bars else None,'turnover_twd':turnover,'strategy_id':strategy_snapshot['id'],'strategy_version':strategy_snapshot['version'],'quality_notes':['日曆內部分日期缺少全市場行情，指標使用實際已入庫K棒；未補造價格'] if market_missing[inst.market] else []}
        row['risk']=risk_card(row['close'],spec,result['values']) if row['close'] else None
        row['why_now']=[e for e in event_rows['events'] if inst.id in e['tags'] or inst.name in e['title'] or inst.code in e['title']][:3]
        row['why_now_status']='observed' if row['why_now'] else 'unknown'
        results.append(json_value(row))
    results.sort(key=lambda x:(not x['matched'],x['status']=='excluded',-x['score'],x['instrument']['id']))
    for n,row in enumerate(results,1):row['rank']=n
    counts=dict(Counter(r['status'] for r in results))
    return {'as_of':day.isoformat(),'summary':{'universe':len(results),'matched':sum(x['matched'] for x in results),'status_counts':counts,'market_missing_dates':market_missing},'rows':results,'context':event_rows,'methodology':['原始價格；排除ETF／權證／示範。量比採前20筆均量，不含當日。','缺少必要因子不可入選；選擇性因子缺值仍保留其權重分母，不提高分數。','分數為明列規則的加權結果，不是勝率或報酬預測。','財報依首次入庫保守判斷可知時間，未反推尚未發布的歷史數值。','個股缺少市場已有交易日會排除；全市場缺口會明列日期，均線以有效觀察值計算。']}


def persist_screen(db,job):
    existing=db.scalar(select(ScreeningRun).where(ScreeningRun.job_id==job.id))
    if existing:return {'run_id':existing.id}
    snapshot=job.payload['strategy_snapshot'];day=date.fromisoformat(job.payload['as_of']) if job.payload.get('as_of') else completed_session(db)
    data_cutoff=datetime.fromisoformat(job.payload['cutoff']) if job.payload.get('cutoff') else now()
    result=run_screen(db,snapshot,day,data_cutoff)
    snapshot={**snapshot,'data_cutoff':data_cutoff.isoformat(),'engine_version':SCREEN_ENGINE_VERSION}
    previous=db.scalar(select(ScreeningRun).where(ScreeningRun.strategy_id==snapshot['id'],ScreeningRun.version==snapshot['version'],ScreeningRun.as_of<day).order_by(ScreeningRun.as_of.desc(),ScreeningRun.created_at.desc()).limit(1))
    old={r['instrument']['id']:r for r in previous.result['rows'] if r['matched']} if previous else {}
    current={r['instrument']['id']:r for r in result['rows'] if r['matched']}
    result['diff']={'previous_as_of':str(previous.as_of) if previous else None,'added':sorted(current.keys()-old.keys()),'removed':sorted(old.keys()-current.keys()),'rank_changes':{iid:old[iid]['rank']-r['rank'] for iid,r in current.items() if iid in old}}
    run=ScreeningRun(job_id=job.id,strategy_id=snapshot['id'],version=snapshot['version'],as_of=day,snapshot=snapshot,result=json_value(result));db.add(run);db.flush()
    spec=StrategySpec.model_validate(snapshot['spec'])
    next_session=sessions_after(db,day,1)[0]
    prospective=day==completed_session(db) and datetime.combine(next_session,time(9),TZ)>now()
    result['prospective_signals']=prospective
    run.result=json_value(result)
    for row in ([r for r in result['rows'] if r['matched']][:spec.top_n] if prospective else []):
        values={'strategy_id':run.strategy_id,'version':run.version,'instrument_id':row['instrument']['id'],'signal_date':day,'snapshot':{'row':row,'spec':snapshot['spec'],'run_id':run.id}}
        db.execute(insert(StrategySignal).values(**values).on_conflict_do_nothing())
    return {'run_id':run.id,'matched':result['summary']['matched']}
