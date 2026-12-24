"""Exchange rates to TWD, and conversion of foreign-currency balances and transactions.

Source: FinMind `TaiwanExchangeRate` (Bank of Taiwan board rates; free, no key, has history).
A rate is the middle of the spot buy and sell price, or of the cash prices for currencies
without a spot quote. Weekends and holidays use the latest earlier day.

Nothing is ever converted at 1:1 by default: an amount without a rate is left out of totals
and reported as unconverted.
"""
from datetime import date,timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo
from sqlalchemy import select,func,case,exists
from sqlalchemy.dialects.postgresql import insert
from ...db import now
from ..ledger.models import LedgerAccount,LedgerTransaction
from .models import FxRate

BASE='TWD'
# Currencies the source quotes; anything else is refused at input rather than left unconverted.
CURRENCIES=('TWD','USD','JPY','EUR','CNY','HKD','GBP','AUD','CAD','CHF','SGD','KRW','THB','NZD','SEK','ZAR','MYR','IDR','PHP','VND')
URL='https://api.finmindtrade.com/api/v4/data'
SOURCE='finmind:TaiwanExchangeRate'
FIRST_DAY=date(2006,1,1)
STALE_DAYS=10
CENT=Decimal('0.01')
TZ=ZoneInfo('Asia/Taipei')

# TWD value of a ledger row for SQL sums; NULL (ignored by SUM) while no rate is known.
def twd(T=LedgerTransaction):return case((T.currency==BASE,T.amount),else_=T.amount_twd)


def local_day(moment):return moment.astimezone(TZ).date()


def rate(db,currency,day):
    """(rate, rate_day) for 1 unit of currency in TWD on or before `day`; falls forward to the
    first known rate for dates older than the history. (None, None) when unknown."""
    if currency==BASE:return Decimal(1),day
    row=db.scalar(select(FxRate).where(FxRate.currency==currency,FxRate.day<=day).order_by(FxRate.day.desc()).limit(1)) \
        or db.scalar(select(FxRate).where(FxRate.currency==currency,FxRate.day>day).order_by(FxRate.day).limit(1))
    return (Decimal(row.rate),row.day) if row else (None,None)


def convert(db,amount,source,target,day):
    if source==target:return Decimal(amount)
    a,_=rate(db,source,day);b,_=rate(db,target,day)
    return None if a is None or b is None else (Decimal(amount)*a/b).quantize(CENT)


def used_rates(db,currencies,day):
    out={}
    for code in sorted(set(currencies)-{BASE}):
        value,on=rate(db,code,day)
        out[code]={'rate':float(value) if value is not None else None,'date':on.isoformat() if on else None,'stale':bool(on and (day-on).days>STALE_DAYS)}
    return out


def needed(db):
    """{currency: first day wanted} across every ledger; no user is identified to the source."""
    first={}
    for code,start in db.execute(select(LedgerAccount.currency,func.min(LedgerAccount.opening_date)).where(LedgerAccount.currency!=BASE).group_by(LedgerAccount.currency)):first[code]=start
    for code,start in db.execute(select(LedgerTransaction.currency,func.min(LedgerTransaction.occurred_at)).where(LedgerTransaction.currency!=BASE).group_by(LedgerTransaction.currency)):
        first[code]=min(x for x in (first.get(code),local_day(start)) if x)
    recent=now().date()-timedelta(days=30)
    return {code:max(FIRST_DAY,min(start or recent,recent)-timedelta(days=STALE_DAYS)) for code,start in first.items()}


def parse(rows):
    out={}
    for row in rows:
        price=lambda kind:[Decimal(str(row.get(f'{kind}_{side}') or 0)) for side in ('buy','sell')]
        pair=next((p for p in (price('spot'),price('cash')) if min(p)>0),None)  # -99 / 0 = not quoted
        if pair:out[date.fromisoformat(str(row['date'])[:10])]=(sum(pair)/2).quantize(Decimal('0.00000001'))
    return out


def fetch(currency,start,http=None):
    from ...connectors import client
    params={'dataset':'TaiwanExchangeRate','data_id':currency,'start_date':start.isoformat()}
    if http is None:
        with client() as transport:response=transport.get(URL,params=params)
    else:response=http.get(URL,params=params)
    if response.is_error:raise ValueError(f'匯率來源回應 HTTP {response.status_code}')
    data=response.json().get('data')
    if not isinstance(data,list):raise ValueError('匯率來源格式無法解析')
    return parse(data)


def store(db,currency,rates):
    for day,value in rates.items():
        db.execute(insert(FxRate).values(currency=currency,day=day,rate=value,source=SOURCE,fetched_at=now())
            .on_conflict_do_update(index_elements=['currency','day'],set_={'rate':value,'source':SOURCE,'fetched_at':now()}))


def fill_missing(db,limit=2000):
    """Convert transactions recorded before their rate was known."""
    T=LedgerTransaction;done=0
    for tx in db.scalars(select(T).where(T.currency!=BASE,T.amount_twd.is_(None)).order_by(T.occurred_at.desc()).limit(limit).with_for_update(skip_locked=True)):
        value=convert(db,tx.amount,tx.currency,BASE,local_day(tx.occurred_at))
        if value is not None:tx.amount_twd=value;done+=1
    return done


def sync(db,http=None):
    """Fetch what the ledgers need; a currency that fails keeps its last known rates."""
    result={}
    for code,start in needed(db).items():
        low,high=db.execute(select(func.min(FxRate.day),func.max(FxRate.day)).where(FxRate.currency==code)).one()
        begin=high-timedelta(days=3) if high and low<=start+timedelta(days=STALE_DAYS) else start
        try:rates=fetch(code,begin,http)
        except Exception as exc:
            result[code]={'error':str(exc) if isinstance(exc,ValueError) else type(exc).__name__};continue
        store(db,code,rates);result[code]={'days':len(rates)} if rates else {'error':'來源沒有這個幣別'}
    db.flush()
    return {'currencies':result,'converted_transactions':fill_missing(db)}


def pending(db):
    T=LedgerTransaction
    return db.scalar(select(exists().where(T.currency!=BASE,T.amount_twd.is_(None))))


def check(currency):
    if currency not in CURRENCIES:raise ValueError('不支援的幣別：'+str(currency)+'（可用：'+'、'.join(CURRENCIES)+'）')
    return currency


def sync_soon(db,user_id=None):
    from ...workflows import enqueue
    enqueue(db,'fx_sync',{'user_id':user_id} if user_id else {},queue='ledger',priority=15,dedup_key='fx_sync:'+now().strftime('%Y%m%d%H%M'))
