"""Background jobs and periodic maintenance for the ledger / wealth / RAG modules."""
from datetime import date
from zoneinfo import ZoneInfo
from sqlalchemy import select
from ..core import catchup,rls
from ..db import now
from ..models import AppSetting,Outbox
from ..workflows import enqueue

TZ=ZoneInfo('Asia/Taipei')
PAST_DAY='已經跨日，不能用今天的數字代替'
KINDS={'ledger_classify','ledger_embed_memory','rag_index','rag_ask','wealth_ask','net_worth_snapshot','budget_alert','fx_sync','database_backup','reminder_send','reminder_read','ledger_receipt_read','ledger_receipt_edit','ledger_statement_read','signup_notice'}


def handle(db,job):
    """Return a result dict, or None when the kind belongs to another module."""
    if job.kind not in KINDS:return None
    p=job.payload
    if job.kind=='ledger_classify':
        from .ledger.classify import classify_transaction
        from .ledger.models import LedgerTransaction
        with rls.everything(db):tx=db.get(LedgerTransaction,p['transaction_id'])
        with rls.only(db,tx.space_id if tx else None):return classify_transaction(db,p['transaction_id'],force=p.get('force',False))
    if job.kind=='ledger_embed_memory':
        from .ledger.classify import embed_missing_memories
        from .market.rag import embed_missing
        with rls.everything(db):memory=embed_missing_memories(db,limit=500 if p.get('all') else 64)
        return {'memory':memory,'chunks':embed_missing(db,limit=500) if p.get('all') else {'skipped':True}}
    if job.kind=='rag_index':
        from .market.rag import index_events,embed_missing
        return {'index':index_events(db,limit=p.get('limit',200)),'embed':embed_missing(db,limit=p.get('embed_limit',96))}
    if job.kind=='rag_ask':
        from .market.rag import answer
        from .ledger import settings as ledger_settings
        route=ledger_settings.route_dict(ledger_settings.load(db).advisor_route)
        return answer(db,p['question'],p.get('instrument_id'),route)
    if job.kind=='wealth_ask':
        from .wealth.advisor import ask
        from .wealth.models import AdvisorQuestion
        from .ledger import settings as ledger_settings
        rls.allow(db,p.get('user_id'));row=db.get(AdvisorQuestion,p['question_id'])
        if not row:raise ValueError('問題不存在')
        try:
            from ..core import spaces
            from ..core.auth import principal_for
            from ..core.models import User
            from .ledger import access
            space=spaces.resolve(db,principal_for(db.get(User,row.user_id),'job'),row.space_id)   # still a member when it runs?
            if not space:raise ValueError('你已經不是這本帳的成員')
            with rls.only(db,space.space_id):result=ask(db,row.question,ledger_settings.route_dict(ledger_settings.load(db).advisor_route),view=access.view(db,space),user_id=row.user_id)
            row.plan=result['plan'];row.results=result['results'];row.answer=result['answer'];row.status='answered'
            return {'question_id':row.id,'status':'answered'}
        except ValueError as exc:
            row.status='failed';row.error=str(exc)[:500]
            return {'question_id':row.id,'status':'failed','error':row.error}
    if job.kind=='fx_sync':
        from .wealth.fx import sync
        with rls.everything(db):return sync(db)
    if job.kind=='net_worth_snapshot':return snapshot_all(db,p.get('day'))
    if job.kind=='database_backup':
        from ..core.backup import make
        return make(db,manual=p.get('manual',False))
    if job.kind=='budget_alert':return budget_alert(db,p.get('user_id'))
    if job.kind=='signup_notice':
        from ..core.signup import notice
        return notice(db,p['event_id'])
    if job.kind=='reminder_send':
        from .reminders.service import prepare
        return prepare(db,p,now())
    if job.kind=='ledger_receipt_read':
        from .scan.bot import read
        return read(db,p)
    if job.kind=='ledger_receipt_edit':
        from .scan.bot import edit_job
        return edit_job(db,p)
    if job.kind=='ledger_statement_read':
        from .statements.bot import read
        return read(db,p)
    if job.kind=='reminder_read':
        from .reminders.reader import read
        return read(db,p)


def snapshot_all(db,day=None):
    """Daily net-worth snapshot of every active person's own space and every household. For another `day` than
    today it stays empty: balances and prices of now must not be filed under a day that is over."""
    stamp=now()
    if day and day!=stamp.astimezone(TZ).date().isoformat():
        catchup.note(db,'淨值快照',[catchup.at(date.fromisoformat(day),'23:50')],'skipped',PAST_DAY,stamp)
        return {'status':'skipped','message':day+' 的淨值快照留空：'+PAST_DAY}
    from .ledger.access import whole
    from .wealth.queries import save_snapshot
    from ..core.models import Space,User
    done=0
    for sid in [*db.scalars(select(User.id).where(User.active.is_(True))),*db.scalars(select(Space.id).where(Space.kind=='household',Space.archived_at.is_(None)))]:
        with rls.only(db,sid):save_snapshot(db,space_id=sid,view=whole(db,sid));done+=1
    return {'snapshots':done}  # a count only: job results are visible to administrators


def budget_alert(db,user_id):
    """Telegram alert when a category crosses a configured share of its monthly budget.

    One job per person: their own budgets, sent by their own bot. Everyone can turn it off for
    themselves; administrators set the levels and can turn it off for the whole site."""
    from .ledger import settings as ledger_settings
    from .wealth.queries import budget_status
    from ..telegram import configuration,ready
    config=ledger_settings.load(db)
    if not config.budget_alerts:return {'status':'disabled'}
    if not user_id:return {'status':'no_user'}
    month=now().astimezone(TZ).strftime('%Y-%m')
    state_key='budget_alerts_sent:'+user_id
    state=db.get(AppSetting,state_key)
    sent=set((state.value if state else {}).get(month,[]))
    from ..core import spaces
    from ..core.auth import principal_for
    from ..core.models import User
    from .ledger import access
    person=principal_for(db.get(User,user_id),'job');lines=[];keys=[]
    # Their own budgets, then those of each household they are in, as far as they may see them.
    ledgers=[('',spaces.personal(user_id))]+[(f'{s.name}・',spaces.SpaceContext(s.id,user_id,m.role,s.name)) for s,m in spaces.households(db,person) if not s.archived_at]
    found=[]
    for home,space in ledgers:
        with rls.only(db,space.space_id):found+=[(home,row) for row in budget_status(db,month,**access.view(db,space).rows)]
    for home,row in found:
        if row['ratio'] is None:continue
        level=max((x for x in config.budget_alert_levels if row['ratio']>=x),default=None)
        if level is None:continue
        key=f'{row["category_id"]}:{level:g}'
        if key in sent:continue
        keys.append(key)
        lines.append(f'▸ {home}{row["category"]}｜已用 {row["spent"]:,.0f} / {row["budget"]:,.0f} 元（{row["ratio"]:.0%}）'+('，已超支' if row['ratio']>=1 else ''))
    if not lines:return {'status':'no_alert'}
    if not ready(configuration(db,user_id),'budget_alerts'):return {'status':'telegram_disabled','alerts':lines}
    # Remember each category/level per month so the same threshold never alerts twice.
    value={month:sorted(sent|set(keys))}
    if state:state.value=value
    else:db.add(AppSetting(key=state_key,value=value))
    box=Outbox(report_id=f'budget:{month}:{now().strftime("%d%H%M%S")}:{user_id}',user_id=user_id,parts=[f'【預算提醒】{month}\n'+'\n'.join(lines)]);db.add(box);db.flush()
    return {'delivery_pending':True,'outbox_id':box.id,'alerts':lines}


def maintenance(db,stamp):
    """Called from the scheduler loop every 15 s; every enqueue is de-duplicated per slot. What happens once a
    day is made up for when the computer was off at that time (core/catchup.py)."""
    from ..core import backup
    tw=stamp.astimezone(TZ);slot=tw.strftime('%Y%m%d%H')+f'{tw.minute//10}'
    if tw.minute%10==0:
        enqueue(db,'rag_index',{},queue='ledger',dedup_key='maintenance:rag_index:'+slot,priority=70)
        enqueue(db,'ledger_embed_memory',{},queue='ledger',dedup_key='maintenance:embed_memory:'+slot,priority=60)
        from .reminders.service import tidy
        tidy(db,stamp)
    # Bank rates for foreign-currency accounts: after the bank closes, and every half hour while a
    # transaction is still waiting for its first rate (e.g. an overseas Apple Pay purchase).
    from .wealth import fx
    def anywhere(question):
        with rls.everything(db):return question(db)
    from ..telegram import recipients
    people=[uid for uid,_ in recipients(db,'budget_alerts')];rule=backup.policy(db);backup.begin(db,stamp)
    with catchup.Clock(db,stamp,'upkeep') as clock:
        def due(name,clock_time,title,**kw):return clock.due(name,clock_time,catchup.daily(clock_time),title,**kw)
        rates=anywhere(fx.needed) and due('fx','17:30','匯率更新');budgets=people and due('budget_alert','21:00','預算提醒')
        worth=due('net_worth','23:50','淨值快照',too_late=PAST_DAY)
        copy=rule['often']!='off' and clock.due('database_backup',backup.rhythm(rule),backup.planned(rule),'資料庫備份',limit=None)   # however long the computer was off, one is worth making
    day=lambda x:x.planned.astimezone(TZ).date().isoformat()
    if copy:enqueue(db,'database_backup',{},queue='backup',dedup_key=f"maintenance:database_backup:{day(copy)}:{rule['time']}",priority=10)
    if rates:enqueue(db,'fx_sync',{},queue='ledger',dedup_key='maintenance:fx:'+day(rates),priority=40)
    elif tw.minute in (0,30) and anywhere(fx.pending):enqueue(db,'fx_sync',{},queue='ledger',dedup_key='maintenance:fx:'+slot,priority=40)
    if worth:enqueue(db,'net_worth_snapshot',{'day':day(worth)},queue='ledger',dedup_key='maintenance:net_worth:'+day(worth),priority=50)
    if budgets:
        for uid in people:enqueue(db,'budget_alert',{'user_id':uid},queue='ledger',dedup_key=f'maintenance:budget_alert:{day(budgets)}:{uid}',priority=50)
