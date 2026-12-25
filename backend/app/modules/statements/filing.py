"""What becomes of a statement: which card it belongs to, the import, and the reminder to pay it."""
from datetime import date
from decimal import Decimal
from sqlalchemy import select
from ...core import metrics,spaces
from ...workflows import enqueue
from ..ledger import access,split
from ..ledger import settings as ledger_settings
from ..ledger.models import LedgerAccount
from ..ledger.reconcile import import_statement
from ..reminders import reader,service
from ..reminders.service import day_text,money,title,today

NAMES={'text':'PDF 帳單','model':'帳單'}


# ---------- which card ----------

def cards(db,space):
    """Credit cards of this ledger that the person may change."""
    A=LedgerAccount;return list(db.scalars(select(A).where(A.space_id==space.space_id,A.kind=='credit_card',A.archived.is_(False),A.id.not_in(access.view(db,space).limited)).order_by(A.name)))


def card_of(mine,x,opened=None):
    """The card a statement is about: by its number, its bank, or whose password opened the file."""
    by_number={a.id:a for last in x['last4'] for a in [reader.match_card(None,None,'',last,mine=mine)[0]] if a}
    if len(by_number)==1:return next(iter(by_number.values()))
    found=reader.match_card(None,None,x['issuer'],x['last4'][0] if x['last4'] else '',mine=mine)[0] if not by_number else None
    return found or next((a for a in mine if a.id==opened),None)


# ---------- the import ----------

def rows_of(rows,currency):
    """As the import of a CSV file has them."""
    return [{'line':n,'date':date.fromisoformat(str(x['date'])),'description':x['description'],'amount':abs(Decimal(x['amount'])),'currency':currency,'negative':Decimal(x['amount'])<0} for n,x in enumerate(rows,1)]


def file(db,space,user,account_id,*,filename='',**source):
    """Compare with the ledger, record what is missing, and what follows from it. (batch, results, errors)"""
    batch,results,created,errors=import_statement(db,account_id,filename=filename,window_days=ledger_settings.load(db).match_window_days,space_id=space.space_id,user_id=space.user_id,**source)
    if space.personal:split.rebill(db,user,[r['transaction_id'] for r in results if r['billed']])
    spaces.log(db,space.space_id,space.user_id,'imported',f'匯入帳單「{batch.filename or "CSV"}」：對到 {batch.matched}、新增 {batch.created}',batch.id,(account_id,))
    for tid in created:enqueue(db,'ledger_classify',{'transaction_id':tid,'user_id':space.user_id},queue='ledger',priority=40)
    return batch,results,errors


def trial(db,*args,**kwargs):
    """What file() would do. Nothing of it stays."""
    nested=db.begin_nested()
    try:batch,results,_=file(db,*args,**kwargs);return {'matched':batch.matched,'created':batch.created,'skipped':batch.skipped,'rows':batch.rows},results
    finally:nested.rollback()


def counted(results):
    for r in results:metrics.RECONCILE.labels(r['status']).inc()


def paid(db,space,stamp):
    """Money reached a card: a reminder for that bill is done."""
    if space.personal:db.flush();service.settle_all(db,space.user_id,stamp)


# ---------- the reminder ----------

def bill(db,space,account,x,stamp):
    """What the statement means for the reminder of its card: {what: update | create | clear | None, text}; None when there is nothing to say."""
    due=x.get('due') and date.fromisoformat(str(x['due']));total=None if x.get('total') is None else Decimal(x['total'])
    if not space.personal or not account or not due:return None
    day=today(stamp);when=day_text(due,day)
    if due<day:return {'what':None,'text':f'繳款日 {when} 已經過了，不更新提醒。'}
    same=service.same_bill(db,space.user_id,account.id,due);amount='' if total is None else f'，應繳 {money(total,account.currency)}'
    if total is not None and total<=0:return {'what':'clear' if same else None,'text':'這一期不用繳款，'+(f'「{same.name}」這一期不會再提醒。' if same else '不設定提醒。')}
    return {'what':'update','text':f'更新繳款提醒「{same.name}」：{when} 截止{amount}'} if same else {'what':'create','text':f'設定繳款提醒：{when} 截止{amount}'}


def remind(db,space,account,x,stamp):
    """Do what bill() said. The words for it, and the reminder."""
    plan=bill(db,space,account,x,stamp)
    if not plan or not plan['what']:return plan and plan['text'],None
    due=date.fromisoformat(str(x['due']));total=None if x.get('total') is None else Decimal(x['total'])
    known={k:v for k,v in (('bank',reader.bank_of(x.get('issuer'))),('last4',(x.get('last4') or [None])[0]),('minimum',str(x['minimum']) if x.get('minimum') and Decimal(x['minimum']) else None),('closing',str(x['closing']) if x.get('closing') else None)) if v}
    r=service.same_bill(db,space.user_id,account.id,due)
    if r:
        service.apply_bill(db,r,due,total,stamp,known);said='已更新繳款提醒'
        if plan['what']=='clear':service.close(db,r,stamp,'paid',how='nothing');return plan['text'],None
    else:
        r=service.make(db,space.user_id,stamp,name=account.name+('費' if account.name.endswith('卡') else ' 卡費'),due=due,kind='card',account_id=account.id,amount=total,currency=account.currency,source='statement',detail=known);said='已設定繳款提醒'
    text=f'{said}：{title(r)}，{day_text(due,today(stamp))}截止。'
    if service.settle(db,r,stamp):return '帳上已經有這一期的繳款，視為已繳，不會再提醒。',None
    return text,r
