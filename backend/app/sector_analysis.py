"""Market-wide industry evidence, independent of the user's watchlist."""
from datetime import timedelta
from zoneinfo import ZoneInfo
from sqlalchemy import select,func,and_,or_
from .db import now
from .models import Instrument,Bar,Fact,Event
from .data import number,parse_date,json_value
from .research_context import industry_map,industry


THEMES={'半導體業':['半導體','晶片','台積電','聯發科','輝達','nvidia','semiconductor'],
        '電腦及週邊設備業':['伺服器','電腦','鴻海','廣達','緯創','緯穎'],
        '電子零組件業':['pcb','載板','被動元件','連接器'],
        '金融保險業':['銀行','金控','保險'],
        '航運業':['航運','貨櫃','運價','航空'],
        '鋼鐵工業':['鋼鐵','鋼價'],
        '油電燃氣業':['石油','油價','天然氣','能源'],
        '全球／總經':['關稅','利率','央行','fed','聯準會','通膨','匯率','戰爭','出口管制']}


def event_industries(event,instruments,mapping):
    result=set()
    for inst in instruments:
        if inst.id in event.tags or (len(inst.name)>=2 and inst.name in event.title):result.add(industry(inst,mapping))
    title=event.title.lower()
    result.update(name for name,words in THEMES.items() if any(word.lower() in title for word in words))
    return sorted(result) or ['全球／其他']


def institutional_row(payload,market):
    """Normalize official net shares. Missing values remain unknown, never zero."""
    row={str(k).replace(' ','').lower():v for k,v in payload.items()}
    def get(*keys):
        for key in keys:
            value=number(row.get(key.replace(' ','').lower()))
            if value is not None:return int(value)
        return None
    if market=='TWSE':
        foreign=get('外陸資買賣超股數(不含外資自營商)','外資及陸資買賣超股數(不含外資自營商)')
        fd=get('外資自營商買賣超股數')
        if foreign is not None and fd is not None:foreign+=fd
        trust=get('投信買賣超股數');dealer=get('自營商買賣超股數');total=get('三大法人買賣超股數')
    else:
        foreign=get('ForeignInvestorsIncludeMainlandAreaInvestors-Difference')
        if foreign is None:
            foreign=get('Foreign Investors include Mainland Area Investors (Foreign Dealers excluded)-Difference')
            fd=get('ForeignDealers-Difference')
            if foreign is not None and fd is not None:foreign+=fd
        trust=get('SecuritiesInvestmentTrustCompanies-Difference');dealer=get('Dealers-Difference','Dealers-TotalDifference')
        if dealer is None:
            buy=get('Dealers-TotalBuy');sell=get('Dealers-TotalSell')
            if buy is not None and sell is not None:dealer=buy-sell
        total=get('TotalDifference')
    if total is None and all(x is not None for x in (foreign,trust,dealer)):total=foreign+trust+dealer
    return {'foreign_net_shares':foreign,'trust_net_shares':trust,'dealer_net_shares':dealer,'total_net_shares':total}


def market_industries(db,cutoff=None):
    cutoff=cutoff or now();day=cutoff.astimezone(ZoneInfo('Asia/Taipei')).date()
    instruments=list(db.scalars(select(Instrument).where(Instrument.market.in_(['TWSE','TPEX']),Instrument.kind=='stock')))
    mapping=industry_map(db,cutoff);ids=[x.id for x in instruments]
    versions=select(Bar).where(Bar.instrument_id.in_(ids),Bar.ingested_at<=cutoff,Bar.date<=day,Bar.date>=day-timedelta(days=45))
    latest=versions.distinct(Bar.instrument_id,Bar.date).order_by(Bar.instrument_id,Bar.date,Bar.ingested_at.desc(),Bar.id.desc()).subquery()
    ranked=select(latest,func.row_number().over(partition_by=latest.c.instrument_id,order_by=latest.c.date.desc()).label('recency')).subquery()
    bars={}
    for row in db.execute(select(ranked).where(ranked.c.recency<=2)).mappings():bars.setdefault(row['instrument_id'],[]).append(row)
    for rows in bars.values():rows.sort(key=lambda r:r['date'],reverse=True)
    sessions={}
    for inst in instruments:
        if inst.id in bars:sessions[inst.market]=max(sessions.get(inst.market,bars[inst.id][0]['date']),bars[inst.id][0]['date'])
    session_dates={s.isoformat() for s in sessions.values()}
    want=[Fact.dataset=='institutional_flows']
    if session_dates:want.append(and_(Fact.dataset=='stock_trading',or_(Fact.payload['date'].astext.in_(session_dates),Fact.payload['Date'].astext.in_(session_dates))))
    chip={};trading={};chip_dates={}
    for dataset,iid,source,payload in db.execute(select(Fact.dataset,Fact.instrument_id,Fact.source,Fact.payload).where(Fact.ingested_at<=cutoff,Fact.ingested_at>=cutoff-timedelta(days=45),Fact.instrument_id.is_not(None),or_(*want)).order_by(Fact.ingested_at,Fact.id)).yield_per(1000):
        try:d=parse_date(payload.get('date') or payload.get('Date'))
        except (ValueError,TypeError,AttributeError):continue
        if d>day:continue
        market=iid.split(':')[0]
        if dataset=='stock_trading':
            if d==sessions.get(market):trading[(iid,d)]=(source,number(payload.get('turnover_twd')))
        else:
            chip_dates[market]=max(chip_dates.get(market,d),d)
            if d==sessions.get(market):chip[(iid,d)]=(source,institutional_row(payload,market))
    events=list(db.scalars(select(Event).where(Event.first_seen_at<=cutoff,Event.first_seen_at>=cutoff-timedelta(days=7),(Event.published_at<=cutoff)|Event.published_at.is_(None)).order_by(Event.first_seen_at.desc()).limit(100)))
    event_rows=[];by_sector={}
    for event in events:
        sectors=event_industries(event,instruments,mapping)
        item={'id':event.id,'title':event.title,'summary':event.summary[:250],'source':event.source,'url':event.url,'published_at':event.published_at,'industries':sectors}
        event_rows.append(item)
        for name in sectors:by_sector.setdefault(name,[]).append(item)
    groups={};stocks=[];sources=set();excluded=0
    for inst in instruments:
        rows=bars.get(inst.id,[])
        if not rows or rows[0]['date']!=sessions.get(inst.market):excluded+=1;continue
        bar=rows[0];close=float(bar['close']);change=close/float(rows[1]['close'])-1 if len(rows)>1 else None
        name=industry(inst,mapping);s=sessions[inst.market]
        trading_fact=trading.get((inst.id,s));chip_fact=chip.get((inst.id,s))
        turnover=trading_fact[1] if trading_fact else None
        net=chip_fact[1] if chip_fact else {}
        total=net.get('total_net_shares');value=total*close if total is not None else None
        row={'id':inst.id,'code':inst.code,'name':inst.name,'industry':name,'date':s.isoformat(),'close':close,'change':change,'turnover_twd':turnover,'institutional_net_estimate_twd':value,'chip':net}
        stocks.append(row);sources.add(bar['source'])
        if trading_fact:sources.add(trading_fact[0])
        if chip_fact:sources.add(chip_fact[0])
        group=groups.setdefault(name,{'industry':name,'stocks':0,'changes':[],'advancers':0,'decliners':0,'unchanged':0,'turnover_twd':0,'turnover_covered':0,'chip_covered':0,'institutional_net_estimate_twd':0,'foreign_net_estimate_twd':0,'trust_net_estimate_twd':0,'dealer_net_estimate_twd':0,'dates':set()})
        group['stocks']+=1;group['dates'].add(s.isoformat())
        if change is not None:
            group['changes'].append(change);group['advancers' if change>0 else 'decliners' if change<0 else 'unchanged']+=1
        if turnover is not None:group['turnover_twd']+=turnover;group['turnover_covered']+=1
        if total is not None:
            group['chip_covered']+=1;group['institutional_net_estimate_twd']+=value
            for key in ('foreign','trust','dealer'):
                n=net.get(key+'_net_shares')
                if n is not None:group[key+'_net_estimate_twd']+=n*close
    total_turnover=sum(g['turnover_twd'] for g in groups.values())
    result=[]
    for group in groups.values():
        changes=group.pop('changes');group['dates']=sorted(group['dates']);group['change']=sum(changes)/len(changes) if changes else None
        group['comparable_stocks']=len(changes);group['turnover_share']=group['turnover_twd']/total_turnover if total_turnover else None
        if not group['turnover_covered']:group['turnover_twd']=None
        if not group['chip_covered']:
            for key in ('institutional','foreign','trust','dealer'):group[key+'_net_estimate_twd']=None
        group['news']=by_sector.get(group['industry'],[])[:5];group['news_count']=len(by_sector.get(group['industry'],[]))
        result.append(group)
    result.sort(key=lambda x:x['turnover_twd'] or 0,reverse=True)
    amounts={};amount_dates={}
    for fact in db.scalars(select(Fact).where(Fact.dataset=='market_institutional_amounts',Fact.ingested_at<=cutoff).order_by(Fact.ingested_at,Fact.id)):
        raw=fact.payload;market=raw.get('market')
        if market not in ('TWSE','TPEX'):continue
        try:d=parse_date(raw.get('date') or raw.get('Date'))
        except (ValueError,TypeError):continue
        if d>day:continue
        investor=raw.get('單位名稱') or raw.get('Investor')
        net=number(raw.get('買賣差額') if market=='TWSE' else raw.get('Net'))
        if not investor or net is None:continue
        amounts[(market,d,str(investor))]={'market':market,'date':d.isoformat(),'investor':str(investor),'net_twd':net,'source':fact.source}
        amount_dates[market]=max(amount_dates.get(market,d),d)
    market_amounts=[v for (m,d,i),v in amounts.items() if d==amount_dates[m]]
    return json_value({'as_of':cutoff,'scope':'all_market','sessions':sessions,'chip_sessions':chip_dates,'industries':result,'stocks':stocks,'events':event_rows[:30],
        'market_institutional_amounts':market_amounts,
        'coverage':{'universe':len(instruments),'priced':len(stocks),'excluded_stale_or_missing':excluded,'turnover':sum(g['turnover_covered'] for g in result),'institutional':sum(g['chip_covered'] for g in result)},
        'source_ids':sorted(sources),
        'methodology':['範圍為上市櫃普通股，不含 ETF、權證及示範商品；無自選股仍分析全市場。','產業漲跌為可比較樣本等權平均，不是官方產業指數。','成交額與成交比重代表交易熱度，不等於資金淨流入。','法人資金方向以官方淨買賣股數乘同日收盤價估算，非實際買賣金額；日期不符時不估算。','缺漏保留空值；各市場與籌碼的資料日期分開呈現。']})
