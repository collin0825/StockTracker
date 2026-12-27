"""Ingest, seed data and query helpers shared by the API, webhook and MCP server."""
from datetime import datetime,timezone,timedelta
from decimal import Decimal
from sqlalchemy import select,func
from ...db import now
from ...data import public,json_value
from ...workflows import enqueue
from .models import LedgerTransaction,LedgerAccount,Category,StatementLine
from .normalize import parse_amount,normalize_merchant
from .dedupe import fingerprint,find_duplicate,lock
from ..wealth import fx

DEFAULT_CATEGORIES=[
    ('餐飲',None,'expense',None,''),('外食','餐飲','expense',None,'餐廳、便當、外送'),('飲料咖啡','餐飲','expense',None,'手搖飲、咖啡'),('生鮮雜貨','餐飲','expense',None,'超市、量販、超商食品'),
    ('交通',None,'expense',None,''),('大眾運輸','交通','expense',None,'捷運、公車、高鐵、台鐵'),('計程車','交通','expense',None,'計程車、Uber'),('油資停車','交通','expense',None,'加油、停車、ETC'),
    ('購物',None,'expense',None,''),('日用品','購物','expense',None,'藥妝、生活用品'),('服飾','購物','expense',None,''),('3C家電','購物','expense',None,''),
    ('居住',None,'expense',None,''),('房租房貸','居住','expense',None,''),('水電瓦斯','居住','expense',None,''),('電信網路','居住','expense',None,'手機、寬頻'),
    ('娛樂',None,'expense',None,''),('影音訂閱','娛樂','expense',None,'Netflix、Spotify、App Store'),('旅遊','娛樂','expense',None,'住宿、機票'),('休閒','娛樂','expense',None,'電影、運動'),
    ('醫療保健',None,'expense',None,'診所、藥局'),('教育學習',None,'expense',None,'書籍、課程'),('保險',None,'expense',None,''),('其他支出',None,'expense',None,''),
    ('薪資',None,'income',None,''),('投資收益',None,'income',None,'股利、利息'),('退款',None,'income',None,'刷退、退貨'),('其他收入',None,'income',None,''),
    ('信用卡繳款',None,'transfer',None,''),('轉帳',None,'transfer',None,''),
]


def seed_ledger(db,space_id):
    if db.scalar(select(Category.id).where(Category.space_id==space_id).limit(1)):return 0
    ids={}
    for i,(name,parent,kind,budget,desc) in enumerate(DEFAULT_CATEGORIES):
        row=Category(space_id=space_id,name=name,parent_id=ids.get(parent),kind=kind,monthly_budget=budget,description=desc,sort=i*10)
        db.add(row);db.flush();ids[name]=row.id
    return len(DEFAULT_CATEGORIES)


def match_account(db,space_id,card_label):
    label=(card_label or '').strip().lower()
    if not label:return None
    for account in db.scalars(select(LedgerAccount).where(LedgerAccount.space_id==space_id,LedgerAccount.archived.is_(False))):
        names=[account.name.lower(),*[str(x).strip().lower() for x in account.card_aliases or []]]
        if label in names:return account.id
    return None


def ingest(db,payload,source='applepay',*,space_id,user_id,enqueue_job=True,repeat=False):
    """Insert one transaction into a space unless it duplicates a recent one. Never calls a model.

    user_id: the person recording it; their AI allowance pays for the classification.

    repeat: the person said that an equal, recent transaction is a different one."""
    card=str(payload.get('card') or '').strip()[:100]
    account_id=payload.get('account_id') or match_account(db,space_id,card)
    account=db.get(LedgerAccount,account_id) if account_id else None
    amount,currency,negative=parse_amount(payload['amount'],payload.get('currency') or (account.currency if account else fx.BASE))
    merchant_raw=str(payload.get('merchant') or payload.get('name') or '').strip()[:500]
    if not merchant_raw:raise ValueError('缺少商家名稱')
    direction=payload.get('direction') or ('income' if negative else 'expense')
    occurred=payload.get('occurred_at') or now()
    if occurred.tzinfo is None:raise ValueError('交易時間必須帶時區')
    occurred=occurred.astimezone(timezone.utc)
    if occurred>now().replace(microsecond=0)+timedelta(minutes=10):raise ValueError('交易時間不可晚於現在')
    norm=normalize_merchant(merchant_raw)
    digest=fingerprint(space_id,amount,norm,card,direction)
    client_ref=(str(payload.get('client_id') or '').strip()[:64]) or None
    invoice=payload.get('invoice_key')   # its number tells two purchases apart, however equal they look
    if invoice:
        lock(db,f'invoice:{space_id}:{invoice}');known=db.scalar(select(LedgerTransaction).where(LedgerTransaction.space_id==space_id,LedgerTransaction.invoice_key==invoice))
        if known:return known,True
    duplicate=find_duplicate(db,space_id,digest,occurred,client_ref,**({'window':None} if repeat or invoice else {}))
    if duplicate:return duplicate,True
    tx=LedgerTransaction(space_id=space_id,account_id=account_id,occurred_at=occurred,amount=amount,direction=direction,currency=currency,
        amount_twd=None if currency==fx.BASE else fx.convert(db,amount,currency,fx.BASE,fx.local_day(occurred)),
        merchant_raw=merchant_raw,merchant_norm=norm,card_label=card,note=str(payload.get('note') or '')[:500],source=source,status='pending',
        category_id=payload.get('category_id'),dedupe_hash=digest,client_ref=client_ref,invoice_key=invoice,created_by=user_id,
        raw_payload={k:(v.isoformat() if isinstance(v,datetime) else str(v) if isinstance(v,Decimal) else v) for k,v in payload.items() if k in ('amount','merchant','name','card','occurred_at','client_id','note','direction','currency') and v is not None})
    if tx.category_id:tx.status='classified';tx.classify_source='user'
    db.add(tx);db.flush()
    if space_id!=user_id:
        from ...core.spaces import log
        log(db,space_id,user_id,'tx_added',f'新增 {merchant_raw[:60]} '+f'{"+" if direction=="income" else ""}{"NT$" if currency==fx.BASE else currency+" "}{amount:,.2f}'.removesuffix('.00'),tx.id,(account_id,payload.get('counter_account_id')))
    if enqueue_job and tx.status=='pending':enqueue(db,'ledger_classify',{'transaction_id':tx.id,'user_id':user_id},queue='ledger',priority=20)
    return tx,False


def delete_transaction(db,tx):
    if tx.statement_line_id:
        line=db.get(StatementLine,tx.statement_line_id)
        if line:line.transaction_id=None
    db.delete(tx)


def embed_soon(db):
    enqueue(db,'ledger_embed_memory',{},queue='ledger',priority=30,dedup_key='ledger_embed_memory:'+now().strftime('%Y%m%d%H%M'))


def tx_view(db,tx,categories=None):
    data=json_value(public(tx))
    raw=data.pop('raw_payload',None) or {}
    data['billed']='estimated_twd' in raw   # amount_twd is what the statement charged, not an estimate
    if isinstance(raw.get('receipt'),dict):
        data['receipt_items']=raw['receipt'].get('items') or []
        data['receipt_more']=raw['receipt'].get('more') or 0
        data['receipt_number']=raw['receipt'].get('number') or ''
    if categories is not None:
        cat=categories.get(tx.category_id);data['category_name']=cat['name'] if cat else None
        suggestion=(tx.classify_detail or {}).get('suggested_category_id')
        data['suggested_category_name']=categories[suggestion]['name'] if suggestion in categories else None
    return data


def category_map(db,space_id):
    rows=list(db.scalars(select(Category).where(Category.space_id==space_id)))
    by_id={x.id:x for x in rows}
    return {c.id:{'name':(by_id[c.parent_id].name+'／' if c.parent_id in by_id else '')+c.name,'kind':c.kind,'parent_id':c.parent_id} for c in rows}


def review_counts(db,space_id,hidden=()):
    from ..wealth.queries import visible
    return dict(db.execute(select(LedgerTransaction.status,func.count()).where(visible(space_id,hidden)).group_by(LedgerTransaction.status)).all())
