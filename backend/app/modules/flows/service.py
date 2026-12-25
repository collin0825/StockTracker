"""Which days are still to be fetched, and what the page says about the days that are there."""
import threading
from datetime import timedelta
from zoneinfo import ZoneInfo
from sqlalchemy import select,func
from ...db import now
from ...models import Bar,Instrument,Job,Source
from ...connectors import config_adapter
from . import calc
from .calc import SHORT,STREAK,WINDOW
from .models import InstitutionalTrade as T
from .sources import FRESH,HISTORY

MARKETS=('TWSE','TPEX')
DAYS=60                  # trading days that are kept complete
SPACING=20               # seconds between two requests to the same exchange
LOOK_BACK=150            # calendar days in which the last trading days are looked for
READY_HOUR=17            # the lists of a day are out by then
WHO={'total':'三大法人','foreign':'外資','trust':'投信'}
QUADRANTS={'buying_more':'加速買進','buying_less':'買勢放緩','selling_less':'賣壓減輕','selling_more':'加速賣出','buying_on':'持續買進','selling_on':'持續賣出','flat':'沒有買賣超'}
LISTED=30                # of each list of stocks
TOP=5                    # stocks named for each group
SAME={'金融業':'金融保險業'}   # the two exchanges name it differently
NOTES=['金額是「買賣超股數 × 當天收盤價」的估算，不是實際成交金額。','外資包含陸資與外資自營商；三大法人是外資、投信和自營商的合計。','只包含上市、上櫃普通股，不含 ETF 與權證。產業依證交所與櫃買中心的分類。',
    '這是已經發生的買賣整理，不是投資建議，也不代表之後的走勢。']


def today():return now().astimezone(ZoneInfo('Asia/Taipei'))
def market_of(iid):return iid.split(':')[0]


# ---------- days ----------

def priced_days(db,since):
    """{market: days on which that market has closing prices}: the trading days, without asking a calendar."""
    found={m:{} for m in MARKETS}
    for market,day,n in db.execute(select(Instrument.market,Bar.date,func.count(Bar.instrument_id.distinct())).join(Instrument,Instrument.id==Bar.instrument_id).where(Bar.date>=since,Instrument.kind=='stock',Instrument.market.in_(MARKETS)).group_by(Instrument.market,Bar.date)):found[market][day]=n
    # One watched stock can be ahead of the rest of its market; a day counts when most of the market is there.
    return {m:{d for d,n in days.items() if n*2>=max(days.values())} for m,days in found.items()}


def flow_days(db,since):
    found={m:set() for m in MARKETS};market=func.split_part(T.instrument_id,':',1)
    for m,day in db.execute(select(market,T.date).where(T.date>=since).group_by(market,T.date)):found.setdefault(m,set()).add(day)
    return found


def sessions(db,markets=MARKETS):
    """The newest unbroken trading days with prices and flows of all these markets, and the day that is missing before them."""
    since=today().date()-timedelta(days=LOOK_BACK);priced,flows=priced_days(db,since),flow_days(db,since)
    calendar=set().union(*(priced[m] for m in markets));covered=set.intersection(*(priced[m]&flows[m] for m in markets))
    days,gap=calc.unbroken(calendar,covered);return days[-DAYS:],gap if len(days)<DAYS else None


def plan(db,days=DAYS):
    """Queue what is missing, newest first and slowly. Days that are there are not fetched again, except the last one
    once more on the next day: exchanges correct a list in the evening. Safe to call as often as one likes."""
    from ...workflows import enqueue,is_trading_day
    local=today();day=local.date();since=day-timedelta(days=LOOK_BACK);priced,have=priced_days(db,since),flow_days(db,since);jobs=[]
    for source in db.scalars(select(Source).where(Source.enabled.is_(True)).order_by(Source.id)):
        market=HISTORY.get(config_adapter(source))
        if not market:continue
        # Prices of the last days may still be missing, or never come (a holiday the calendar does not know).
        recent={day-timedelta(days=n) for n in range(0 if local.hour>=READY_HOUR else 1,FRESH)};recent={d for d in recent if is_trading_day(db,d)}
        wanted=set(sorted(priced[market],reverse=True)[:days])|recent;missing=[(d,f'flow-day:{source.id}:{d}'+(f':{day}' if d in recent else '')) for d in sorted(wanted-have[market],reverse=True)]
        last=max(have[market],default=None)
        if last and day>last>=day-timedelta(days=FRESH):missing.append((last,f'flow-day:{source.id}:{last}:again'))
        for n,(d,key) in enumerate(missing):
            job=enqueue(db,'source_sync',{'source_id':source.id,'date':d.isoformat()},queue='data',priority=55 if d in recent else 65,dedup_key=key)
            if job.status in ('failed','cancelled','expired') and job.updated_at.astimezone(ZoneInfo('Asia/Taipei')).date()<day:job.status='pending';job.attempts=0;job.scheduled_at=now()
            if job.status=='pending':job.scheduled_at=max(job.scheduled_at,now()+timedelta(seconds=n*SPACING));jobs.append(job.id)
    return jobs


def progress(db):
    """How the filling goes, for the page: counts only."""
    rows=db.execute(select(Job.status,func.count()).where(Job.dedup_key.like('flow-day:%'),Job.updated_at>=now()-timedelta(days=2)).group_by(Job.status)).all();n=dict(rows)
    return {'waiting':n.get('pending',0)+n.get('running',0),'failed':n.get('failed',0)+n.get('expired',0)}


# ---------- the market ----------

class Board:
    """Everything the page is made of, worked out once for a state of the data."""
    def __init__(self,db):
        self.days,self.gap=sessions(db);self.window=self.days[-WINDOW:];self.stocks={};self.unpriced=0
        if not self.window:return
        first,last=self.window[0],self.window[-1];at={d:i for i,d in enumerate(self.window)};n=len(self.window)
        from ...research_context import industry_map
        names={i:(code,name) for i,code,name in db.execute(select(Instrument.id,Instrument.code,Instrument.name).where(Instrument.kind=='stock',Instrument.market.in_(MARKETS)))};industries=industry_map(db)
        closes={}
        newest=select(Bar.instrument_id,Bar.date,Bar.close).where(Bar.date.between(first-timedelta(days=15),last)).distinct(Bar.instrument_id,Bar.date).order_by(Bar.instrument_id,Bar.date,Bar.ingested_at.desc(),Bar.id.desc())
        for iid,day,close in db.execute(newest):
            if iid not in names:continue
            row=closes.setdefault(iid,[None]*n)
            if day in at:row[at[day]]=float(close)
            elif day<first and (row[0] is None):row[0]=float(close)   # the last price before the window
        for iid,day,foreign,trust,total in db.execute(select(T.instrument_id,T.date,T.foreign_net,T.trust_net,T.total_net).where(T.date.between(first,last))):
            if iid not in names or day not in at:continue
            shares=self.stocks.setdefault(iid,{'shares':{k:[0]*n for k in WHO}})['shares']
            for k,v in (('foreign',foreign),('trust',trust),('total',total)):shares[k][at[day]]=v
        for iid in list(self.stocks):
            x=self.stocks[iid];x['amounts']={k:calc.values(v,closes.get(iid,[None]*n)) for k,v in x['shares'].items()}
            if any(v is None for v in x['amounts'].values()):del self.stocks[iid];self.unpriced+=1;continue   # no price at all: not guessed
            sector=industries.get(iid,'產業未分類');x.update(id=iid,code=names[iid][0],name=names[iid][1],groups=[('industry',SAME.get(sector,sector))])   # a list: a stock may later belong to themes as well

    def line(self,x,**more):return {'id':x['id'],'code':x['code'],'name':x['name'],'industry':x['groups'][0][1],**more}

    def grouped(self,who,kind='industry'):
        members={}
        for x in self.stocks.values():
            for k,name in x['groups']:
                if k==kind:members.setdefault(name,[]).append(x)
        out=[]
        for name,found in members.items():
            daily=[sum(day) for day in zip(*(x['amounts'][who] for x in found))];s=calc.summary(daily);top=sorted(found,key=lambda x:-abs(sum(x['amounts'][who][-SHORT:])))[:TOP]
            out.append({'id':f'{kind}:{name}','name':name,'kind':kind,'stocks':len(found),**s,'quadrant':calc.quadrant(s['sum5'],s['strength']),'daily':daily,
                'top':[self.line(x,sum5=sum(x['amounts'][who][-SHORT:]),shares5=sum(x['shares'][who][-SHORT:])) for x in top if any(x['shares'][who][-SHORT:])]})
        return sorted(out,key=lambda g:-abs(g['sum5']))

    def together(self):
        """Foreign investors and investment trusts on the same side over the last days."""
        buy,sell=[],[]
        for x in self.stocks.values():
            f,t=(sum(x['shares'][k][-SHORT:]) for k in ('foreign','trust'))
            if f*t<=0:continue
            a,b=(sum(x['amounts'][k][-SHORT:]) for k in ('foreign','trust'));(buy if f>0 else sell).append(self.line(x,foreign5=a,trust5=b,both5=a+b))
        return {'buy':sorted(buy,key=lambda r:-r['both5'])[:LISTED],'sell':sorted(sell,key=lambda r:r['both5'])[:LISTED]}

    def runs(self,who):
        """On the same side every day until now, for three days or more."""
        buy,sell=[],[]
        for x in self.stocks.values():
            n=calc.streak(x['shares'][who])
            if abs(n)>=STREAK:(buy if n>0 else sell).append(self.line(x,days=abs(n),amount=sum(x['amounts'][who][-abs(n):]),shares=sum(x['shares'][who][-abs(n):])))
        return {'buy':sorted(buy,key=lambda r:-r['amount'])[:LISTED],'sell':sorted(sell,key=lambda r:r['amount'])[:LISTED]}


_lock=threading.Lock();_kept={}


def board(db):
    """Kept in memory until a new day, a correction or new prices arrive."""
    key=(db.scalar(select(func.max(T.ingested_at))),db.scalar(select(func.count()).select_from(T)),db.scalar(select(func.max(Bar.id))),today().date())
    with _lock:
        if _kept.get('key')!=key:_kept.update(key=key,board=Board(db))
        return _kept['board']


def market(db,who):
    b=board(db);have=len(b.days);ready=have>=WINDOW
    return {'who':who,'who_name':WHO[who],'sessions':{'have':have,'need':WINDOW,'missing':max(0,WINDOW-have),'ready':ready,'first':b.window[0] if b.window else None,'last':b.days[-1] if b.days else None,'gap':b.gap,'dates':b.window},
        'short':SHORT,'streak':STREAK,'groups':b.grouped(who) if ready else [],'together':b.together() if have>=SHORT else {'buy':[],'sell':[]},'runs':b.runs(who) if have>=STREAK else {'buy':[],'sell':[]},
        'stocks':len(b.stocks),'unpriced':b.unpriced,'progress':progress(db),'quadrants':QUADRANTS,'notes':NOTES}


# ---------- one stock ----------

def stock(db,iid,shown=WINDOW):
    inst=db.get(Instrument,iid)
    if not inst:raise ValueError('找不到商品')
    if inst.market not in MARKETS or inst.kind not in ('stock','etf'):return {'supported':False,'rows':[],'message':'只有上市、上櫃的股票與 ETF 有三大法人買賣超。'}
    days,gap=sessions(db,(inst.market,));window=days[-shown:];found={}
    if window:found={x.date:x for x in db.scalars(select(T).where(T.instrument_id==iid,T.date>=window[0]))}
    keys={'foreign':'foreign_net','trust':'trust_net','dealer':'dealer_net','total':'total_net'}
    nets={k:[getattr(found[d],c) if d in found else 0 for d in window] for k,c in keys.items()}   # not on a published list: nobody of them traded it
    closes=dict(db.execute(select(Bar.date,Bar.close).where(Bar.instrument_id==iid,Bar.date>=window[0]).distinct(Bar.date).order_by(Bar.date,Bar.ingested_at.desc(),Bar.id.desc())).all()) if window else {}
    rows=[{'date':d,'close':float(closes[d]) if d in closes else None,'listed':d in found,**{k:nets[k][i] for k in keys}} for i,d in enumerate(window)]
    return {'supported':True,'rows':rows[::-1],'sessions':{'have':len(days),'need':shown,'missing':max(0,shown-len(days)),'last':days[-1] if days else None,'gap':gap},
        'summary':{k:{'sum5':sum(v[-SHORT:]) if len(v)>=SHORT else None,'sum20':sum(v[-WINDOW:]) if len(v)>=WINDOW else None,'streak':calc.streak(v)} for k,v in nets.items()},'progress':progress(db)}
