"""Reminders: their periods, what is sent when, and paying (docs/telegram.md).

A reminder is about one period at a time. For each period there is a fixed list of moments: so many
days before, on the day, the day after (once), and a later day the person asked for. `next_at` is the
earliest of them that is still to come, so the scheduler only looks at rows that have something to do.
Whatever was missed while the computer was off is due together: the newest is sent, the others are only
written down. `reminder_events` has one row for each moment of each period, and that row, not a clock,
is what keeps two schedulers or a restart from sending it twice.
"""
import logging
from datetime import date,datetime,timedelta
from decimal import Decimal
from sqlalchemy import delete,or_,select
from sqlalchemy.dialects.postgresql import insert
from ...core import rls
from ...core.catchup import TZ,at
from ...models import Outbox
from ...workflows import enqueue
from ..ledger.models import Category,LedgerAccount,LedgerTransaction
from ..wealth import fx
from .models import Reminder,ReminderEvent
from .words import DEFAULT_DAYS,DEFAULT_TIME,following,first_from,on_day

SOON=7                          # days; what the overview shows
DRAFT_HOURS=48                  # an unanswered question
GIVE_UP=timedelta(days=3)       # Telegram was out of reach for this long
KEEP=timedelta(days=30)         # delivery records of reminders
SAME_PERIOD=15                  # days between two due dates that are about the same bill
NEAR=timedelta(days=5)          # a payment reaches the statement a few days later
WEEKDAY='一二三四五六日'
LIMIT=200
log=logging.getLogger(__name__)


def today(stamp):return stamp.astimezone(TZ).date()
def money(value,currency=fx.BASE):
    text=f'{value:,.2f}'.removesuffix('.00');return text+' 元' if currency==fx.BASE else f'{currency} {text}'
def day_text(day,now):return (f'{day:%Y/%m/%d}' if day.year!=now.year else f'{day:%m/%d}')+f'（{WEEKDAY[day.weekday()]}）'
def title(r):return r.name+(f' {money(r.amount,r.currency)}' if r.amount is not None else '')
def is_payment(r):return r.kind=='card' or r.amount is not None or any(c in r.name for c in ('費','稅','租','貸','繳','帳單','保險','罰單','學費'))
def of_month(day):return '的月底' if day==31 else f' {day} 日'
def rhythm(r):
    if r.repeat=='weekly':return '每週'+WEEKDAY[r.cycle_on.weekday()]
    if r.repeat=='monthly':return '每月底' if r.anchor_day==31 else f'每月 {r.anchor_day} 日'
    if r.repeat=='bimonthly':return f'每兩個月{of_month(r.anchor_day)}（{"單" if r.cycle_on.month%2 else "雙"}月）'
    if r.repeat=='yearly':return f'每年 {r.cycle_on.month}/{r.cycle_on.day}'
    return ''


# ---------- the moments of a period ----------

def moments(r):
    """[(time, step)] of the open period, oldest first."""
    found=[(at(r.due_on-timedelta(days=d),r.remind_at),f'd{d}') for d in r.days_before]+[(at(r.due_on+timedelta(days=1),r.remind_at),'late')]
    if r.snoozed_to:found.append((at(r.snoozed_to,r.remind_at),f'again:{r.snoozed_to}'))
    return sorted(found,key=lambda x:(x[0],not x[1].startswith('again')))   # at the same time the planned one counts


def turn(r):
    """When the next period takes over although nobody said that this one was paid."""
    due=following(r.cycle_on,r.repeat,r.anchor_day)
    return max(at(due-timedelta(days=max(r.days_before,default=0)),r.remind_at),at(r.due_on+timedelta(days=1),r.remind_at))


def schedule(r,stamp):
    """Only what is still to come: a new or changed reminder does not make up for the past."""
    if r.status!='active':r.next_at=None;return r
    times=[t for t,_ in moments(r)]+([turn(r)] if r.repeat!='none' else [])
    r.next_at=min((t for t in times if t>stamp),default=None);return r


def to_come(r,stamp):return [t for t,step in moments(r) if t>stamp and step!='late'] if r.status in ('active','draft') and r.due_on else []


# ---------- making and changing ----------

def check_account(db,user_id,account_id):
    row=db.get(LedgerAccount,account_id) if account_id else None
    if account_id and (not row or row.space_id!=user_id or row.kind!='credit_card' or row.archived):raise ValueError('找不到這張信用卡。提醒只能連到自己個人帳本的信用卡')
    return row


def set_due(r,due,anchor=None):
    """A new date for this reminder and its rhythm."""
    r.due_on=r.cycle_on=due;r.anchor_day=anchor or due.day;r.snoozed_to=None


def make(db,user_id,stamp,*,name,due=None,anchor=None,kind='other',account_id=None,amount=None,currency=fx.BASE,repeat='none',remind_at=None,days=None,status='active',source='web',client_ref=None,detail=None,follows_card=False):
    r=Reminder(user_id=user_id,name=name.strip()[:100],kind=kind,account_id=account_id,amount=None if amount is None else Decimal(amount),currency=currency,repeat=repeat,remind_at=remind_at or DEFAULT_TIME,
        days_before=sorted(set(DEFAULT_DAYS if days is None else days),reverse=True),status=status,source=source,client_ref=client_ref,detail=detail or {},follows_card=follows_card,updated_at=stamp)
    if due:set_due(r,due,anchor)
    db.add(r);schedule(r,stamp) if due else None;db.flush();return r


def touch(db,r,stamp):r.updated_at=stamp;schedule(r,stamp);db.flush();return r


def own(db,user_id,rid,lock=True):
    r=db.get(Reminder,rid,with_for_update=lock) if rid else None
    return r if r and r.user_id==user_id else None


def resume(db,r,stamp):
    """Going on after a stop, with the next date of the rhythm. What was in between is not made up for."""
    while r.repeat!='none' and r.due_on<today(stamp):r.due_on=r.cycle_on=following(r.cycle_on,r.repeat,r.anchor_day)
    r.status='active';r.snoozed_to=None;return touch(db,r,stamp)


def follow_card(db,account,on,stamp):
    """The switch 提醒我繳款 on a credit card, and the same rhythm after the due day changed. `on` None: as it was."""
    if account.kind!='credit_card' and not on:on=False
    r=db.scalar(select(Reminder).where(Reminder.account_id==account.id,Reminder.follows_card).with_for_update())
    if on is None:on=bool(r and r.status=='active')
    if on and not account.archived:
        if account.kind!='credit_card' or not account.due_day:raise ValueError('請先填繳款日，才能提醒你繳款')
        if not r:   # one that was made by message for the same card becomes this one
            r=db.scalar(select(Reminder).where(Reminder.account_id==account.id,Reminder.repeat=='monthly',Reminder.status.in_(('active','paused'))).order_by(Reminder.created_at).limit(1).with_for_update())
            if r:r.follows_card=True
        first=first_from(today(stamp),'monthly',account.due_day)
        if not r:return make(db,account.space_id,stamp,name=account.name+('費' if account.name.endswith('卡') else ' 卡費'),due=first,anchor=account.due_day,kind='card',account_id=account.id,currency=account.currency,repeat='monthly',follows_card=True)
        if r.anchor_day!=account.due_day or r.repeat!='monthly' or r.status!='active':
            moved=on_day(r.due_on.year,r.due_on.month,account.due_day);r.repeat='monthly';set_due(r,moved if moved>=today(stamp) and r.status=='active' else first,account.due_day);r.status='active'
        return touch(db,r,stamp)
    if r and r.status=='active':r.status='paused';touch(db,r,stamp)
    return r


# ---------- the end of a period ----------

def period(db,r,due):return db.get(ReminderEvent,(r.id,due,'over'))


def close(db,r,stamp,result,*,how='',transactions=(),transaction_id=None):
    """This period is over: `paid` or `missed`. Goes on with the next one, or ends."""
    event=ReminderEvent(reminder_id=r.id,due_on=r.due_on,step='over',result=result,amount=r.amount,transaction_id=transaction_id,note=how,detail={'cycle_on':r.cycle_on.isoformat(),'transactions':list(transactions)},at=stamp)
    event=db.merge(event);coming=following(r.cycle_on,r.repeat,r.anchor_day)
    if coming:
        r.due_on=r.cycle_on=coming;r.snoozed_to=None
        if r.kind=='card':r.amount=None;r.detail={k:v for k,v in r.detail.items() if k not in ('minimum','by_hand','closing')}   # every statement has its own
    else:r.status='done' if result=='paid' else r.status
    touch(db,r,stamp);return event


def pay(db,r,due,stamp,how):
    """The person says that the period `due` is paid. (event, whether this was new)."""
    if r.due_on==due and r.status in ('active','paused'):return close(db,r,stamp,'paid',how=how),True
    event=period(db,r,due)
    if event and event.result=='missed':event.result='paid';event.note=how;event.at=stamp;db.flush();return event,True   # an old message, answered late
    return event,False


def unpay(db,r,due,stamp):
    """Take it back, with the transfer that was recorded for it."""
    event=period(db,r,due)
    if not event or event.result!='paid':return False
    tx=db.get(LedgerTransaction,event.transaction_id) if event.transaction_id else None
    if tx and tx.is_reconciled:raise ValueError('這筆繳款已經和帳單對過帳，請到網站處理。')
    if tx:
        from ..ledger.service import delete_transaction
        delete_transaction(db,tx)
    r.due_on=due;r.cycle_on=date.fromisoformat(event.detail['cycle_on']);r.amount=event.amount;r.snoozed_to=None;r.status='active'
    db.delete(event);touch(db,r,stamp);return True


# ---------- what the ledger already knows ----------

def _window(r,account):
    """From when a transfer to the card is about this bill."""
    if r.detail.get('closing'):return date.fromisoformat(r.detail['closing'])+timedelta(days=1)   # the statement said which day it was made
    if account and account.statement_day:
        day=on_day(r.due_on.year,r.due_on.month,account.statement_day);return day if day<r.due_on else on_day(r.due_on.year,r.due_on.month-1,account.statement_day)
    return on_day(r.due_on.year,r.due_on.month-1,r.due_on.day)+timedelta(days=1)


def _used(db,r):
    rows=db.execute(select(ReminderEvent.transaction_id,ReminderEvent.detail).where(ReminderEvent.reminder_id==r.id,ReminderEvent.step=='over')).all()
    return {x for tx,detail in rows for x in [tx,*detail.get('transactions',[])] if x}


def transfers(db,r,start,end):
    """Money that reached the card in these days and did not pay another period, newest first."""
    T=LedgerTransaction;used=_used(db,r)
    return [t for t in db.scalars(select(T).where(T.space_id==r.user_id,T.direction=='transfer',T.counter_account_id==r.account_id,T.occurred_at>=at(start,'00:00'),T.occurred_at<at(end+timedelta(days=1),'00:00')).order_by(T.occurred_at.desc())) if t.id not in used]


def _arrived(t,currency):return t.counter_amount if t.counter_amount is not None else t.amount if t.currency==currency else Decimal(0)


def settle(db,r,stamp):
    """Transfers of this period that cover the bill: paid, without anybody pressing a button."""
    if r.status!='active' or not r.account_id or not r.amount or r.detail.get('by_hand'):return None   # by_hand: the person said that the transfer was something else
    found=transfers(db,r,_window(r,db.get(LedgerAccount,r.account_id)),today(stamp))
    if not found or sum(_arrived(t,r.currency) for t in found)<r.amount:return None
    return close(db,r,stamp,'paid',how='transfer',transactions=[t.id for t in found])


def settle_all(db,user_id,stamp):
    """After a transfer was recorded or a statement was imported."""
    rows=db.scalars(select(Reminder).where(Reminder.user_id==user_id,Reminder.status=='active',Reminder.account_id.is_not(None),Reminder.amount>0).with_for_update()).all()
    return [r.id for r in rows if settle(db,r,stamp)]


def payers(db,r):
    """Accounts the card can be paid from."""
    A=LedgerAccount;return list(db.scalars(select(A).where(A.space_id==r.user_id,A.kind.in_(('bank','cash')),A.currency==r.currency,A.archived.is_(False)).order_by(A.kind,A.name).limit(8)))


def record_payment(db,r,due,account_id,stamp,source='manual'):
    """One transfer for a period that was paid; the one that is already in the ledger, if there is one."""
    event=period(db,r,due);account=next((a for a in payers(db,r) if a.id==account_id),None)
    if not event or event.result!='paid' or not r.account_id or not event.amount:raise ValueError('這一期沒有可以記帳的金額，請到網站的「記帳總覽」新增轉帳。')
    if not account:raise ValueError('找不到這個帳戶。')
    if event.transaction_id or event.detail.get('transactions'):raise ValueError('這一期的繳款已經記過帳了。')
    known=next((t for t in transfers(db,r,today(stamp-NEAR),today(stamp)) if _arrived(t,r.currency)==event.amount and t.account_id in (None,account.id)),None)
    if known:   # from an imported statement, which does not say where the money came from
        known.account_id=known.account_id or account.id;event.detail={**event.detail,'transactions':[known.id]};db.flush();return known,False
    from ..ledger.service import ingest
    category=db.scalar(select(Category.id).where(Category.space_id==r.user_id,Category.kind=='transfer',Category.name=='信用卡繳款',Category.archived.is_(False)))
    tx,_=ingest(db,{'amount':str(event.amount),'currency':r.currency,'merchant':f'繳 {db.get(LedgerAccount,r.account_id).name}','direction':'transfer','occurred_at':stamp,'account_id':account.id,'category_id':category,'client_id':f'pay:{r.id}:{due:%y%m%d}'},
        source=source,space_id=r.user_id,user_id=r.user_id,enqueue_job=False,repeat=True)
    tx.counter_account_id=r.account_id
    if tx.status=='pending':tx.status='classified';tx.classify_source='rule'
    event.transaction_id=tx.id;db.flush();return tx,True


# ---------- a bill ----------

def same_bill(db,user_id,account_id,due,detail=None,besides=None):
    """The reminder this bill belongs to already: the same card, the same period."""
    detail=detail or {};rows=[r for r in db.scalars(select(Reminder).where(Reminder.user_id==user_id,Reminder.status=='active',Reminder.kind=='card').order_by(Reminder.created_at)) if r.id!=besides]
    if account_id:rows=[r for r in rows if r.account_id==account_id]
    else:rows=[r for r in rows if detail.get('last4') and r.detail.get('last4')==detail['last4'] and r.detail.get('bank')==detail.get('bank')]
    near=[r for r in rows if abs((r.due_on-due).days)<=SAME_PERIOD]
    return min(near,key=lambda r:abs((r.due_on-due).days)) if near else next((r for r in rows if r.repeat=='monthly' and r.due_on<due),None)


def apply_bill(db,r,due,amount,stamp,detail=None):
    """What the new statement says, for the period it is about; the rhythm stays."""
    while r.repeat=='monthly' and (due-r.due_on).days>SAME_PERIOD:close(db,r,stamp,'missed')   # a new bill: the old period is over
    r.due_on=due;r.snoozed_to=None;r.detail={**r.detail,**(detail or {})}
    if amount is not None:r.amount=Decimal(amount)
    touch(db,r,stamp);return r


# ---------- sending ----------

def _tick(db,r,stamp,listening):
    start=r.next_at;queued=0
    while r.status=='active' and (settle(db,r,stamp) or r.repeat!='none' and turn(r)<=stamp and close(db,r,stamp,'missed')):start=stamp-timedelta(days=400)   # of a new period: everything up to now
    passed=[s for t,s in moments(r) if start<=t<=stamp] if r.status=='active' else []
    schedule(r,stamp)
    for step in passed:
        newest=step==passed[-1];send=newest and r.user_id in listening
        new=db.execute(insert(ReminderEvent).values(reminder_id=r.id,due_on=r.due_on,step=step,result='queued' if send else 'skipped',note='' if send or not newest else '沒有連接 Telegram，或關閉了這種通知',detail={},at=stamp).on_conflict_do_nothing()).rowcount
        if new and send:
            queued+=1;enqueue(db,'reminder_send',{'reminder_id':r.id,'due_on':r.due_on.isoformat(),'step':step,'user_id':r.user_id},queue='ledger',priority=5,dedup_key=f'reminder:{r.id}:{r.due_on}:{step}')
    db.flush();return queued


def tick(db,stamp):
    """Everything whose moment has come. Called every 15 seconds, by as many schedulers as there are."""
    from ...telegram import recipients
    queued=0
    with rls.everything(db):
        rows=db.scalars(select(Reminder).where(Reminder.status=='active',Reminder.next_at<=stamp).order_by(Reminder.next_at).limit(LIMIT).with_for_update(skip_locked=True)).all()
        listening={uid for uid,_ in recipients(db,'reminders')} if rows else set()
        for r in rows:
            try:
                with db.begin_nested():queued+=_tick(db,r,stamp,listening)
            except Exception as exc:   # one that cannot be worked out (made by a newer release) must not silence the others
                log.warning('Reminder skipped for an hour: %s',type(exc).__name__);db.refresh(r);r.next_at=stamp+timedelta(hours=1);db.flush()
    return queued


def tidy(db,stamp):
    """Questions nobody answered, and old delivery records."""
    with rls.everything(db):db.execute(delete(Reminder).where(Reminder.status=='draft',Reminder.updated_at<stamp-timedelta(hours=DRAFT_HOURS)))
    db.execute(delete(Outbox).where(Outbox.report_id.like('reminder:%'),Outbox.created_at<stamp-KEEP,Outbox.status!='sending'))


def message(r,stamp):
    """What a reminder says; written when it is sent, so that it is right after a delay as well."""
    now=today(stamp);left=(r.due_on-now).days;when=day_text(r.due_on,now);paying=is_payment(r)
    line=f'{left} 天後到期：{when}' if left>1 else f'明天到期：{when}' if left==1 else f'今天到期：{when}' if left==0 else f'昨天到期：{when}，{"繳了嗎？" if paying else "完成了嗎？"}' if left==-1 else f'已過期 {-left} 天：{when}，{"繳了嗎？" if paying else "完成了嗎？"}'
    lines=[f'【提醒】{title(r)}',line]
    if r.detail.get('minimum'):lines.append(f'最低應繳 {money(Decimal(r.detail["minimum"]),r.currency)}')
    return '\n'.join(lines)


def prepare(db,p,stamp):
    """Job `reminder_send`: the message as it has to be now, or nothing when it is no longer needed."""
    from ...telegram import configuration,ready
    from .bot import buttons
    rls.allow(db,p['user_id']);r=own(db,p['user_id'],p['reminder_id']);due=date.fromisoformat(p['due_on'])
    event=db.get(ReminderEvent,(r.id,due,p['step'])) if r else None
    if not event or r.status!='active' or r.due_on!=due:return {'status':'not_needed'}
    newer=db.scalar(select(ReminderEvent.step).where(ReminderEvent.reminder_id==r.id,ReminderEvent.due_on==due,ReminderEvent.result=='queued',ReminderEvent.at>event.at).limit(1))
    if newer or stamp-event.at>GIVE_UP:return {'status':'too_late'}
    if not ready(configuration(db,r.user_id),'reminders'):return {'status':'telegram_disabled'}
    key=f'reminder:{r.id}:{due}:{p["step"]}';part={'type':'text','text':message(r,stamp),'keyboard':buttons(r)};box=db.scalar(select(Outbox).where(Outbox.report_id==key))
    if box and box.status!='pending':return {'status':'already_sent'}
    if box:box.parts=[part];box.created_at=stamp
    else:box=Outbox(report_id=key,user_id=r.user_id,parts=[part],created_at=stamp);db.add(box)
    db.flush();return {'delivery_pending':True,'outbox_id':box.id}


# ---------- for the website ----------

def view(db,user_id,stamp):
    rows=list(db.scalars(select(Reminder).where(Reminder.user_id==user_id,Reminder.status!='draft').order_by(Reminder.due_on,Reminder.created_at)));names=dict(db.execute(select(LedgerAccount.id,LedgerAccount.name).where(LedgerAccount.space_id==user_id)).all());last={}
    for e in db.scalars(select(ReminderEvent).where(ReminderEvent.reminder_id.in_([r.id for r in rows]),ReminderEvent.step=='over').order_by(ReminderEvent.due_on)):last[e.reminder_id]=e
    return [one(r,stamp,names,last.get(r.id)) for r in rows]


def one(r,stamp,names,last=None):
    left=(r.due_on-today(stamp)).days
    return {'id':r.id,'name':r.name,'kind':r.kind,'account_id':r.account_id,'account_name':names.get(r.account_id),'amount':None if r.amount is None else float(r.amount),'currency':r.currency,'due_on':r.due_on.isoformat(),'anchor_day':r.anchor_day,'repeat':r.repeat,'rhythm':rhythm(r),
        'remind_at':r.remind_at,'days_before':r.days_before,'status':r.status,'source':r.source,'follows_card':r.follows_card,'days_left':left,'state':r.status if r.status!='active' else 'overdue' if left<0 else 'soon' if left<=SOON else 'later','is_payment':is_payment(r),
        'reminders':[t.isoformat() for t in to_come(r,stamp)],'minimum':r.detail.get('minimum'),
        'last':{'due_on':last.due_on.isoformat(),'result':last.result,'at':last.at.isoformat(),'amount':None if last.amount is None else float(last.amount),'recorded':bool(last.transaction_id or last.detail.get('transactions'))} if last else None}
