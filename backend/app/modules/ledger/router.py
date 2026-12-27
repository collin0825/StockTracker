"""Ledger API. Webhooks authenticate with X-API-Key (bound to one user); every other route works in one space (core/spaces.py)."""
import json
from contextlib import nullcontext
from datetime import date,datetime,time,timedelta
from decimal import Decimal
from typing import Literal
from zoneinfo import ZoneInfo
from fastapi import APIRouter,Depends,Header,HTTPException,Query,Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel,ConfigDict,Field,ValidationError,field_validator
from sqlalchemy import select,func,or_
from ...db import get_db,now
from ...data import public,json_value
from ...workflows import enqueue
from ...core import api_keys,embeddings,metrics
from ...core.auth import current_user,require_admin
from ...core import rls,spaces
from ...core.spaces import current_space
from .models import AccountGrant,AccountOwner,Settlement,TransactionLink,TransactionShare,LedgerAccount,Category,LedgerTransaction,MerchantMemory,WebhookKey,StatementImport,StatementLine
from .service import delete_transaction,embed_soon,ingest,tx_view,category_map,review_counts
from . import access,settings as ledger_settings,split
from .access import described,editable,visible_tx
from .classify import correct,rebuild_memory_embeddings
from ..wealth import fx

TZ=ZoneInfo('Asia/Taipei')
router=APIRouter(prefix='/api/v1/ledger',tags=['ledger'])
webhooks=APIRouter(prefix='/api/v1/webhooks',tags=['webhooks'])


class Strict(BaseModel):model_config=ConfigDict(extra='forbid')


def owned(db,model,oid,space,message,lock=False):
    """Fetch a row by id only if it is in the space; ids from elsewhere look like missing rows."""
    row=db.get(model,oid,with_for_update=lock) if oid else None
    if not row or row.space_id!=space.space_id:raise HTTPException(404,message)
    return row


def check_refs(db,space,account_ids=(),category_id=None):
    limited=access.view(db,space).limited
    for aid in account_ids:
        if aid:
            row=db.get(LedgerAccount,aid)
            if not row or row.space_id!=space.space_id or aid in limited:raise ValueError('帳戶不存在，或你不能把交易記到這個帳戶')
    if category_id:
        row=db.get(Category,category_id)
        if not row or row.space_id!=space.space_id:raise ValueError('分類不存在')


def own_tx(db,space,tid,lock=True):
    """A transaction this person may change. Invisible ones look missing; others are refused."""
    tx=owned(db,LedgerTransaction,tid,space,'找不到交易',lock);view=access.view(db,space)
    if not visible_tx(view,tx):raise HTTPException(404,'找不到交易')
    if not editable(space,view,tx):raise HTTPException(403,'這筆是其他人記的，或屬於你只能查看的帳戶，不能修改')
    return tx


def fresh(space,row,version,view):
    """Refuse to overwrite somebody else's newer change. In a personal ledger the version is optional."""
    if version is None and not space.personal:raise ValueError('請重新整理後再修改（缺少目前版本）')
    if version is not None and version!=row.version:raise HTTPException(409,{'code':'conflict','message':'剛剛已經有人改過這一筆，已載入最新內容，請確認後再改一次','current':view(row)})
    row.version+=1


# ---------- Apple Pay webhook ----------

class ApplePayIn(BaseModel):
    # Shortcuts may add fields; ignore extras rather than reject the payment.
    model_config=ConfigDict(extra='ignore')
    amount:str|float|int
    merchant:str=Field('',max_length=500)
    name:str=Field('',max_length=500)
    card:str=Field('',max_length=100)
    occurred_at:datetime|None=None
    client_id:str|None=Field(None,max_length=64)
    note:str=Field('',max_length=500)

    @field_validator('amount',mode='before')
    @classmethod
    def amount_text(cls,v):
        if isinstance(v,str) and len(v)>40:raise ValueError('金額字串過長')
        return v


def webhook_key(db,x_api_key):
    if not x_api_key:
        metrics.WEBHOOK.labels('unauthorized').inc();raise HTTPException(401,'缺少 X-API-Key')
    key=db.scalar(select(WebhookKey).where(WebhookKey.key_hash==api_keys.hash_key(x_api_key),WebhookKey.revoked_at.is_(None)))
    from ...core.auth import principal_for
    from ...core.models import User
    owner=db.get(User,key.user_id) if key else None
    if not key or not owner or not owner.active:
        metrics.WEBHOOK.labels('unauthorized').inc();raise HTTPException(401,'X-API-Key 無效或已撤銷')
    if not principal_for(owner,'webhook').has('ledger:write'):
        metrics.WEBHOOK.labels('unauthorized').inc();raise HTTPException(403,'這個帳號沒有記帳權限')
    rls.allow(db,owner.id);key.last_used_at=now()
    return key


def destination(db,key):
    """(space, account) of a key. When its shared ledger is gone or closed to the person, the payment goes
    to their own: a payment must never be lost."""
    if not key.space_id:return key.user_id,None
    from ...core.auth import principal_for
    from ...core.models import User
    space=spaces.resolve(db,principal_for(db.get(User,key.user_id),'webhook'),key.space_id)
    if not space or not space.can('add'):return key.user_id,None
    try:check_refs(db,space,(key.account_id,))
    except ValueError:return space.space_id,None
    return space.space_id,key.account_id


def accept(db,key,item):
    try:
        home,account=destination(db,key);tx,duplicate=ingest(db,{**item.model_dump(),'account_id':account},source='applepay',space_id=home,user_id=key.user_id)
    except ValueError as exc:
        metrics.WEBHOOK.labels('invalid').inc();raise HTTPException(422,str(exc)) from None
    metrics.WEBHOOK.labels('duplicate' if duplicate else 'accepted').inc()
    return {'id':tx.id,'status':'duplicate' if duplicate else 'accepted','amount':str(tx.amount),'merchant':tx.merchant_norm}


@webhooks.post('/apple-pay',status_code=202)
def apple_pay(item:ApplePayIn,x_api_key:str=Header(default=''),db=Depends(get_db)):
    key=webhook_key(db,x_api_key)
    result=accept(db,key,item)
    db.commit()
    return result


@webhooks.post('/apple-pay/batch',status_code=202)
async def apple_pay_batch(request:Request,x_api_key:str=Header(default=''),db=Depends(get_db)):
    """Offline backlog from the iPhone: JSON {"items":[...]} or a JSONL file body."""
    key=webhook_key(db,x_api_key)
    body=(await request.body()).decode('utf-8','replace')
    if len(body)>256_000:raise HTTPException(413,'批次內容過大')
    try:
        parsed=json.loads(body) if body.strip() else []
        raw=parsed.get('items',[parsed]) if isinstance(parsed,dict) else parsed
    except json.JSONDecodeError:
        try:raw=[json.loads(line) for line in body.splitlines() if line.strip()]
        except json.JSONDecodeError:raise HTTPException(422,'批次內容必須是 JSON 或 JSONL') from None
    if not isinstance(raw,list):raise HTTPException(422,'items 必須是陣列')
    if len(raw)>200:raise HTTPException(413,'單次最多 200 筆')
    results=[]
    for n,entry in enumerate(raw):
        try:
            item=ApplePayIn.model_validate(entry)
            with db.begin_nested():results.append(accept(db,key,item))
        except (ValidationError,HTTPException,TypeError) as exc:
            if not isinstance(exc,HTTPException):metrics.WEBHOOK.labels('invalid').inc()
            results.append({'index':n,'status':'invalid','error':exc.detail if isinstance(exc,HTTPException) else '欄位格式錯誤'})
    db.commit()
    return {'received':len(raw),'accepted':sum(r['status']=='accepted' for r in results),'duplicates':sum(r['status']=='duplicate' for r in results),'invalid':sum(r['status']=='invalid' for r in results),'results':results}


# ---------- Webhook keys ----------

class KeyInput(Strict):
    name:str=Field(min_length=1,max_length=100)
    space_id:str|None=Field(None,max_length=36)
    account_id:str|None=Field(None,max_length=36)


@router.get('/webhook-keys')
def keys(user=Depends(current_user),db=Depends(get_db)):
    return json_value([{k:v for k,v in public(x).items() if k!='key_hash'} for x in db.scalars(select(WebhookKey).where(WebhookKey.user_id==user.id).order_by(WebhookKey.created_at.desc()))])


@router.post('/webhook-keys',status_code=201)
def key_create(data:KeyInput,user=Depends(current_user),db=Depends(get_db)):
    space=spaces.resolve(db,user,data.space_id)
    if not space or not space.can('add'):raise ValueError('不能記到這本帳')
    check_refs(db,space,(data.account_id,))
    raw,digest,prefix=api_keys.new_key()
    row=WebhookKey(user_id=user.id,name=data.name,key_hash=digest,prefix=prefix,space_id=None if space.personal else space.space_id,account_id=data.account_id)
    db.add(row);db.commit()
    return {**json_value({k:v for k,v in public(row).items() if k!='key_hash'}),'api_key':raw,'notice':'金鑰只顯示這一次，請立即貼到 iOS 捷徑。'}


@router.delete('/webhook-keys/{kid}')
def key_revoke(kid:str,user=Depends(current_user),db=Depends(get_db)):
    row=db.get(WebhookKey,kid)
    if not row or row.user_id!=user.id:raise HTTPException(404,'找不到金鑰')
    row.revoked_at=row.revoked_at or now();db.commit()
    return {'id':kid,'revoked':True}


# ---------- Accounts ----------

class AccountInput(Strict):
    name:str=Field(min_length=1,max_length=100)
    kind:Literal['bank','cash','credit_card','securities']
    currency:str=Field('TWD',pattern=r'^[A-Z]{3}$')
    opening_balance:Decimal=Field(0,ge=-100000000,le=100000000)
    opening_date:date|None=None
    card_aliases:list[str]=Field(default_factory=list,max_length=10)
    statement_day:int|None=Field(None,ge=1,le=31)
    due_day:int|None=Field(None,ge=1,le=31)
    archived:bool=False
    version:int|None=None
    remind_due:bool|None=None   # 提醒我繳款, for a credit card of one's own; None: as it is

    @field_validator('currency')
    @classmethod
    def known_currency(cls,v):return fx.check(v)

    def fields(self):return self.model_dump(exclude={'version','remind_due'})


def remind_due(db,space,row,on):
    from ..reminders.service import follow_card
    if space.personal:follow_card(db,row,on,now())
    elif on:raise ValueError('共用帳本沒有繳款提醒，只有自己個人帳本的信用卡可以設定')


@router.get('/accounts')
def accounts(space=Depends(current_space),db=Depends(get_db)):
    from ..wealth.queries import account_balances
    rows=account_balances(db,space_id=space.space_id,view=access.view(db,space));shares={}
    if not space.personal:
        shares=dict(db.execute(select(AccountOwner.account_id,AccountOwner.percent).where(AccountOwner.user_id==space.user_id)).all())
        for x in rows:
            if not x.get('shared_by'):x['my_percent']=float(shares.get(x['id'],0))
    if space.can('own'):   # who sees what is the owner's business only
        given={}
        for g in db.scalars(select(AccountGrant).where(AccountGrant.account_id.in_([x['id'] for x in rows if not x.get('shared_by')]))):given.setdefault(g.account_id,[]).append({'kind':g.grantee_kind,'id':g.grantee_id,'level':g.level})
        for x in rows:x['grants']=given.get(x['id'],[])
    if space.personal:
        from ..reminders.models import Reminder
        on=set(db.scalars(select(Reminder.account_id).where(Reminder.user_id==space.user_id,Reminder.follows_card,Reminder.status=='active')))
        for x in rows:x['remind_due']=x['id'] in on
    if space.can('manage'):
        from ..statements.passwords import stored
        have=stored(db,space.space_id)
        for x in rows:x['statement_password']=x['id'] in have   # that there is one; never what it is
    return rows


@router.post('/accounts',status_code=201)
def account_create(data:AccountInput,space=Depends(current_space),db=Depends(get_db)):
    row=LedgerAccount(space_id=space.space_id,**data.fields());db.add(row);db.flush();remind_due(db,space,row,data.remind_due)
    spaces.log(db,space.space_id,space.user_id,'account_created',f'新增帳戶「{row.name}」',row.id,(row.id,))
    if row.currency!=fx.BASE:fx.sync_soon(db,space.user_id)
    db.commit();return json_value(public(row))


@router.put('/accounts/{aid}')
def account_update(aid:str,data:AccountInput,space=Depends(current_space),db=Depends(get_db)):
    row=changeable_account(db,space,aid);fresh(space,row,data.version,lambda x:json_value(public(x)))
    if data.currency!=row.currency and db.scalar(select(LedgerTransaction.id).where(or_(LedgerTransaction.account_id==aid,LedgerTransaction.counter_account_id==aid)).limit(1)):
        raise ValueError('帳戶已有交易，不能更改幣別；請另建帳戶')
    for k,v in data.fields().items():setattr(row,k,v)
    remind_due(db,space,row,data.remind_due)
    if row.currency!=fx.BASE:fx.sync_soon(db,space.user_id)
    spaces.log(db,space.space_id,space.user_id,'account_changed',f'修改帳戶「{row.name}」'+('（已封存）' if row.archived else ''),aid,(aid,))
    db.commit();return json_value(public(row))


class GrantInput(Strict):
    kind:Literal['space','user']
    id:str=Field(min_length=1,max_length=36)
    level:Literal['none','balance','read','full']


@router.put('/accounts/{aid}/grants')
def account_grant(aid:str,data:GrantInput,space=Depends(current_space),db=Depends(get_db)):
    """Show an own account to a household (kind=space), or show a member less of a household account (kind=user)."""
    row=owned(db,LedgerAccount,aid,space,'找不到帳戶',lock=True);clear='none' if data.kind=='space' else 'full'
    if data.kind=='space':
        if not space.personal:raise ValueError('只有自己的帳戶可以分享給共用帳本')
        if data.level=='full':raise ValueError('分享給家人的帳戶只能看，不能讓別人修改')
        home=membership_of(db,data.id,space.user_id)
        if not home:raise ValueError('找不到這本共用帳本')
        rls.allow(db,data.id)   # its activity list says so
        told,summary=data.id,f'{home.display_name} 分享帳戶「{row.name}」（{access.LEVELS[data.level]}）' if data.level!='none' else f'{home.display_name} 停止分享帳戶「{row.name}」'
    else:
        member=membership_of(db,space.space_id,data.id)
        if space.personal or not member:raise ValueError('找不到這位成員')
        if member.role=='owner':raise ValueError('擁有者一定看得到所有帳戶')
        told,summary=space.space_id,f'{member.display_name} 對帳戶「{row.name}」：'+(access.LEVELS[data.level] if data.level!='full' else '依角色')
    old=db.get(AccountGrant,(aid,data.kind,data.id))
    if data.level==clear:
        if old:db.delete(old)
    elif old:old.level=data.level;old.granted_by=space.user_id
    else:db.add(AccountGrant(account_id=aid,grantee_kind=data.kind,grantee_id=data.id,level=data.level,granted_by=space.user_id))
    if old or data.level!=clear:spaces.log(db,told,space.user_id,'account_access',summary,aid,(aid,))
    db.commit();return {'account_id':aid,**data.model_dump()}


def membership_of(db,space_id,user_id):
    from ...core.models import Space,SpaceMember
    row=db.get(SpaceMember,(space_id,user_id));home=db.get(Space,space_id)
    return row if row and not row.left_at and home and home.kind=='household' and not home.archived_at else None


class PercentInput(Strict):percent:Decimal=Field(ge=0,le=100,decimal_places=2)


@router.put('/accounts/{aid}/my-share')
def account_share(aid:str,data:PercentInput,space=Depends(current_space),db=Depends(get_db)):
    """How much of a household account counts in the caller's own net worth."""
    row=owned(db,LedgerAccount,aid,space,'找不到帳戶',lock=True)   # the lock keeps two people from passing 100% together
    if aid in access.view(db,space).unseen:raise HTTPException(404,'找不到帳戶')
    if space.personal:raise ValueError('個人帳戶本來就全部算你的')
    others=db.scalar(select(func.coalesce(func.sum(AccountOwner.percent),0)).where(AccountOwner.account_id==aid,AccountOwner.user_id!=space.user_id))
    if others+data.percent>100:raise ValueError(f'其他成員已經設定 {others.normalize():f}%，合計不能超過 100%')
    old=db.get(AccountOwner,(aid,space.user_id))
    if old and not data.percent:db.delete(old)
    elif old:old.percent=data.percent
    elif data.percent:db.add(AccountOwner(account_id=aid,user_id=space.user_id,percent=data.percent))
    db.commit();return {'account_id':aid,'percent':float(data.percent)}


def changeable_account(db,space,aid):
    row=owned(db,LedgerAccount,aid,space,'找不到帳戶',lock=True);view=access.view(db,space)
    if aid in view.unseen:raise HTTPException(404,'找不到帳戶')
    if aid in view.limited:raise HTTPException(403,'這個帳戶你只能查看')
    return row


# ---------- Categories ----------

class CategoryInput(Strict):
    name:str=Field(min_length=1,max_length=60)
    parent_id:str|None=None
    kind:Literal['expense','income','transfer']='expense'
    monthly_budget:Decimal|None=Field(None,ge=0,le=100000000)
    description:str=Field('',max_length=200)
    sort:int=Field(100,ge=0,le=100000)
    archived:bool=False
    version:int|None=None


@router.get('/categories')
def categories(space=Depends(current_space),db=Depends(get_db)):
    paths=category_map(db,space.space_id)
    return json_value([{**public(x),'path':paths[x.id]['name']} for x in db.scalars(select(Category).where(Category.space_id==space.space_id).order_by(Category.sort,Category.name))])


def check_parent(db,data,space,cid=None):
    if not data.parent_id:return
    parent=db.get(Category,data.parent_id)
    if not parent or parent.space_id!=space.space_id or parent.id==cid:raise ValueError('上層分類不存在')
    if parent.parent_id:raise ValueError('分類只支援兩層')


@router.post('/categories',status_code=201)
def category_create(data:CategoryInput,space=Depends(current_space),db=Depends(get_db)):
    check_parent(db,data,space)
    if db.scalar(select(Category.id).where(Category.space_id==space.space_id,Category.name==data.name)):raise ValueError('分類名稱已存在')
    row=Category(space_id=space.space_id,**data.model_dump(exclude={'version'}));db.add(row);db.flush()
    spaces.log(db,space.space_id,space.user_id,'category_created',f'新增分類「{row.name}」',row.id);db.commit();return json_value(public(row))


@router.put('/categories/{cid}')
def category_update(cid:str,data:CategoryInput,space=Depends(current_space),db=Depends(get_db)):
    row=owned(db,Category,cid,space,'找不到分類',lock=True);fresh(space,row,data.version,lambda x:json_value(public(x)))
    check_parent(db,data,space,cid)
    if db.scalar(select(Category.id).where(Category.space_id==row.space_id,Category.name==data.name,Category.id!=cid)):raise ValueError('分類名稱已存在')
    before=row.monthly_budget
    for k,v in data.model_dump(exclude={'version'}).items():setattr(row,k,v)
    budget=lambda v:'不追蹤' if v is None else f'NT${v:,.0f}'
    spaces.log(db,space.space_id,space.user_id,'category_changed',f'「{row.name}」預算 {budget(before)} → {budget(row.monthly_budget)}' if before!=row.monthly_budget else f'修改分類「{row.name}」',cid)
    db.commit();return json_value(public(row))


# ---------- Transactions ----------

class Part(Strict):
    user_id:str=Field(max_length=36)
    value:Decimal|None=None   # a percentage or an amount; not used for equal parts


class SplitInput(Strict):
    paid_by:str|None=Field(None,max_length=36)   # empty: common money, nobody owes anything
    method:Literal['equal','percent','amount']='equal'
    parts:list[Part]=Field(default_factory=list,max_length=20)

    def pairs(self):return [(p.user_id,p.value) for p in self.parts]


class InvoiceInput(Strict):
    """From a photographed receipt: what keeps the same one from being recorded twice, and whose shop it was."""
    number:str=Field(pattern=r'^[A-Z]{2}[0-9]{8}$')
    date:date
    seller:str=Field('',pattern=r'^([0-9]{8})?$')


class ReceiptItemInput(Strict):
    name:str=Field(min_length=1,max_length=100)
    quantity:str|None=Field(None,max_length=20)
    amount:Decimal|None=Field(None,ge=-100000000,le=100000000)


class ManualInput(Strict):
    amount:Decimal=Field(gt=0,le=100000000)
    merchant:str=Field(min_length=1,max_length=500)
    direction:Literal['expense','income','transfer']='expense'
    occurred_at:datetime
    account_id:str|None=None
    counter_account_id:str|None=None
    counter_amount:Decimal|None=Field(None,gt=0,le=100000000)  # transfers between currencies: what arrived there
    category_id:str|None=None
    note:str=Field('',max_length=500)
    currency:str|None=None  # default: the account's currency
    split:SplitInput|None=None
    invoice:InvoiceInput|None=None
    receipt_items:list[ReceiptItemInput]|None=Field(None,max_length=60)
    receipt_more:int=Field(0,ge=0,le=999)
    # Made on the device that recorded it: sending the same one again returns the first instead of recording twice.
    client_ref:str|None=Field(None,pattern=r'^[0-9a-f-]{36}$')
    recorded_by:str|None=Field(None,max_length=36)   # refused when somebody else is signed in on that device by now

    @field_validator('currency')
    @classmethod
    def known_currency(cls,v):return fx.check(v) if v else None


class TxPatch(Strict):
    category_id:str|None=None
    account_id:str|None=None
    note:str|None=Field(None,max_length=500)
    receipt_items:list[ReceiptItemInput]|None=Field(None,max_length=60)
    direction:Literal['expense','income','transfer']|None=None
    apply_to_same_merchant:bool=True
    version:int|None=None


def _normalize_receipt_items(items):
    from ..scan import receipt
    out=[]
    for x in items:
        nm=' '.join(x.name.split()).strip()[:100]
        if not nm:continue
        qty=(x.quantity or '').strip()[:20] or None
        out.append({'name':nm,'quantity':qty,'amount':receipt.plain(x.amount) if x.amount is not None else None})
    return out


@router.get('/transactions')
def transactions(start:date|None=None,end:date|None=None,status:str|None=None,category_id:str|None=Query(None,max_length=8000),account_id:str|None=None,direction:Literal['expense','income','transfer']|None=None,q:str='',limit:int=Query(200,ge=1,le=2000),space=Depends(current_space),db=Depends(get_db)):
    from ..wealth.queries import visible
    view=access.view(db,space);home=space.space_id;looking=account_id in view.shared
    if account_id in view.hidden:raise HTTPException(404,'找不到帳戶')
    if looking:   # an account another member shows to this household: its transactions, never to be changed
        if view.shared[account_id]!='read':raise HTTPException(404,'找不到帳戶')
        home=db.get(LedgerAccount,account_id).space_id
    query=select(LedgerTransaction).where(visible(home,() if looking else view.hidden))
    if start:query=query.where(LedgerTransaction.occurred_at>=datetime.combine(start,time.min,TZ))
    if end:query=query.where(LedgerTransaction.occurred_at<=datetime.combine(end,time.max,TZ))
    if status:query=query.where(LedgerTransaction.status.in_(status.split(',')))
    if category_id:   # several, separated by commas; 'none' = without a category
        ids=category_id.split(',');query=query.where(or_(LedgerTransaction.category_id.in_([x for x in ids if x!='none']),*([LedgerTransaction.category_id.is_(None)] if 'none' in ids else [])))
    if direction:query=query.where(LedgerTransaction.direction==direction)
    if account_id:query=query.where(or_(LedgerTransaction.account_id==account_id,LedgerTransaction.counter_account_id==account_id))
    if q:query=query.where(or_(LedgerTransaction.merchant_raw.ilike('%'+q+'%'),LedgerTransaction.note.ilike('%'+q+'%')))
    with rls.only(db,home) if looking else nullcontext():cats=category_map(db,home)   # the names belong to the transactions shown
    rows=list(db.scalars(query.order_by(LedgerTransaction.occurred_at.desc()).limit(limit)))
    shares,links=({},{}) if looking else split.details(db,[x.id for x in rows])   # where else a member shared something is their business
    return [{**tx_view(db,x,cats),'editable':not looking and editable(space,view,x),'shares':shares.get(x.id,[]),'shared':links.get(x.id)} for x in rows]


@router.post('/transactions',status_code=201)
def transaction_create(data:ManualInput,space=Depends(current_space),db=Depends(get_db)):
    if data.recorded_by and data.recorded_by!=space.user_id:raise HTTPException(409,{'code':'other_account','message':'這筆是用另一個帳號記的，請用那個帳號登入後再送出'})
    if data.occurred_at.tzinfo is None:raise ValueError('交易時間必須帶時區')
    sent=db.scalar(select(LedgerTransaction).where(LedgerTransaction.space_id==space.space_id,LedgerTransaction.client_ref=='web:'+data.client_ref)) if data.client_ref else None
    if sent:return {**tx_view(db,sent,category_map(db,space.space_id)),'duplicate':True}   # before any check that may fail by now, e.g. an archived account
    check_refs(db,space,(data.account_id,data.counter_account_id),data.category_id)
    from ..scan import receipt
    payload={**data.model_dump(exclude={'split','client_ref','recorded_by','counter_amount','invoice','receipt_items','receipt_more'}),'amount':str(data.amount),'invoice_key':receipt.key(data.invoice.number,data.invoice.date) if data.invoice else None,'client_id':'web:'+data.client_ref if data.client_ref else None}
    # With a reference two equal purchases in a row are two purchases; without one the second counts as a repeat.
    tx,duplicate=ingest(db,payload,source='manual',space_id=space.space_id,user_id=space.user_id,repeat=bool(data.client_ref))
    if duplicate and payload['invoice_key'] and tx.invoice_key==payload['invoice_key'] and not (payload['client_id'] and tx.client_ref==payload['client_id']):
        raise HTTPException(409,{'code':'recorded','message':'這張發票已經記過了'+(f'：{tx.occurred_at.astimezone(TZ):%m/%d} {described(tx)}' if visible_tx(access.view(db,space),tx) else '')})
    if not duplicate and (data.receipt_items is not None or data.invoice is not None):
        items=_normalize_receipt_items(data.receipt_items or [])
        tx.raw_payload={**(tx.raw_payload or {}),'receipt':{'items':items,'more':data.receipt_more,'number':data.invoice.number if data.invoice else '','currency':tx.currency,'from':'invoice' if data.invoice else 'photo'}}
    if data.invoice and data.invoice.seller and not duplicate:
        category=db.get(Category,data.category_id) if data.category_id else None
        if not category or category.name!=data.merchant:rls.allow(db,space.user_id);receipt.remember(db,space.user_id,data.invoice.seller,data.merchant)
    if duplicate and not data.client_ref and not visible_tx(access.view(db,space),tx):tx,duplicate=ingest(db,payload,source='manual',space_id=space.space_id,user_id=space.user_id,repeat=True)
    if data.counter_account_id:tx.counter_account_id=data.counter_account_id
    if data.counter_amount and not duplicate:
        if tx.direction!='transfer' or not tx.counter_account_id:raise ValueError('只有轉到另一個帳戶時才需要填收到的金額')
        if db.get(LedgerAccount,tx.counter_account_id).currency==tx.currency:raise ValueError('兩邊幣別相同，金額也會相同；手續費請另外記一筆支出')
        tx.counter_amount=data.counter_amount
    if data.split and not duplicate and (data.split.parts or data.split.paid_by):split.assign(db,space,tx,data.split.paid_by,data.split.method,data.split.pairs())
    if tx.currency!=fx.BASE and tx.amount_twd is None:fx.sync_soon(db,space.user_id)
    if tx.direction=='transfer' and tx.counter_account_id:bills_paid(db,space)
    db.commit()
    return {**tx_view(db,tx,category_map(db,space.space_id)),'duplicate':duplicate}


def bills_paid(db,space):
    """Money reached a card: a reminder for that bill is done."""
    from ..reminders.service import settle_all
    if space.personal:db.flush();settle_all(db,space.user_id,now())


@router.patch('/transactions/{tid}')
def transaction_patch(tid:str,data:TxPatch,space=Depends(current_space),db=Depends(get_db)):
    tx=own_tx(db,space,tid);cats=category_map(db,space.space_id);fresh(space,tx,data.version,lambda x:tx_view(db,x,cats))
    result={};changes=[];name=lambda c:cats[c]['name'] if c in cats else '未分類'
    fields=data.model_dump(exclude_unset=True);old_category=tx.category_id
    if 'account_id' in fields:
        check_refs(db,space,(data.account_id,))
        if tx.account_id!=data.account_id:changes.append('改帳戶')
        tx.account_id=data.account_id
    if data.receipt_items is not None:
        raw=dict(tx.raw_payload or {})
        if not isinstance(raw.get('receipt'),dict):raise ValueError('這筆交易沒有收據品項，請直接修改備註')
        from ..scan import receipt
        old_rec=raw['receipt']
        items=_normalize_receipt_items(data.receipt_items)
        rec={**old_rec,'items':items}
        tx.raw_payload={**raw,'receipt':rec}
        if data.note is None:tx.note=receipt.sync_note(tx.note,old_rec,rec)
        changes.append('改品項')
    if data.note is not None and data.note!=tx.note:tx.note=data.note;changes.append('改備註')
    if data.direction and data.direction!=tx.direction and (db.scalar(select(TransactionLink.origin_tx_id).where(or_(TransactionLink.origin_tx_id==tid,TransactionLink.tx_id==tid))) or
        (data.direction=='transfer' and db.scalar(select(TransactionShare.user_id).where(TransactionShare.transaction_id==tid).limit(1)))):raise ValueError('這筆已經分帳或分享，請先取消再改類型')
    if data.direction and data.direction!=tx.direction:tx.direction=data.direction;changes.append({'expense':'改成支出','income':'改成收入','transfer':'改成轉帳'}[data.direction])
    if 'category_id' in fields and data.category_id:
        check_refs(db,space,category_id=data.category_id)
        view=access.view(db,space);result=correct(db,tx,data.category_id,data.apply_to_same_merchant,lambda x:editable(space,view,x))
        if result.get('embedding_pending'):embed_soon(db)
        if old_category!=tx.category_id:changes.append(f'分類 {name(old_category)} → {name(tx.category_id)}')
    if changes:spaces.log(db,space.space_id,space.user_id,'tx_changed',f'{described(tx)}：'+'、'.join(changes),tid,(tx.account_id,tx.counter_account_id))
    tx.updated_at=now();db.commit()
    return {**tx_view(db,tx,cats),'editable':True,'learning':result}


@router.delete('/transactions/{tid}')
def transaction_delete(tid:str,version:int|None=None,space=Depends(current_space),db=Depends(get_db)):
    tx=own_tx(db,space,tid);fresh(space,tx,version,lambda x:tx_view(db,x,category_map(db,space.space_id)))
    spaces.log(db,space.space_id,space.user_id,'tx_deleted',f'刪除 {described(tx)}',tid,(tx.account_id,tx.counter_account_id))
    delete_transaction(db,tx);db.commit();return {'id':tid,'deleted':True}


# ---------- Splitting and settling ----------

class SplitPatch(SplitInput):version:int|None=None


@router.put('/transactions/{tid}/split')
def transaction_split(tid:str,data:SplitPatch,space=Depends(current_space),db=Depends(get_db)):
    """Who paid and who bears how much. No parts and no payer: an ordinary household expense."""
    tx=own_tx(db,space,tid);cats=category_map(db,space.space_id);fresh(space,tx,data.version,lambda x:tx_view(db,x,cats))
    split.assign(db,space,tx,data.paid_by,data.method,data.pairs());tx.updated_at=now();db.commit()
    return {**tx_view(db,tx,cats),'editable':True,'shares':split.details(db,[tid])[0].get(tid,[])}


class ShareInput(Strict):
    space_id:str=Field(max_length=36)
    category_id:str|None=Field(None,max_length=36)   # of the household; default: the one with the same name
    method:Literal['equal','percent','amount']='equal'
    parts:list[Part]=Field(default_factory=list,max_length=20)


@router.post('/transactions/{tid}/share',status_code=201)
def transaction_share(tid:str,data:ShareInput,space=Depends(current_space),user=Depends(current_user),db=Depends(get_db)):
    """Put a personal transaction into a household as well: paid by me, borne by whoever is named."""
    home=spaces.resolve(db,user,data.space_id)
    if not space.personal:raise ValueError('只有個人帳本的交易可以分享')
    if not home or home.personal or not home.can('add'):raise ValueError('不能記到這本帳')
    copy=split.share(db,home,own_tx(db,space,tid),data.category_id,data.method,[(p.user_id,p.value) for p in data.parts]);db.commit()
    return {'transaction_id':copy.id,**split.details(db,[tid])[1][tid]}


@router.delete('/transactions/{tid}/share')
def transaction_unshare(tid:str,space=Depends(current_space),user=Depends(current_user),db=Depends(get_db)):
    split.unshare(db,user,own_tx(db,space,tid));db.commit();return {'id':tid,'shared':None}


@router.get('/balances')
def balances(month:str|None=Query(None,pattern=r'^\d{4}-\d{2}$'),space=Depends(current_space),db=Depends(get_db)):
    if space.personal:raise ValueError('個人帳本沒有分帳')
    return split.balances(db,space.space_id,access.view(db,space).hidden,month)


class SettlementInput(Strict):
    from_user:str=Field(max_length=36)
    to_user:str=Field(max_length=36)
    amount:Decimal=Field(gt=0,le=100000000,decimal_places=2)
    settled_on:date|None=None
    note:str=Field('',max_length=200)


@router.get('/settlements')
def settlements(limit:int=Query(50,ge=1,le=500),space=Depends(current_space),db=Depends(get_db)):
    return json_value([{**public(x),'editable':space.can('edit_any') or (space.can('edit_own') and x.created_by==space.user_id)} for x in db.scalars(select(Settlement).where(Settlement.space_id==space.space_id).order_by(Settlement.settled_on.desc(),Settlement.created_at.desc()).limit(limit))])


@router.post('/settlements',status_code=201)
def settlement_create(data:SettlementInput,space=Depends(current_space),db=Depends(get_db)):
    if space.personal:raise ValueError('個人帳本沒有分帳')
    names=spaces.names(db,space.space_id)
    if data.from_user==data.to_user or not {data.from_user,data.to_user}<=set(names):raise ValueError('請選擇這本帳的兩位成員')
    if space.user_id not in (data.from_user,data.to_user) and not space.can('own'):raise ValueError('只能記錄和自己有關的還款')
    today=datetime.now(TZ).date()
    if data.settled_on and data.settled_on>today:raise ValueError('還款日期不可晚於今天')
    row=Settlement(space_id=space.space_id,created_by=space.user_id,**{**data.model_dump(),'settled_on':data.settled_on or today});db.add(row);db.flush()
    spaces.log(db,space.space_id,space.user_id,'settled',f'{names[row.from_user]} 還給 {names[row.to_user]} NT${row.amount:,.2f}'.removesuffix('.00'),row.id);db.commit();return json_value(public(row))


@router.delete('/settlements/{sid}')
def settlement_delete(sid:str,space=Depends(current_space),db=Depends(get_db)):
    row=owned(db,Settlement,sid,space,'找不到還款紀錄',lock=True);names=spaces.names(db,space.space_id)
    if not space.can('edit_any') and row.created_by!=space.user_id:raise HTTPException(403,'這筆還款是其他人記的，不能刪除')
    spaces.log(db,space.space_id,space.user_id,'settlement_deleted',f'刪除還款：{names.get(row.from_user,"")} 還給 {names.get(row.to_user,"")} NT${row.amount:,.2f}'.removesuffix('.00'),sid);db.delete(row);db.commit();return {'id':sid,'deleted':True}


@router.post('/transactions/{tid}/classify',status_code=202)
def transaction_reclassify(tid:str,space=Depends(current_space),db=Depends(get_db)):
    tx=own_tx(db,space,tid)
    if tx.classify_source=='user':raise ValueError('使用者已確認的分類不重新推論')
    tx.status='pending'
    job=enqueue(db,'ledger_classify',{'transaction_id':tid,'force':True,'user_id':space.user_id},queue='ledger',priority=20)
    db.commit();return public(job)


@router.get('/review')
def review(space=Depends(current_space),db=Depends(get_db)):
    from ..wealth.queries import visible
    cats=category_map(db,space.space_id);view=access.view(db,space)
    rows=list(db.scalars(select(LedgerTransaction).where(visible(**view.rows),LedgerTransaction.status.in_(['needs_review','pending'])).order_by(LedgerTransaction.occurred_at.desc()).limit(300)))
    return {'counts':review_counts(db,**view.rows),'items':[{**tx_view(db,x,cats),'editable':editable(space,view,x)} for x in rows]}


class BulkConfirm(Strict):ids:list[str]=Field(min_length=1,max_length=200)


@router.post('/review/confirm-suggestions')
def confirm_suggestions(data:BulkConfirm,space=Depends(current_space),db=Depends(get_db)):
    """Accept the shown suggestion for several review items at once."""
    done=0;view=access.view(db,space)
    for tx in db.scalars(select(LedgerTransaction).where(LedgerTransaction.id.in_(data.ids),LedgerTransaction.space_id==space.space_id,LedgerTransaction.status=='needs_review').with_for_update()):
        if not editable(space,view,tx):continue
        suggestion=(tx.classify_detail or {}).get('suggested_category_id')
        category=db.get(Category,suggestion) if suggestion else None
        if category and category.space_id==space.space_id:correct(db,tx,suggestion,False);tx.version+=1;done+=1
    if done:embed_soon(db);spaces.log(db,space.space_id,space.user_id,'tx_changed',f'採用建議分類，共 {done} 筆')
    db.commit();return {'confirmed':done}


# ---------- Summary ----------

@router.get('/summary')
def summary(month:str|None=Query(None,pattern=r'^\d{4}-\d{2}$'),space=Depends(current_space),db=Depends(get_db)):
    from ..wealth.queries import spending_summary,budget_status,month_range,unconverted_count,hidden_total
    start,end=month_range(month);rows=access.view(db,space).rows
    return {'month':start.strftime('%Y-%m'),'by_category':spending_summary(db,start,end,'category',**rows),'by_day':spending_summary(db,start,end,'day',**rows),'top_merchants':spending_summary(db,start,end,'merchant',**rows)[:10],
            'budgets':budget_status(db,start.strftime('%Y-%m'),**rows),'counts':review_counts(db,**rows),'unconverted':unconverted_count(db,start,end,**rows),'hidden':hidden_total(db,start,end,**rows)}


# ---------- Statement import ----------

class RowInput(Strict):
    date:date
    description:str=Field(min_length=1,max_length=200)
    amount:Decimal=Field(gt=-100000000,lt=100000000,decimal_places=2)   # less than nothing: a payment or a refund

    @field_validator('amount')
    @classmethod
    def not_nothing(cls,v):
        if not v:raise ValueError('金額不可為 0')
        return v


class StatementInput(Strict):
    """What a statement says about itself (modules/statements), as it was read and shown."""
    issuer:str=Field('',max_length=60)
    last4:list[str]=Field(default_factory=list,max_length=10)
    closing:date|None=None
    due:date|None=None
    total:Decimal|None=Field(None,gt=-100000000,lt=100000000)
    minimum:Decimal|None=Field(None,gt=-100000000,lt=100000000)
    new:Decimal|None=Field(None,gt=-100000000,lt=100000000)
    previous:Decimal|None=Field(None,gt=-100000000,lt=100000000)
    paid:Decimal|None=Field(None,gt=-100000000,lt=100000000)


class ImportInput(Strict):
    account_id:str
    csv_text:str|None=Field(None,min_length=1,max_length=1_500_000)
    filename:str=Field('',max_length=200)
    mapping:dict[str,str]=Field(default_factory=dict)
    rows:list[RowInput]|None=Field(None,min_length=1,max_length=500)   # instead of csv_text: read from a PDF or a photo, and confirmed
    statement:StatementInput|None=None
    remind:bool=True
    preview:bool=False   # say what would happen, and do nothing


@router.post('/imports',status_code=201)
def statement_import(data:ImportInput,space=Depends(current_space),user=Depends(current_user),db=Depends(get_db)):
    from ..statements import filing,layout
    account=changeable_account(db,space,data.account_id);stamp=now()
    if (data.csv_text is None)==(data.rows is None):raise ValueError('請選擇檔案')
    if data.rows is not None and account.kind!='credit_card':raise ValueError('PDF 和照片只能匯入信用卡帳戶；銀行帳戶請用 CSV')
    said=data.statement.model_dump(mode='json') if data.statement else None;rows=[r.model_dump() for r in data.rows or []]
    source={'rows':filing.rows_of(rows,account.currency),'detail':{'statement':said}} if data.rows is not None else {'csv_text':data.csv_text,'mapping':{k:v for k,v in data.mapping.items() if k in ('date','description','amount') and v}}
    batch,results,errors=filing.file(db,space,user,data.account_id,filename=data.filename,**source)
    extra={'check':layout.check([{**r,'amount':str(r['amount'])} for r in rows],said)} if said and rows else {}
    if data.preview:answer={'import':json_value(public(batch)),'results':results,'errors':errors,**extra,'reminder':filing.bill(db,space,account,said,stamp) if said else None};db.rollback();return answer
    if said and data.remind:extra['reminder']={'text':filing.remind(db,space,account,said,stamp)[0]}
    if extra.get('reminder') or any(r['direction']=='transfer' for r in results):bills_paid(db,space)
    db.commit();filing.counted(results)
    return {'import':json_value(public(batch)),'results':results,'errors':errors,**extra}


@router.get('/imports')
def statement_imports(space=Depends(current_space),db=Depends(get_db)):
    return json_value([public(x) for x in db.scalars(select(StatementImport).where(StatementImport.space_id==space.space_id,StatementImport.account_id.not_in(access.view(db,space).hidden)).order_by(StatementImport.created_at.desc()).limit(50))])


@router.get('/imports/{iid}')
def statement_import_detail(iid:str,space=Depends(current_space),db=Depends(get_db)):
    batch=owned(db,StatementImport,iid,space,'找不到匯入紀錄')
    if batch.account_id in access.view(db,space).hidden:raise HTTPException(404,'找不到匯入紀錄')
    return json_value({'import':public(batch),'lines':[public(x) for x in db.scalars(select(StatementLine).where(StatementLine.import_id==iid).order_by(StatementLine.occurred_on))]})


# ---------- Settings, memory and embeddings ----------

@router.get('/settings')
def settings_get(db=Depends(get_db)):return ledger_settings.load(db).model_dump()


@router.put('/settings')
def settings_put(data:ledger_settings.LedgerSettings,admin=Depends(require_admin),db=Depends(get_db)):
    ledger_settings.save(db,data);db.commit();return data.model_dump()


@router.get('/embedding/status')
def embedding_status(user=Depends(current_user),db=Depends(get_db)):
    from ..market.models import DocumentChunk
    rls.allow(db,user.id);memory=dict(db.execute(select(MerchantMemory.embedding.is_not(None),func.count()).where(MerchantMemory.space_id==user.id).group_by(MerchantMemory.embedding.is_not(None))).all())
    chunks=dict(db.execute(select(DocumentChunk.embedding.is_not(None),func.count()).group_by(DocumentChunk.embedding.is_not(None))).all())
    return {**embeddings.probe(),'memory':{'embedded':memory.get(True,0),'missing':memory.get(False,0)},'document_chunks':{'embedded':chunks.get(True,0),'missing':chunks.get(False,0)}}


@router.post('/embeddings/rebuild',status_code=202)
def embedding_rebuild(admin=Depends(require_admin),db=Depends(get_db)):
    from ..market.rag import clear_embeddings
    with rls.everything(db):result={**rebuild_memory_embeddings(db),**clear_embeddings(db)}
    job=enqueue(db,'ledger_embed_memory',{'all':True},queue='ledger',priority=60)
    db.commit();return {**result,'job_id':job.id}


@router.get('/memory')
def memory(q:str='',limit:int=Query(200,ge=1,le=1000),space=Depends(current_space),db=Depends(get_db)):
    cats=category_map(db,space.space_id)
    query=select(MerchantMemory).where(MerchantMemory.space_id==space.space_id).order_by(MerchantMemory.hits.desc(),MerchantMemory.updated_at.desc()).limit(limit)
    if q:query=query.where(MerchantMemory.merchant_norm.ilike('%'+q.lower()+'%'))
    view=access.view(db,space)
    if view.hidden:   # a merchant known only from an account this person may not look into gives it away
        from ..wealth.queries import visible
        query=query.where(select(LedgerTransaction.id).where(visible(**view.rows),LedgerTransaction.merchant_norm==MerchantMemory.merchant_norm).exists())
    return [{**json_value({k:v for k,v in public(x).items() if k!='embedding'}),'embedded':x.embedding is not None,'category_name':cats.get(x.category_id,{}).get('name')} for x in db.scalars(query)]


@router.delete('/memory/{mid}')
def memory_delete(mid:str,space=Depends(current_space),db=Depends(get_db)):
    row=owned(db,MerchantMemory,mid,space,'找不到商家記憶')
    db.delete(row);db.commit();return {'id':mid,'deleted':True}


@router.post('/classify-pending',status_code=202)
def classify_pending(space=Depends(current_space),db=Depends(get_db)):
    ids=[x for x in db.scalars(select(LedgerTransaction.id).where(LedgerTransaction.space_id==space.space_id,LedgerTransaction.status=='pending').limit(500))]
    for tid in ids:enqueue(db,'ledger_classify',{'transaction_id':tid,'user_id':space.user_id},queue='ledger',priority=40)
    db.commit();return {'queued':len(ids)}
