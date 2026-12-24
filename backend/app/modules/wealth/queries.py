"""Read-only finance queries shared by the dashboard, the AI advisor tools and MCP.

Every function returns plain JSON-able data, and every number a model may quote comes
from here, never from the model. Paper-trading accounts are reported separately and are
not part of net worth.
"""
import math
from datetime import date,datetime,time,timedelta
from decimal import Decimal,ROUND_FLOOR
from zoneinfo import ZoneInfo
from sqlalchemy import select,func,case,and_,or_,null
from ...db import now
from ...data import public,json_value
from ...models import Instrument,PaperAccount,Position,MarketQuote,Bar
from ...core.models import Space,SpaceMember
from ..ledger.access import View
from ..ledger.models import AccountGrant,AccountOwner,LedgerAccount,LedgerTransaction,Category,TransactionLink
from .models import Holding,NetWorthSnapshot
from . import fx

TZ=ZoneInfo('Asia/Taipei')
D0=Decimal('0')
FEE_RATE=Decimal('0.001425')
MIN_FEE=Decimal('20')


def money(v):return float(Decimal(v or 0).quantize(Decimal('0.01')))


def today():return now().astimezone(TZ).date()


def month_range(month=None):
    if month:
        y,m=(int(x) for x in month.split('-'));start=date(y,m,1)
    else:start=today().replace(day=1)
    end=(start.replace(day=28)+timedelta(days=4)).replace(day=1)-timedelta(days=1)
    return start,end


def bounds(start,end):return datetime.combine(start,time.min,TZ),datetime.combine(end,time.max,TZ)


def parse_day(value,default):
    if value in (None,''):return default
    return value if isinstance(value,date) else date.fromisoformat(str(value)[:10])


# ---------- Accounts and net worth ----------

def visible(space_id,hidden=()):
    """Transactions of a space, without those of accounts this person may not look into."""
    T=LedgerTransaction;own=T.space_id==space_id
    return and_(own,*[or_(c.is_(None),c.not_in(hidden)) for c in (T.account_id,T.counter_account_id)]) if hidden else own


def counted():
    """TWD value of a row as spending of its ledger: all of it, or only one's own part once it was shared with a household."""
    T=LedgerTransaction;own=select(TransactionLink.own_amount).where(TransactionLink.origin_tx_id==T.id).scalar_subquery()
    return func.round(fx.twd()*func.coalesce(own/T.amount,1),2)


def balance_row(db,a,as_of):
    """One account with its balance, from every transaction of the space it belongs to."""
    T=LedgerTransaction;cutoff=datetime.combine(as_of,time.max,TZ)
    def sums(column):
        """Totals per direction in the account's own currency, plus how many rows had no exchange rate."""
        q=select(T.direction).where(T.space_id==a.space_id,column==a.id,T.occurred_at<=cutoff)
        if a.opening_date:q=q.where(T.occurred_at>=datetime.combine(a.opening_date,time.min,TZ))
        arrived=T.counter_amount if column is T.counter_account_id else null()   # what really came in, already in this currency
        same=q.add_columns(func.coalesce(func.sum(func.coalesce(arrived,T.amount)),0)).where(or_(T.currency==a.currency,arrived.is_not(None))).group_by(T.direction)
        total={k:Decimal(v) for k,v in db.execute(same)};missing=0
        for tx in db.scalars(q.with_only_columns(T).where(T.currency!=a.currency,arrived.is_(None))):
            value=tx.amount_twd if a.currency==fx.BASE else fx.convert(db,tx.amount,tx.currency,a.currency,fx.local_day(tx.occurred_at))
            if value is None:missing+=1
            else:total[tx.direction]=total.get(tx.direction,D0)+value
        return total,missing
    (own,lost_own),(incoming,lost_in)=sums(T.account_id),sums(T.counter_account_id)
    expense,income,transfer_out,transfer_in=own.get('expense',D0),own.get('income',D0),own.get('transfer',D0),incoming.get('transfer',D0)
    if a.kind=='credit_card':
        # Positive = amount owed. Spending raises it; refunds and payments lower it.
        balance=Decimal(a.opening_balance)+expense-income-transfer_in+transfer_out
    else:balance=Decimal(a.opening_balance)+income-expense-transfer_out+transfer_in
    unreconciled=db.scalar(select(func.count()).select_from(T).where(T.account_id==a.id,T.is_reconciled.is_(False))) if a.kind=='credit_card' else 0
    rate,_=fx.rate(db,a.currency,as_of)
    return {**json_value(public(a)),'balance':money(balance),'balance_twd':money(balance*rate) if rate is not None else None,'unconverted':lost_own+lost_in,'unreconciled':unreconciled}


BALANCE_ONLY=('id','space_id','name','kind','currency','archived','balance','balance_twd','unconverted')


def account_balances(db,as_of=None,*,space_id,view=None):
    """Accounts of a space as one person sees them. `access`: full, read (no changes) or balance
    (nothing but the balance); accounts shown by other members come last, with `shared_by`."""
    view=view or View(space_id);as_of=as_of or today();rows=[]
    order=(LedgerAccount.archived,LedgerAccount.kind,LedgerAccount.name)
    for a in db.scalars(select(LedgerAccount).where(LedgerAccount.space_id==space_id).order_by(*order)):
        if a.id in view.unseen:continue
        rows.append({**balance_row(db,a,as_of),'access':view.limited.get(a.id,'full')})
    if view.shared:
        names=dict(db.execute(select(SpaceMember.user_id,SpaceMember.display_name).where(SpaceMember.space_id==space_id)).all())   # a personal space has its owner's id
        for a in db.scalars(select(LedgerAccount).where(LedgerAccount.id.in_(view.shared),LedgerAccount.archived.is_(False)).order_by(*order)):
            rows.append({**balance_row(db,a,as_of),'access':view.shared[a.id],'shared_by':a.space_id,'shared_by_name':names.get(a.space_id,'')})
    return [{k:v for k,v in x.items() if k in BALANCE_ONLY+('access','shared_by','shared_by_name')} if x['access']=='balance' else x for x in rows]


def shares_of(db,user_id,as_of):
    """The part of household accounts a person counts as their own; nothing unless they chose it."""
    member=and_(SpaceMember.space_id==LedgerAccount.space_id,SpaceMember.user_id==user_id,SpaceMember.left_at.is_(None))
    unseen=select(AccountGrant.account_id).where(AccountGrant.grantee_kind=='user',AccountGrant.grantee_id==user_id,AccountGrant.level=='none')
    q=select(LedgerAccount,AccountOwner.percent,Space.name).join(AccountOwner,AccountOwner.account_id==LedgerAccount.id).join(Space,Space.id==LedgerAccount.space_id).join(SpaceMember,member).where(
        AccountOwner.user_id==user_id,AccountOwner.percent>0,Space.archived_at.is_(None),LedgerAccount.archived.is_(False),or_(SpaceMember.role=='owner',LedgerAccount.id.not_in(unseen))).order_by(LedgerAccount.name)
    rows=[]
    for a,percent,home in db.execute(q).all():
        row=balance_row(db,a,as_of);part=lambda v:None if v is None else money(Decimal(str(v))*percent/100)
        rows.append({**{k:row[k] for k in BALANCE_ONLY},'balance':part(row['balance']),'balance_twd':part(row['balance_twd']),'access':'share','percent':float(percent),'space_name':home})
    return rows


def last_close(db,instrument_id,on_or_before=None):
    q=select(Bar).where(Bar.instrument_id==instrument_id)
    if on_or_before:q=q.where(Bar.date<=on_or_before)
    bar=db.scalar(q.order_by(Bar.date.desc(),Bar.ingested_at.desc(),Bar.id.desc()).limit(1))
    return {'close':float(bar.close),'date':bar.date.isoformat(),'source':bar.source} if bar else None


def holdings_value(db,as_of=None,*,space_id,hidden=()):
    out=[]
    for h in db.scalars(select(Holding).where(Holding.space_id==space_id,Holding.quantity>0)):
        if h.account_id in hidden:continue
        inst=db.get(Instrument,h.instrument_id)
        bar=last_close(db,h.instrument_id,as_of);bars=[bar] if bar else []
        price=Decimal(str(bars[-1]['close'])) if bars else None
        value=price*h.quantity if price is not None else None
        cost=Decimal(h.avg_cost)*h.quantity
        out.append({'id':h.id,'instrument_id':h.instrument_id,'code':inst.code if inst else h.instrument_id,'name':inst.name if inst else '','quantity':h.quantity,'avg_cost':money(h.avg_cost),
                    'price':float(price) if price is not None else None,'price_date':bars[-1]['date'] if bars else None,'market_value':money(value) if value is not None else None,
                    'cost':money(cost),'unrealized':money(value-cost) if value is not None else None,'account_id':h.account_id,'note':h.note})
    return out


def net_worth(db,as_of=None,*,space_id,view=None):
    """A person's worth counts their part of household accounts; a household's counts the accounts its
    members show to it. Both start from the accounts themselves, so nothing is added up twice."""
    as_of=as_of or today();view=view or View(space_id)
    balances=[x for x in account_balances(db,as_of,space_id=space_id,view=view) if not x['archived']]+shares_of(db,space_id,as_of)
    holdings=holdings_value(db,as_of,space_id=space_id,hidden=view.hidden)
    known=[x for x in balances if x['balance_twd'] is not None]
    cash=sum(Decimal(str(x['balance_twd'])) for x in known if x['kind'] in ('bank','cash','securities'))
    liabilities=sum(Decimal(str(x['balance_twd'])) for x in known if x['kind']=='credit_card')
    securities=sum(Decimal(str(x['market_value'])) for x in holdings if x['market_value'] is not None)
    missing=[x['code'] for x in holdings if x['market_value'] is None]
    return {'as_of':as_of.isoformat(),'cash':money(cash),'securities':money(securities),'liabilities':money(liabilities),'net_worth':money(cash+securities-liabilities),
            'accounts':balances,'holdings':holdings,'unpriced_holdings':missing,
            'fx':fx.used_rates(db,[x['currency'] for x in balances],as_of),
            'unconverted_accounts':[x['name'] for x in balances if x['balance_twd'] is None or x['unconverted']],
            'note':'淨值以新台幣計：現金與證券戶現金＋實盤持股市值－信用卡未繳餘額；外幣依台銀牌告中價換算，缺匯率的金額不計入並另外列出。模擬帳戶不計入。'}


def save_snapshot(db,day=None,*,space_id,view=None):
    """One per space and day. `view` must be the whole space: members who see less get theirs reduced when it is read."""
    day=day or today();value=net_worth(db,day,space_id=space_id,view=view)
    row=db.scalar(select(NetWorthSnapshot).where(NetWorthSnapshot.space_id==space_id,NetWorthSnapshot.day==day))
    if not row:row=NetWorthSnapshot(space_id=space_id,day=day);db.add(row)
    row.cash,row.securities,row.liabilities,row.net_worth=(Decimal(str(value[k])) for k in ('cash','securities','liabilities','net_worth'))
    row.detail={'accounts':[{k:x[k] for k in ('id','name','kind','currency','balance','balance_twd')} for x in value['accounts']],'holdings':[{k:x[k] for k in ('code','quantity','price','market_value','account_id')} for x in value['holdings']]}
    row.created_at=now();db.flush()
    return value


def net_worth_series(db,days=180,*,space_id,view=None):
    view=view or View(space_id);start=today()-timedelta(days=days);rows=[]
    for x in db.scalars(select(NetWorthSnapshot).where(NetWorthSnapshot.space_id==space_id,NetWorthSnapshot.day>=start).order_by(NetWorthSnapshot.day)):
        cash,liabilities,securities=Decimal(x.cash),Decimal(x.liabilities),Decimal(x.securities)
        for h in (x.detail or {}).get('holdings',[]) if view.hidden else []:
            if h.get('account_id') in view.hidden and h.get('market_value') is not None:securities-=Decimal(str(h['market_value']))
        for a in (x.detail or {}).get('accounts',[]) if view.unseen else []:
            if a['id'] in view.unseen and a.get('balance_twd') is not None:
                if a['kind']=='credit_card':liabilities-=Decimal(str(a['balance_twd']))
                else:cash-=Decimal(str(a['balance_twd']))
        rows.append({'date':x.day.isoformat(),'cash':money(cash),'securities':money(securities),'liabilities':money(liabilities),'net_worth':money(cash+securities-liabilities)})
    live=net_worth(db,None,space_id=space_id,view=view)
    point={'date':live['as_of'],**{k:live[k] for k in ('cash','securities','liabilities','net_worth')}}
    if rows and rows[-1]['date']==point['date']:rows[-1]=point
    else:rows.append(point)
    return rows


def paper_portfolio(db,user_id):
    out=[]
    for account in db.scalars(select(PaperAccount).where(PaperAccount.user_id==user_id)):
        equity=Decimal(account.cash);positions=[]
        for p in db.scalars(select(Position).where(Position.account_id==account.id,Position.quantity>0)):
            bar=last_close(db,p.instrument_id);mark=Decimal(str(bar['close'])) if bar else D0
            equity+=mark*p.quantity;positions.append({'instrument_id':p.instrument_id,'quantity':p.quantity,'mark':float(mark)})
        out.append({'id':account.id,'name':account.name,'cash':money(account.cash),'equity':money(equity),'positions':positions,'paper':True})
    return out


# ---------- Spending ----------

def category_tree(db,space_id):
    rows=list(db.scalars(select(Category).where(Category.space_id==space_id)))
    by_id={x.id:x for x in rows}
    return by_id,{x.id:(by_id[x.parent_id].name+'／' if x.parent_id in by_id else '')+x.name for x in rows}


def resolve_category(db,name_or_id,*,space_id):
    """Accept an id, a leaf name (外食) or a path (餐飲／外食); returns the id plus children."""
    if not name_or_id:return []
    by_id,paths=category_tree(db,space_id)
    text=str(name_or_id).strip().replace('/','／')
    match=[c for c in by_id.values() if c.id==text or c.name==text or paths[c.id]==text]
    if not match:match=[c for c in by_id.values() if text in paths[c.id]]
    ids=set()
    for c in match:ids|={c.id}|{x.id for x in by_id.values() if x.parent_id==c.id}
    return sorted(ids)


def unconverted_count(db,start,end,*,space_id,hidden=()):
    """Foreign-currency rows still without a rate; they are missing from every spending total."""
    lo,hi=bounds(start,end);T=LedgerTransaction
    return db.scalar(select(func.count()).select_from(T).where(visible(space_id,hidden),T.occurred_at>=lo,T.occurred_at<=hi,T.currency!=fx.BASE,T.amount_twd.is_(None)))


def hidden_total(db,start,end,*,space_id,hidden=()):
    """Spending from accounts this person may not look into: only the sum, so the budget still adds up."""
    if not hidden:return None
    lo,hi=bounds(start,end);T=LedgerTransaction
    amount,count=db.execute(select(func.coalesce(func.sum(counted()),0),func.count()).where(T.space_id==space_id,T.direction=='expense',T.occurred_at>=lo,T.occurred_at<=hi,~visible(space_id,hidden))).one()
    return {'amount':money(amount),'count':count}


def spending_summary(db,start=None,end=None,group_by='category',category=None,direction='expense',*,space_id,hidden=()):
    end=parse_day(end,today());start=parse_day(start,end.replace(day=1))
    if start>end:raise ValueError('起始日不可晚於結束日')
    if (end-start).days>1100:raise ValueError('查詢區間最多三年')
    lo,hi=bounds(start,end);T=LedgerTransaction;amount=func.coalesce(func.sum(counted()),0)
    base=and_(visible(space_id,hidden),T.direction==direction,T.occurred_at>=lo,T.occurred_at<=hi)
    if category:
        ids=resolve_category(db,category,space_id=space_id)
        if not ids:raise ValueError(f'找不到分類：{category}')
        base=and_(base,T.category_id.in_(ids))
    _,paths=category_tree(db,space_id)
    if group_by=='category':
        rows=db.execute(select(T.category_id,amount,func.count()).where(base).group_by(T.category_id).order_by(amount.desc())).all()
        return [{'category_id':cid,'category':paths.get(cid,'未分類'),'amount':money(total),'count':n} for cid,total,n in rows]
    if group_by=='parent':
        by_id,_=category_tree(db,space_id);acc={}
        for cid,total,n in db.execute(select(T.category_id,amount,func.count()).where(base).group_by(T.category_id)).all():
            c=by_id.get(cid);key=(by_id[c.parent_id].name if c and c.parent_id in by_id else c.name if c else '未分類')
            a=acc.setdefault(key,[D0,0]);a[0]+=Decimal(total);a[1]+=n
        return sorted([{'category':k,'amount':money(v[0]),'count':v[1]} for k,v in acc.items()],key=lambda x:-x['amount'])
    if group_by=='merchant':
        rows=db.execute(select(T.merchant_norm,amount,func.count()).where(base).group_by(T.merchant_norm).order_by(amount.desc()).limit(50)).all()
        return [{'merchant':m or '未知','amount':money(total),'count':n} for m,total,n in rows]
    if group_by in ('day','month'):
        bucket=func.to_char(func.timezone('Asia/Taipei',T.occurred_at),'YYYY-MM-DD' if group_by=='day' else 'YYYY-MM')
        rows=db.execute(select(bucket,amount,func.count()).where(base).group_by(bucket).order_by(bucket)).all()
        return [{group_by:k,'amount':money(total),'count':n} for k,total,n in rows]
    raise ValueError('group_by 只支援 category、parent、merchant、day、month')


def spending_total(db,start=None,end=None,category=None,*,space_id,hidden=()):
    rows=spending_summary(db,start,end,'category',category,space_id=space_id,hidden=hidden)
    end=parse_day(end,today());start=parse_day(start,end.replace(day=1))
    return {'start':start.isoformat(),'end':end.isoformat(),'category':category,'amount':money(sum(Decimal(str(x['amount'])) for x in rows)),'count':sum(x['count'] for x in rows),'by_category':rows}


def budget_status(db,month=None,*,space_id,hidden=()):
    start,end=month_range(month);lo,hi=bounds(start,end);T=LedgerTransaction
    by_id,paths=category_tree(db,space_id)
    spent=dict(db.execute(select(T.category_id,func.coalesce(func.sum(counted()),0)).where(visible(space_id,hidden),T.direction=='expense',T.occurred_at>=lo,T.occurred_at<=hi).group_by(T.category_id)).all())
    elapsed=min((today()-start).days+1,(end-start).days+1) if start<=today() else 0
    days=(end-start).days+1
    out=[]
    for c in sorted(by_id.values(),key=lambda x:(x.sort,x.name)):
        if c.monthly_budget is None or c.archived:continue
        ids={c.id}|{x.id for x in by_id.values() if x.parent_id==c.id}
        used=sum((Decimal(spent.get(i,0)) for i in ids),D0)
        budget=Decimal(c.monthly_budget)
        out.append({'category_id':c.id,'category':paths[c.id],'budget':money(budget),'spent':money(used),'remaining':money(budget-used),'ratio':float(used/budget) if budget else None,
                    'pace':float((used/budget)/(Decimal(elapsed)/days)) if budget and elapsed else None})
    return out


def list_transactions(db,start=None,end=None,category=None,merchant=None,status=None,limit=50,*,space_id,hidden=()):
    end=parse_day(end,today());start=parse_day(start,end-timedelta(days=30))
    lo,hi=bounds(start,end);T=LedgerTransaction
    q=select(T).where(visible(space_id,hidden),T.occurred_at>=lo,T.occurred_at<=hi)
    if category:q=q.where(T.category_id.in_(resolve_category(db,category,space_id=space_id) or ['-']))
    if merchant:q=q.where(or_(T.merchant_raw.ilike('%'+merchant+'%'),T.merchant_norm.ilike('%'+merchant.lower()+'%')))
    if status:q=q.where(T.status==status)
    _,paths=category_tree(db,space_id);found=list(db.scalars(q.order_by(T.occurred_at.desc()).limit(max(1,min(int(limit),500)))))
    own=dict(db.execute(select(TransactionLink.origin_tx_id,TransactionLink.own_amount).where(TransactionLink.origin_tx_id.in_([x.id for x in found]))).all())
    return [{'id':x.id,'time':x.occurred_at.astimezone(TZ).strftime('%Y-%m-%d %H:%M'),'merchant':x.merchant_raw,'amount':money(x.amount),'currency':x.currency,'amount_twd':money(x.amount) if x.currency==fx.BASE else money(x.amount_twd) if x.amount_twd is not None else None,'direction':x.direction,'category':paths.get(x.category_id),'status':x.status,'source':x.source,**({'own_share':money(own[x.id])} if x.id in own else {})}
            for x in found]


# ---------- Market ----------

def find_instrument(db,symbol):
    text=str(symbol or '').strip().upper()
    if not text:raise ValueError('請提供股票代號')
    if ':' in text:inst=db.get(Instrument,text)
    else:inst=db.scalar(select(Instrument).where(Instrument.code==text,Instrument.market.in_(['TWSE','TPEX'])).limit(1)) or db.scalar(select(Instrument).where(Instrument.name.ilike('%'+symbol.strip()+'%'),Instrument.market.in_(['TWSE','TPEX'])).limit(1))
    if not inst:raise ValueError(f'找不到商品：{symbol}')
    return inst


def quote(db,symbol):
    inst=find_instrument(db,symbol)
    rows=list(db.scalars(select(Bar).where(Bar.instrument_id==inst.id).order_by(Bar.date.desc(),Bar.ingested_at.desc()).limit(8)))
    bars=[];seen=set()
    for b in rows:
        if b.date in seen:continue
        seen.add(b.date);bars.insert(0,{'close':float(b.close),'date':b.date.isoformat(),'source':b.source})
    bars=bars[-2:]
    if not bars:raise ValueError(f'{inst.code} 尚無日線資料')
    last=bars[-1];prev=bars[-2] if len(bars)>1 else None
    live=db.get(MarketQuote,inst.id)
    return {'instrument_id':inst.id,'code':inst.code,'name':inst.name,'market':inst.market,'close':last['close'],'date':last['date'],'source':last['source'],
            'change':(last['close']/prev['close']-1) if prev else None,'realtime':json_value(live.payload) if live else None,'note':'收盤價為最近一個交易日日線；非即時成交價。'}


def affordability(db,amount,symbol,include_fee=True):
    budget=Decimal(str(amount))
    if not budget.is_finite() or budget<=0:raise ValueError('預算必須大於 0')
    q=quote(db,symbol);price=Decimal(str(q['close']))
    fee_factor=(1+FEE_RATE) if include_fee else Decimal(1)
    shares=int((budget/(price*fee_factor)).to_integral_value(ROUND_FLOOR))
    # The minimum broker fee matters for small odd-lot orders.
    while include_fee and shares>0 and price*shares+max(MIN_FEE,(price*shares*FEE_RATE).quantize(Decimal('1')))>budget:shares-=1
    fee=max(MIN_FEE,(price*shares*FEE_RATE).quantize(Decimal('1'))) if include_fee and shares else D0
    return {'symbol':q['code'],'name':q['name'],'price':float(price),'price_date':q['date'],'budget':money(budget),'shares':shares,'board_lots':shares//1000,'odd_lot_shares':shares%1000,
            'cost':money(price*shares),'estimated_fee':money(fee),'leftover':money(budget-price*shares-fee),
            'assumptions':'以最近收盤價、手續費 0.1425%（最低 20 元）估算，未含折扣；買進無證交稅。非投資建議。'}


def what_if_cut(db,category,cut_pct=20,months=3,symbol='0050',*,space_id,hidden=()):
    """'If I cut 外食 by 20%, how many 0050 shares could the saving buy each month?'"""
    months=max(1,min(int(months),24));cut=Decimal(str(cut_pct))/100
    if not 0<cut<=1:raise ValueError('刪減比例需介於 1% 到 100%')
    end=today().replace(day=1)-timedelta(days=1);start=end.replace(day=1)
    for _ in range(months-1):start=(start-timedelta(days=1)).replace(day=1)
    total=spending_total(db,start,end,category,space_id=space_id,hidden=hidden)
    monthly=Decimal(str(total['amount']))/months;saving=(monthly*cut).quantize(Decimal('0.01'))
    result={'category':category,'period':{'start':start.isoformat(),'end':end.isoformat(),'months':months},'total':total['amount'],'monthly_average':money(monthly),'cut_pct':float(cut_pct),'monthly_saving':money(saving)}
    if saving>0:result['affordability']=affordability(db,saving,symbol)
    else:result['affordability']=None;result['note']='此期間沒有符合的支出，無法估算。'
    return result


def portfolio(db,*,space_id,user_id,hidden=()):
    return {'holdings':holdings_value(db,None,space_id=space_id,hidden=hidden),'paper_accounts':paper_portfolio(db,user_id) if user_id==space_id else []}
