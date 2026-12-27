"""What a role may be given to read: this list and nothing else. Entries, net worth and holdings are not on it, and a role
has no way to ask for more; the program looks everything up before the model is asked.

`private` data is about the watchlist and the strategies of the person who owns the reports. A result that rests on it, or on
another result that does, is never put into the report of somebody else.
"""
import json
import re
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
HOLIDAY_PRIMARY={'cna_finance','fed_rss'}
HOLIDAY_SECONDARY_MAX=6
HOLIDAY_RULE_LIMIT=8
HOLIDAY_RULE_SECONDARY_MAX=2
LOTTERY_NEWS=re.compile(
    r'今彩\s*539|大樂透|威力彩|雙贏彩|大福彩|樂合彩|[34]星彩|BINGO\s*BINGO|賓果賓果'
    r'|統一發票.{0,12}(?:開獎|中獎|獎號)|(?:彩券|台彩|樂透).{0,12}(?:開獎|槓龜|頭獎|中獎)|頭獎.{0,8}槓龜|槓龜.{0,8}頭獎',
    re.I,
)
HOLIDAY_RELEVANT=re.compile(
    r'台股|美股|股市|指數|上市|上櫃|收盤|開盤|盤前|盤後|漲跌|外資|投信|自營商|法人|期貨|債市|殖利率|公債|匯率|美元|台幣|新台幣|日圓|人民幣|黃金|原油|油價'
    r'|聯準會|央行|利率|降息|升息|通膨|非農|就業|失業率|經濟|景氣|財經|財政|預算|債務|關稅|貿易|出口|進口|制裁|管制|供應鏈'
    r'|半導體|晶片|晶圓|封測|先進封裝|人工智慧|伺服器|資料中心|記憶體|面板|電動車|車用|機器人|雲端|電信|通訊|衛星|生技|製藥|航運|貨櫃|航空|能源|綠能|重電|電力|金融|銀行|保險|證券'
    r'|台積電|鴻海|聯發科|輝達|蘋果|微軟|谷歌|亞馬遜|特斯拉|超微|英特爾|博通|高通|艾司摩爾|三星'
    r'|營收|財報|獲利|股利|配息|資本支出|法說|董事會|併購|收購|投資|設廠|擴產|訂單|出貨|缺貨|漲價|庫存|裁員|掛牌|重訊|公告'
    r'|地緣|戰爭|衝突|停火|軍事|戒備|警戒|飛彈|襲擊|伊朗|伊拉克|中東|以巴|以色列|烏克蘭|俄烏|美中|中美|台海|紅海|運河'
    r'|(?<![A-Za-z])(?:ETF|ADR|Fed|CPI|PCE|GDP|PMI|CoWoS|AI|GPU|DRAM|HBM|PCB|Nvidia|Apple|Microsoft|Google|Amazon|Meta|Tesla|AMD|Intel|Broadcom|Qualcomm|ASML|EPS|IPO|OPEC|IMF|OECD)(?![A-Za-z])'
    r'|(?<![A-Za-z0-9])(?:5G|G7)(?![A-Za-z0-9])',
    re.I,
)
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


def is_primary_holiday_source(source):
    return (source or '').endswith('_announcements') or source in HOLIDAY_PRIMARY


def _round_robin(rows):
    """Interleave events by source bucket (all announcements together), newest first within each bucket."""
    buckets={}
    for row in rows:
        ev=row[0];key='announcements' if ev.source.endswith('_announcements') else ev.source
        buckets.setdefault(key,[]).append(row)
    out=[]
    while buckets:
        for key in list(buckets):
            out.append(buckets[key].pop(0))
            if not buckets[key]:del buckets[key]
    return out


def news(db,cutoff,limit=20,length=300,since=None,exclude=(),holiday=False):
    """The news of the last days, the same for every step that is given any: what came since the last close goes first, then
    every source in turn (all announcements are one), the newest first. The time is that of the news itself; when the source
    does not say, it is when we first saw it. So old news does not become new because it was downloaded late.
    When `since` is set (holiday digest), events first seen strictly after `since` (within NEWS_DAYS and not in `exclude`) are returned.
    When `holiday` is True, lottery results are excluded, announcements/finance/Fed are prioritized, and up to HOLIDAY_SECONDARY_MAX
    slots are reserved for market/macro/geopolitics-relevant international/tech news (unused slots go back to primary sources)."""
    at=func.coalesce(Event.published_at,Event.first_seen_at);mark=since or last_close(db,cutoff);fresh=case((at>=mark,1),else_=0)
    cond=[Event.first_seen_at<=cutoff,at<=cutoff,at>=cutoff-timedelta(days=NEWS_DAYS)]
    if since is not None:cond.append(Event.first_seen_at>since)
    if exclude:cond.append(Event.id.notin_(list(exclude)))
    if holiday:
        raw=list(db.execute(select(Event,at.label('at'),fresh.label('fresh')).where(*cond).order_by(fresh.desc(),at.desc(),Event.id).limit(max(limit*6,120))))
        primary=[];secondary=[]
        for row in raw:
            ev=row[0];title=ev.title or ''
            if LOTTERY_NEWS.search(title):continue
            if is_primary_holiday_source(ev.source):primary.append(row)
            elif HOLIDAY_RELEVANT.search(title+' '+brief(ev,200)):secondary.append(row)
        sec_picked=_round_robin(secondary)[:min(HOLIDAY_SECONDARY_MAX,limit)]
        pri_picked=_round_robin(primary)[:max(0,limit-len(sec_picked))]
        picked=pri_picked+sec_picked
        return [{'id':x.id,'type':'news','title':x.title,'summary':brief(x,length),'source':x.source,'url':x.url,'published_at' if x.published_at else 'received_at':when.astimezone(TAIPEI).isoformat(timespec='minutes'),'after_last_close':bool(new)} for x,when,new in picked]
    source=case((Event.source.like(ANNOUNCEMENTS),'announcements'),else_=Event.source)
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
