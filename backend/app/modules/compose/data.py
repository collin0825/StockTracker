"""What a role may be given to read: this list and nothing else. Entries, net worth and holdings are not on it, and a role
has no way to ask for more; the program looks everything up before the model is asked.

`private` data is about the watchlist and the strategies of the person who owns the reports. A result that rests on it, or on
another result that does, is never put into the report of somebody else.
"""
import json
from datetime import datetime,time,timedelta
from typing import NamedTuple
from zoneinfo import ZoneInfo
from sqlalchemy import case,func,select
from ...data import digest,number
from ...evidence import in_turn
from ...models import Event,Fact

TAIPEI=ZoneInfo('Asia/Taipei')
CLOSE=time(13,30)
NEWS_DAYS=7
NO_NEWS='沒有新的新聞'
MARKET={'TWSE':'上市','TPEX':'上櫃'}
ANNOUNCEMENTS='%_announcements'
FIGURES={'income_statement':{'eps':('基本每股盈餘（元）','基本每股盈餘(元)','基本每股盈餘','EPS','eps'),'net_income':('本期淨利（淨損）','本期淨利(淨損)')}}


class Data(NamedTuple):
    id:str
    name:str
    about:str
    private:bool=False


DATA=(
    Data('market','大盤','加權指數最近的收盤，以及三大法人整體買賣金額'),
    Data('industries','產業漲跌','各產業的平均漲跌、漲跌家數與成交熱度'),
    Data('flows','籌碼流向','外資、投信、自營商整體與各產業的買賣方向（估算）'),
    Data('global','美股與總經（含利率、匯率）','美股收盤、美國公債利率、美元兌台幣與油價'),
    Data('news','新聞與公告','7 天內的新聞與公司公告標題、摘要，上一個交易日收盤之後的排在前面'),
    Data('watchlist','自選股','你的自選股最近的收盤與漲跌',True),
    Data('fundamentals','營收與財報','自選股與策略候選股的最近月營收與每股盈餘',True),
    Data('candidates','策略候選','每套啟用的策略這次選出的前幾檔與理由',True),
)
BY_ID={x.id:x for x in DATA}


def names(*codes):return '、'.join(BY_ID[x].name for x in codes)   # the same data has the same name everywhere


KINDS={'industries':('industry',),'global':('us_market','macro'),'watchlist':('watch',),'candidates':('strategy_candidate',)}


def private(codes):return any(BY_ID[x].private for x in codes if x in BY_ID)


def _current(analysis,market,day):
    """Whether something is about the last session prices are known for. A model takes everything it is given for the present."""
    return str(day)>=str(analysis['sessions'].get(market) or '')


def whole_market(analysis,index):
    """The market as a whole for a model: the index (an item or None) and what the institutions did in all. What is older than
    the last prices stays out, and by type of item a line says so, without the date: a model must not repeat figures."""
    items=[];old={};markets={}
    if index:
        if _current(analysis,'TWSE',index['content']['date']):items.append(index)
        else:old['market']=['加權指數不是最新交易日的，沒有交給 AI']
    for x in analysis.get('market_institutional_amounts',[]):markets.setdefault((x['market'],x['date']),{})[x['investor']]=x['net_twd']
    for (market,day),amounts in markets.items():
        if _current(analysis,market,day):items.append({'id':f'institutions:{market}:{day}','type':'institutions','content':{'market':MARKET.get(market,market),'date':day,'net_buy_twd':amounts}})
        else:old.setdefault('institutions',[]).append(MARKET.get(market,market)+'三大法人總額不是最新交易日的，沒有交給 AI')
    return items,old


def _flows(analysis):
    known=sorted((x for x in analysis['industries'] if x['institutional_net_estimate_twd'] is not None),key=lambda x:x['institutional_net_estimate_twd'])
    picked=known if len(known)<=8 else known[-4:][::-1]+known[:4]
    return [{'id':'flow:'+digest(x['industry'])[:12],'type':'industry_flow','content':{'industry':x['industry'],'dates':x['dates'],**{k:x[k+'_net_estimate_twd'] for k in ('institutional','foreign','trust','dealer')},'estimated':True}} for x in picked]


def brief(event,length=200):
    """An announcement is kept as the row it came in; only its explanation is worth reading here."""
    text=event.summary or ''
    if text.startswith('{'):
        try:row=json.loads(text);text=str(row.get('說明') or row.get('Description') or '')
        except (ValueError,AttributeError):text=''
    return ' '.join(text.split())[:length]


def last_close(db,cutoff):
    """When the last trading day before the day of the report ended. What came after that is new to its reader."""
    from ...workflows import is_trading_day
    day=cutoff.astimezone(TAIPEI).date()-timedelta(days=1)
    while not is_trading_day(db,day):day-=timedelta(days=1)
    return datetime.combine(day,CLOSE,TAIPEI)


def occasion(db,cutoff):
    """What a model has to know to tell new from old."""
    day=cutoff.astimezone(TAIPEI);return {'date':day.date().isoformat(),'weekday':'星期'+'一二三四五六日'[day.weekday()],'last_close':f'{last_close(db,cutoff):%Y-%m-%d %H:%M}'}


def news(db,cutoff,limit=20,length=300,since=None,exclude=()):
    """The news of the last days, the same for every step that is given any: what came since the last close goes first, then
    every source in turn (all announcements are one), the newest first. The time is that of the news itself; when the source
    does not say, it is when we first saw it. So old news does not become new because it was downloaded late.
    When `since` is set (holiday digest), only events strictly newer than `since` and not in `exclude` are returned."""
    at=func.coalesce(Event.published_at,Event.first_seen_at);mark=since or last_close(db,cutoff);fresh=case((at>=mark,1),else_=0)
    source=case((Event.source.like(ANNOUNCEMENTS),'announcements'),else_=Event.source)
    floor=max(since,cutoff-timedelta(days=NEWS_DAYS)) if since else cutoff-timedelta(days=NEWS_DAYS)
    cond=[Event.first_seen_at<=cutoff,at<=cutoff,at>floor if since else at>=floor]
    if exclude:cond.append(Event.id.notin_(list(exclude)))
    known=select(Event.id,at.label('at'),fresh.label('fresh'),func.row_number().over(partition_by=(fresh,source),order_by=(at.desc(),Event.id)).label('turn')).where(*cond).subquery()
    rows=db.execute(select(Event,known.c.at,known.c.fresh).join(known,known.c.id==Event.id).order_by(known.c.fresh.desc(),known.c.turn,known.c.at.desc(),Event.id).limit(limit))
    return [{'id':x.id,'type':'news','title':x.title,'summary':brief(x,length),'source':x.source,'url':x.url,'published_at' if x.published_at else 'received_at':when.astimezone(TAIPEI).isoformat(timespec='minutes'),'after_last_close':bool(new)} for x,when,new in rows]


def _fundamentals(db,cutoff,stocks,limit=10):
    out=[]
    for iid,name in list(stocks.items())[:limit]:
        facts={};content={'instrument':iid.split(':')[-1]+' '+name}
        for x in db.scalars(select(Fact).where(Fact.instrument_id==iid,Fact.dataset.in_(('monthly_revenue','income_statement')),Fact.ingested_at<=cutoff,Fact.ingested_at>=cutoff-timedelta(days=200)).order_by(Fact.ingested_at,Fact.id)):facts[x.dataset]=x
        if x:=facts.get('monthly_revenue'):
            p=x.payload;first=lambda *keys:next((v for k in keys if (v:=number(p.get(k))) is not None),None)
            content['monthly_revenue']={'month':p.get('資料年月') or p.get('month') or '','change_on_year_percent':first('revenue_yoy','營業收入-去年同月增減(%)','去年同月增減(%)'),'change_on_month_percent':first('營業收入-上月比較增減(%)','上月比較增減(%)'),'total_change_on_year_percent':first('累計營業收入-前期比較增減(%)','前期比較增減(%)')}
        if x:=facts.get('income_statement'):
            p=x.payload;content['quarter']={'year':p.get('年度') or p.get('Year') or '','quarter':p.get('季別') or p.get('Season') or '',**{k:next((v for a in names if (v:=number(p.get(a))) is not None),None) for k,names in FIGURES['income_statement'].items()}}
        if len(content)>1:out.append({'id':'fundamentals:'+iid,'type':'fundamentals','content':content})
    return out


def collect(db,cutoff,user_id,codes):
    """The items for a role that may read `codes`, and what is missing because there is nothing or nothing new."""
    from ...workflows import gather
    found=gather(db,cutoff,user_id);of=lambda *kinds:[x for x in found.items if x['type'] in kinds];groups=[]
    for code in (x.id for x in DATA if x.id in codes):
        if code=='market':groups.append(of('market')+([] if 'flows' in codes else of('institutions')))
        elif code=='flows':groups.append(of('institutions')+_flows(found.analysis))
        elif code=='news':groups.append(news(db,cutoff,length=200))
        elif code=='fundamentals':
            stocks={x['instrument']['id']:x['instrument']['name'] for x in found.snapshots}|{x['content']['instrument']['id']:x['content']['instrument']['name'] for x in of('strategy_candidate')}
            groups.append(_fundamentals(db,cutoff,stocks))
        else:groups.append(of(*KINDS[code]))
    told=[*(['market'] if 'market' in codes else []),*(['institutions'] if {'market','flows'}&set(codes) else []),*(['news'] if 'news' in codes else [])]
    return list({x['id']:x for g in groups for x in g}.values()),[line for kind in told for line in found.old.get(kind,[])]
