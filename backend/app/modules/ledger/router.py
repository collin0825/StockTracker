"""Ledger API. Webhooks authenticate with X-API-Key (bound to one user); every other route works in one space (core/spaces.py)."""
import json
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
from ...core.spaces import current_space
from .models import LedgerAccount,Category,LedgerTransaction,MerchantMemory,WebhookKey,StatementImport,StatementLine
from .service import delete_transaction,embed_soon,ingest,tx_view,category_map,review_counts
from . import settings as ledger_settings
from .classify import correct,rebuild_memory_embeddings
from .reconcile import import_statement
from ..wealth import fx

TZ=ZoneInfo('Asia/Taipei')
router=APIRouter(prefix='/api/v1/ledger',tags=['ledger'])
webhooks=APIRouter(prefix='/api/v1/webhooks',tags=['webhooks'])


class Strict(BaseModel):model_config=ConfigDict(extra='forbid')


def owned(db,model,oid,space,message):
    """Fetch a row by id only if it is in the space; ids from elsewhere look like missing rows."""
    row=db.get(model,oid) if oid else None
    if not row or row.space_id!=space.space_id:raise HTTPException(404,message)
    return row


def check_refs(db,space,account_ids=(),category_id=None):
    for aid in account_ids:
        if aid:
            row=db.get(LedgerAccount,aid)
            if not row or row.space_id!=space.space_id:raise ValueError('帳戶不存在')
    if category_id:
        row=db.get(Category,category_id)
        if not row or row.space_id!=space.space_id:raise ValueError('分類不存在')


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
    key.last_used_at=now()
    return key


def accept(db,key,item):
    try:
        tx,duplicate=ingest(db,item.model_dump(),source='applepay',space_id=key.user_id,user_id=key.user_id)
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

class KeyInput(Strict):name:str=Field(min_length=1,max_length=100)


@router.get('/webhook-keys')
def keys(user=Depends(current_user),db=Depends(get_db)):
    return json_value([{k:v for k,v in public(x).items() if k!='key_hash'} for x in db.scalars(select(WebhookKey).where(WebhookKey.user_id==user.id).order_by(WebhookKey.created_at.desc()))])


@router.post('/webhook-keys',status_code=201)
def key_create(data:KeyInput,user=Depends(current_user),db=Depends(get_db)):
    raw,digest,prefix=api_keys.new_key()
    row=WebhookKey(user_id=user.id,name=data.name,key_hash=digest,prefix=prefix)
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

    @field_validator('currency')
    @classmethod
    def known_currency(cls,v):return fx.check(v)


@router.get('/accounts')
def accounts(space=Depends(current_space),db=Depends(get_db)):
    from ..wealth.queries import account_balances
    return account_balances(db,space_id=space.space_id)


@router.post('/accounts',status_code=201)
def account_create(data:AccountInput,space=Depends(current_space),db=Depends(get_db)):
    row=LedgerAccount(space_id=space.space_id,**data.model_dump());db.add(row);db.flush()
    if row.currency!=fx.BASE:fx.sync_soon(db,space.user_id)
    db.commit();return json_value(public(row))


@router.put('/accounts/{aid}')
def account_update(aid:str,data:AccountInput,space=Depends(current_space),db=Depends(get_db)):
    row=owned(db,LedgerAccount,aid,space,'找不到帳戶')
    if data.currency!=row.currency and db.scalar(select(LedgerTransaction.id).where(or_(LedgerTransaction.account_id==aid,LedgerTransaction.counter_account_id==aid)).limit(1)):
        raise ValueError('帳戶已有交易，不能更改幣別；請另建帳戶')
    for k,v in data.model_dump().items():setattr(row,k,v)
    if row.currency!=fx.BASE:fx.sync_soon(db,space.user_id)
    db.commit();return json_value(public(row))


# ---------- Categories ----------

class CategoryInput(Strict):
    name:str=Field(min_length=1,max_length=60)
    parent_id:str|None=None
    kind:Literal['expense','income','transfer']='expense'
    monthly_budget:Decimal|None=Field(None,ge=0,le=100000000)
    description:str=Field('',max_length=200)
    sort:int=Field(100,ge=0,le=100000)
    archived:bool=False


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
    row=Category(space_id=space.space_id,**data.model_dump());db.add(row);db.commit();return json_value(public(row))


@router.put('/categories/{cid}')
def category_update(cid:str,data:CategoryInput,space=Depends(current_space),db=Depends(get_db)):
    row=owned(db,Category,cid,space,'找不到分類')
    check_parent(db,data,space,cid)
    if db.scalar(select(Category.id).where(Category.space_id==row.space_id,Category.name==data.name,Category.id!=cid)):raise ValueError('分類名稱已存在')
    for k,v in data.model_dump().items():setattr(row,k,v)
    db.commit();return json_value(public(row))


# ---------- Transactions ----------

class ManualInput(Strict):
    amount:Decimal=Field(gt=0,le=100000000)
    merchant:str=Field(min_length=1,max_length=500)
    direction:Literal['expense','income','transfer']='expense'
    occurred_at:datetime
    account_id:str|None=None
    counter_account_id:str|None=None
    category_id:str|None=None
    note:str=Field('',max_length=500)
    currency:str|None=None  # default: the account's currency

    @field_validator('currency')
    @classmethod
    def known_currency(cls,v):return fx.check(v) if v else None


class TxPatch(Strict):
    category_id:str|None=None
    account_id:str|None=None
    note:str|None=Field(None,max_length=500)
    direction:Literal['expense','income','transfer']|None=None
    apply_to_same_merchant:bool=True


@router.get('/transactions')
def transactions(start:date|None=None,end:date|None=None,status:str|None=None,category_id:str|None=Query(None,max_length=8000),account_id:str|None=None,direction:Literal['expense','income','transfer']|None=None,q:str='',limit:int=Query(200,ge=1,le=2000),space=Depends(current_space),db=Depends(get_db)):
    query=select(LedgerTransaction).where(LedgerTransaction.space_id==space.space_id)
    if start:query=query.where(LedgerTransaction.occurred_at>=datetime.combine(start,time.min,TZ))
    if end:query=query.where(LedgerTransaction.occurred_at<=datetime.combine(end,time.max,TZ))
    if status:query=query.where(LedgerTransaction.status.in_(status.split(',')))
    if category_id:   # several, separated by commas; 'none' = without a category
        ids=category_id.split(',');query=query.where(or_(LedgerTransaction.category_id.in_([x for x in ids if x!='none']),*([LedgerTransaction.category_id.is_(None)] if 'none' in ids else [])))
    if direction:query=query.where(LedgerTransaction.direction==direction)
    if account_id:query=query.where(LedgerTransaction.account_id==account_id)
    if q:query=query.where(or_(LedgerTransaction.merchant_raw.ilike('%'+q+'%'),LedgerTransaction.note.ilike('%'+q+'%')))
    cats=category_map(db,space.space_id)
    return [tx_view(db,x,cats) for x in db.scalars(query.order_by(LedgerTransaction.occurred_at.desc()).limit(limit))]


@router.post('/transactions',status_code=201)
def transaction_create(data:ManualInput,space=Depends(current_space),db=Depends(get_db)):
    if data.occurred_at.tzinfo is None:raise ValueError('交易時間必須帶時區')
    check_refs(db,space,(data.account_id,data.counter_account_id),data.category_id)
    payload={**data.model_dump(),'amount':str(data.amount),'client_id':None}
    tx,duplicate=ingest(db,payload,source='manual',space_id=space.space_id,user_id=space.user_id)
    if data.counter_account_id:tx.counter_account_id=data.counter_account_id
    if tx.currency!=fx.BASE and tx.amount_twd is None:fx.sync_soon(db,space.user_id)
    db.commit()
    return {**tx_view(db,tx,category_map(db,space.space_id)),'duplicate':duplicate}


@router.patch('/transactions/{tid}')
def transaction_patch(tid:str,data:TxPatch,space=Depends(current_space),db=Depends(get_db)):
    tx=db.scalar(select(LedgerTransaction).where(LedgerTransaction.id==tid,LedgerTransaction.space_id==space.space_id).with_for_update())
    if not tx:raise HTTPException(404,'找不到交易')
    result={}
    fields=data.model_dump(exclude_unset=True)
    if 'account_id' in fields:
        check_refs(db,space,(data.account_id,))
        tx.account_id=data.account_id
    if data.note is not None:tx.note=data.note
    if data.direction:tx.direction=data.direction
    if 'category_id' in fields and data.category_id:
        check_refs(db,space,category_id=data.category_id)
        result=correct(db,tx,data.category_id,data.apply_to_same_merchant)
        if result.get('embedding_pending'):embed_soon(db)
    tx.updated_at=now();db.commit()
    return {**tx_view(db,tx,category_map(db,space.space_id)),'learning':result}


@router.delete('/transactions/{tid}')
def transaction_delete(tid:str,space=Depends(current_space),db=Depends(get_db)):
    tx=owned(db,LedgerTransaction,tid,space,'找不到交易')
    delete_transaction(db,tx);db.commit();return {'id':tid,'deleted':True}


@router.post('/transactions/{tid}/classify',status_code=202)
def transaction_reclassify(tid:str,space=Depends(current_space),db=Depends(get_db)):
    tx=owned(db,LedgerTransaction,tid,space,'找不到交易')
    if tx.classify_source=='user':raise ValueError('使用者已確認的分類不重新推論')
    tx.status='pending'
    job=enqueue(db,'ledger_classify',{'transaction_id':tid,'force':True,'user_id':space.user_id},queue='ledger',priority=20)
    db.commit();return public(job)


@router.get('/review')
def review(space=Depends(current_space),db=Depends(get_db)):
    cats=category_map(db,space.space_id)
    rows=list(db.scalars(select(LedgerTransaction).where(LedgerTransaction.space_id==space.space_id,LedgerTransaction.status.in_(['needs_review','pending'])).order_by(LedgerTransaction.occurred_at.desc()).limit(300)))
    return {'counts':review_counts(db,space.space_id),'items':[tx_view(db,x,cats) for x in rows]}


class BulkConfirm(Strict):ids:list[str]=Field(min_length=1,max_length=200)


@router.post('/review/confirm-suggestions')
def confirm_suggestions(data:BulkConfirm,space=Depends(current_space),db=Depends(get_db)):
    """Accept the shown suggestion for several review items at once."""
    done=0
    for tx in db.scalars(select(LedgerTransaction).where(LedgerTransaction.id.in_(data.ids),LedgerTransaction.space_id==space.space_id,LedgerTransaction.status=='needs_review').with_for_update()):
        suggestion=(tx.classify_detail or {}).get('suggested_category_id')
        category=db.get(Category,suggestion) if suggestion else None
        if category and category.space_id==space.space_id:correct(db,tx,suggestion,False);done+=1
    if done:embed_soon(db)
    db.commit();return {'confirmed':done}


# ---------- Summary ----------

@router.get('/summary')
def summary(month:str|None=Query(None,pattern=r'^\d{4}-\d{2}$'),space=Depends(current_space),db=Depends(get_db)):
    from ..wealth.queries import spending_summary,budget_status,month_range,unconverted_count
    start,end=month_range(month);s=space.space_id
    return {'month':start.strftime('%Y-%m'),'by_category':spending_summary(db,start,end,'category',space_id=s),'by_day':spending_summary(db,start,end,'day',space_id=s),'top_merchants':spending_summary(db,start,end,'merchant',space_id=s)[:10],'budgets':budget_status(db,start.strftime('%Y-%m'),space_id=s),'counts':review_counts(db,s),'unconverted':unconverted_count(db,start,end,space_id=s)}


# ---------- Statement import ----------

class ImportInput(Strict):
    account_id:str
    csv_text:str=Field(min_length=1,max_length=1_500_000)
    filename:str=Field('',max_length=200)
    mapping:dict[str,str]=Field(default_factory=dict)


@router.post('/imports',status_code=201)
def statement_import(data:ImportInput,space=Depends(current_space),db=Depends(get_db)):
    config=ledger_settings.load(db)
    batch,results,created,errors=import_statement(db,data.account_id,data.csv_text,data.filename,{k:v for k,v in data.mapping.items() if k in ('date','description','amount') and v},config.match_window_days,space_id=space.space_id)
    for tid in created:enqueue(db,'ledger_classify',{'transaction_id':tid,'user_id':space.user_id},queue='ledger',priority=40)
    db.commit()
    return {'import':json_value(public(batch)),'results':results,'errors':errors}


@router.get('/imports')
def statement_imports(space=Depends(current_space),db=Depends(get_db)):
    return json_value([public(x) for x in db.scalars(select(StatementImport).where(StatementImport.space_id==space.space_id).order_by(StatementImport.created_at.desc()).limit(50))])


@router.get('/imports/{iid}')
def statement_import_detail(iid:str,space=Depends(current_space),db=Depends(get_db)):
    batch=owned(db,StatementImport,iid,space,'找不到匯入紀錄')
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
    memory=dict(db.execute(select(MerchantMemory.embedding.is_not(None),func.count()).where(MerchantMemory.space_id==user.id).group_by(MerchantMemory.embedding.is_not(None))).all())
    chunks=dict(db.execute(select(DocumentChunk.embedding.is_not(None),func.count()).group_by(DocumentChunk.embedding.is_not(None))).all())
    return {**embeddings.probe(),'memory':{'embedded':memory.get(True,0),'missing':memory.get(False,0)},'document_chunks':{'embedded':chunks.get(True,0),'missing':chunks.get(False,0)}}


@router.post('/embeddings/rebuild',status_code=202)
def embedding_rebuild(admin=Depends(require_admin),db=Depends(get_db)):
    from ..market.rag import clear_embeddings
    result={**rebuild_memory_embeddings(db),**clear_embeddings(db)}
    job=enqueue(db,'ledger_embed_memory',{'all':True},queue='ledger',priority=60)
    db.commit();return {**result,'job_id':job.id}


@router.get('/memory')
def memory(q:str='',limit:int=Query(200,ge=1,le=1000),space=Depends(current_space),db=Depends(get_db)):
    cats=category_map(db,space.space_id)
    query=select(MerchantMemory).where(MerchantMemory.space_id==space.space_id).order_by(MerchantMemory.hits.desc(),MerchantMemory.updated_at.desc()).limit(limit)
    if q:query=query.where(MerchantMemory.merchant_norm.ilike('%'+q.lower()+'%'))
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
