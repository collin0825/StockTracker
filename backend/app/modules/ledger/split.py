"""Who paid and who owes, in a household (docs/permissions-and-sharing.md §6).

A transaction can have a payer (`paid_by`) and shares that add up to its amount. Without a payer it
came out of common money: the shares only say who used it, and nobody owes anything.

Balances are worked out from the transactions every time and stored nowhere, so correcting an old
entry corrects them too. All balances of a household add up to zero, always.
"""
from collections import defaultdict
from decimal import Decimal,ROUND_DOWN
from sqlalchemy import select,delete,func
from ...core import spaces
from ...db import now
from ..wealth import fx
from . import access
from .models import Category,LedgerTransaction,Settlement,TransactionLink,TransactionShare

CENT=Decimal('0.01')
WHOLE={'TWD','JPY','KRW','VND','IDR'}  # nobody hands over a third of a dollar in these
SETTLED=Decimal('0.5')  # less than this shows as 0
D0=Decimal('0')


def divide(amount,currency,method,parts,payer=None):
    """{user_id: share} that adds up to `amount` exactly. parts: [(user_id, value)]; what cannot be
    divided evenly is the payer's, or belongs to the largest share when nobody paid in advance."""
    amount=Decimal(amount);people=[p for p,_ in parts]
    if not parts:return {}
    if len(set(people))!=len(people):raise ValueError('同一個人只能出現一次')
    values=[Decimal(1) if method=='equal' else Decimal(str(v or 0)) for _,v in parts]
    if any(not v.is_finite() or v<0 for v in values):raise ValueError('分攤不能是負數')
    if method=='amount':
        if sum(values)!=amount:raise ValueError(f'分攤金額加起來是 {sum(values).normalize():f}，和交易金額 {amount.normalize():f} 不同')
        if any(v!=v.quantize(CENT) for v in values):raise ValueError('分攤金額最多兩位小數')
        return {p:v for p,v in zip(people,values) if v}
    if method=='percent' and sum(values)!=100:raise ValueError(f'比例加起來是 {sum(values).normalize():f}%，要剛好 100%')
    unit=Decimal(1) if currency in WHOLE and amount==amount.to_integral_value() else CENT
    shares={p:(amount*v/sum(values)).quantize(unit,ROUND_DOWN) for p,v in zip(people,values)}
    rest=payer if shares.get(payer) else max(shares,key=lambda p:shares[p]);shares[rest]+=amount-sum(shares.values())
    return {p:v for p,v in shares.items() if v}


def assign(db,space,tx,paid_by,method,parts):
    """Set who paid and how it is shared, and say so in the activity list."""
    if space.personal:raise ValueError('個人帳本沒有分帳；可以把這筆分享到共用帳本')
    if tx.direction=='transfer' and (parts or paid_by):raise ValueError('轉帳不能分帳')
    old={s.user_id for s in db.scalars(select(TransactionShare).where(TransactionShare.transaction_id==tx.id))}|{tx.paid_by}
    allowed={m.user_id for m in spaces.active_members(db,space.space_id)}|old
    if any(p not in allowed for p in [p for p,_ in parts]+([paid_by] if paid_by else [])):raise ValueError('只能選擇這本帳的成員')
    link=db.scalar(select(TransactionLink).where(TransactionLink.tx_id==tx.id))
    if link and paid_by!=link.origin_space_id:raise ValueError('這筆是從個人帳本分享來的，付款人不能更改')
    shares=divide(tx.amount,tx.currency,method,parts,paid_by)
    db.execute(delete(TransactionShare).where(TransactionShare.transaction_id==tx.id));db.add_all([TransactionShare(transaction_id=tx.id,user_id=p,amount=v) for p,v in shares.items()])
    tx.paid_by=paid_by
    if link:link.own_amount=shares.get(link.origin_space_id,D0) if shares else tx.amount
    db.flush();spaces.log(db,space.space_id,space.user_id,'split_changed',f'{access.described(tx)}：{describe(spaces.names(db,space.space_id),paid_by,shares) or "取消分帳"}',tx.id,(tx.account_id,tx.counter_account_id))


def describe(names,paid_by,shares):
    if not paid_by and not shares:return ''
    return (f'{names.get(paid_by,"")} 先付' if paid_by else '共用的錢付')+('，分攤 '+'、'.join(f'{names.get(p,"")} {v:,.2f}'.removesuffix('.00') for p,v in shares.items()) if shares else '，不用還')


def share(db,home,tx,category_id=None,method='equal',parts=()):
    """Put a personal transaction into a household too, paid by its owner. The note and the account stay private."""
    from .service import category_map,ingest
    if tx.direction=='transfer':raise ValueError('轉帳不能分享')
    if db.get(TransactionLink,tx.id):raise ValueError('這筆已經分享過了')
    if category_id:
        category=db.get(Category,category_id)
        if not category or category.space_id!=home.space_id:raise ValueError('分類不存在')
    elif tx.category_id:
        name=category_map(db,tx.space_id).get(tx.category_id,{}).get('name');category_id=next((c for c,v in category_map(db,home.space_id).items() if v['name']==name),None)
    copy,_=ingest(db,{'amount':str(tx.amount),'currency':tx.currency,'merchant':tx.merchant_raw,'direction':tx.direction,'occurred_at':tx.occurred_at,'category_id':category_id,'client_id':'share:'+tx.id},source='shared',space_id=home.space_id,user_id=home.user_id,repeat=True)
    copy.amount_twd=tx.amount_twd;db.add(TransactionLink(origin_tx_id=tx.id,origin_space_id=tx.space_id,tx_id=copy.id,space_id=home.space_id,own_amount=tx.amount));db.flush()
    assign(db,home,copy,home.user_id,method,list(parts));return copy


def unshare(db,principal,tx):
    """Take the copy back out of the household; the personal transaction counts in full again."""
    from .service import delete_transaction
    link=db.get(TransactionLink,tx.id)
    if not link:raise ValueError('這筆沒有分享')
    home=spaces.resolve(db,principal,link.space_id);copy=db.get(LedgerTransaction,link.tx_id)
    if not home or not access.editable(home,access.view(db,home),copy):raise ValueError('你已經不能修改那本共用帳本，請成員刪除那一筆')
    spaces.log(db,home.space_id,home.user_id,'tx_deleted',f'取消分享 {access.described(copy)}',copy.id);delete_transaction(db,copy);db.flush();db.expire_all()


def rebill(db,principal,ids):
    """The statement told what foreign purchases really cost: also in the households they were shared with, or the balances would keep the estimate."""
    for link in list(db.scalars(select(TransactionLink).where(TransactionLink.origin_tx_id.in_(ids)))):
        home=spaces.resolve(db,principal,link.space_id);copy=db.get(LedgerTransaction,link.tx_id) if home else None
        if not copy:continue   # no longer a member: what is on that ledger stays as it is
        copy.amount_twd=db.get(LedgerTransaction,link.origin_tx_id).amount_twd;copy.updated_at=now()
        spaces.log(db,home.space_id,home.user_id,'tx_changed',f'{access.described(copy)}：依帳單改為 NT${copy.amount_twd:,.0f}',copy.id)
    db.flush()


def details(db,ids):
    """({tx: its shares}, {personal tx: where it was shared})."""
    shares=defaultdict(list)
    for s in db.scalars(select(TransactionShare).where(TransactionShare.transaction_id.in_(ids)).order_by(TransactionShare.amount.desc(),TransactionShare.user_id)):shares[s.transaction_id].append({'user_id':s.user_id,'amount':float(s.amount)})
    links={x.origin_tx_id:{'space_id':x.space_id,'transaction_id':x.tx_id,'own_amount':float(x.own_amount)} for x in db.scalars(select(TransactionLink).where(TransactionLink.origin_tx_id.in_(ids)))}
    return shares,links


def in_twd(total,amount,shares,payer):
    """Shares of a foreign-currency transaction at its own rate; they still add up to its value exactly."""
    out={p:(v*total/amount).quantize(CENT) for p,v in shares.items()}
    rest=payer if payer in out else max(out,key=lambda p:out[p]);out[rest]+=total-sum(out.values());return out


def balances(db,space_id,hidden=(),month=None):
    """What everybody paid, used and owes, in TWD. Hidden transactions count too, or it would not add up; `unseen` says how many."""
    from ..wealth.queries import bounds,money,month_range
    T=LedgerTransaction;lo,hi=bounds(*month_range(month));shares=defaultdict(dict)
    for s in db.scalars(select(TransactionShare).join(T,T.id==TransactionShare.transaction_id).where(T.space_id==space_id)):shares[s.transaction_id][s.user_id]=s.amount
    paid,used,recent,moved=(defaultdict(lambda:D0) for _ in range(4));waiting=unseen=0
    for tid,payer,direction,amount,value,at,a,b in db.execute(select(T.id,T.paid_by,T.direction,T.amount,fx.twd(),T.occurred_at,T.account_id,T.counter_account_id).where(T.id.in_(shares))):
        if value is None:waiting+=1;continue
        sign=-1 if direction=='income' else 1;parts=in_twd(value,amount,shares[tid],payer)   # a refund gives back
        if {a,b}&set(hidden):unseen+=1
        for p,v in parts.items():
            if lo<=at<=hi:recent[p]+=sign*v
            if payer:used[p]+=sign*v
        if payer:paid[payer]+=sign*value
    for who,to,amount in db.execute(select(Settlement.from_user,Settlement.to_user,func.sum(Settlement.amount)).where(Settlement.space_id==space_id).group_by(Settlement.from_user,Settlement.to_user)):moved[who]+=amount;moved[to]-=amount
    names=spaces.names(db,space_id);here={m.user_id for m in spaces.active_members(db,space_id)};people=sorted(here|set(paid)|set(used)|set(recent)|set(moved),key=lambda p:(p not in here,names.get(p,'')))
    total={p:paid[p]-used[p]+moved[p] for p in people}
    return {'members':[{'user_id':p,'name':names.get(p,''),'left':p not in here,'paid':money(paid[p]),'used':money(used[p]),'settled':money(moved[p]),'balance':money(total[p]),'month':money(recent[p])} for p in people],
            'suggestions':[{'from_user':a,'to_user':b,'amount':money(v)} for a,b,v in suggest(total)],'waiting':waiting,'unseen':unseen}


def suggest(total):
    """The fewest-looking way to even out: the largest debt goes to the largest claim, at most n-1 payments."""
    left={p:v for p,v in total.items() if v};out=[]
    while left:
        owes=min(left,key=lambda p:(left[p],p));gets=max(left,key=lambda p:(left[p],p));amount=min(-left[owes],left[gets])
        if amount<=0:break
        if amount>=SETTLED:out.append((owes,gets,amount))
        for p,v in ((owes,amount),(gets,-amount)):
            left[p]+=v
            if not left[p]:del left[p]
    return out


def open_balance(db,space_id,user_id):
    """What somebody still gets (+) or owes (-); 0 when it is settled."""
    value=next((m['balance'] for m in balances(db,space_id)['members'] if m['user_id']==user_id),0)
    return value if abs(value)>=SETTLED else 0
