"""Bookkeeping and look-ups in a person's own Telegram bot (docs/telegram.md).

Only the person who connected the bot is answered, only in their private chat, and only within the
rights of their role. No model is asked here. What cannot be read in one way is asked back.

Nothing is recorded twice: a transaction is identified by the message it came from, so a repeated
update, a double tap or a restart finds the first one again. Reminders are in modules/reminders/bot.py.
"""
import base64
import logging
import uuid
from datetime import datetime,time,timedelta
from zoneinfo import ZoneInfo
from sqlalchemy import select
from .core import rls,spaces
from .core.auth import principal_for
from .core.models import Space,User
from .db import now,transaction
from .models import AppSetting,Instrument,Report,WatchItem
from .modules.ledger import access,quick_entry,split
from .modules.ledger.models import Category,LedgerAccount,LedgerTransaction,MerchantMemory,TransactionLink
from .modules.ledger.normalize import normalize_merchant
from .modules.ledger.service import category_map,delete_transaction,embed_soon,ingest
from .modules.wealth import fx,queries
from .telegram import TelegramError,call,configuration,split_text

log=logging.getLogger(__name__)
TZ=ZoneInfo('Asia/Taipei')
NO_ITEM='未填品項'
MAX_LINES=20
ASK_HOURS=48
COMMANDS=[('today','今天花了多少'),('month','本月支出與分類'),('budget','預算還剩多少'),('recent','最近幾筆'),('stock','查收盤價，例如 /stock 2330'),('report','最新的研究報告'),('assets','總資產（要先在網站開啟）'),('reminders','繳款與其他提醒，可以修改'),('remind','設定提醒，例如 /remind 1/5 繳卡費 12846'),('owe','共用帳本：誰該還誰多少'),('help','怎麼使用')]
WORDS={'今天':'today','今日':'today','今日支出':'today','今天花多少':'today','今天花了多少':'today','本月':'month','這個月':'month','本月支出':'month','這個月花多少':'month','預算':'budget','最近':'recent','報告':'report','總資產':'assets','資產':'assets','餘額':'assets','分帳':'owe','欠款':'owe','誰欠誰':'owe','說明':'help','幫助':'help','?':'help','？':'help'}
HELP='''直接傳一行就能記帳：
午餐 120
昨天 計程車 250 現金
+50000 薪水
拉麵 1200日圓

一次傳多行，會記成多筆。最後面可以加上帳戶或卡片名稱。

也可以傳發票或收據的照片，說明寫「記帳」。
確認收據時有錯可以直接打字更正（例如：最後一項是雞胸肉、第 3 項 89 元、刪掉第 2 項、還有 雞蛋 65），或按「改品項」用按鈕修改；記帳後回覆那則訊息或按「改品項」也能再修正品項。
信用卡帳單直接傳 PDF，或傳明細的照片，說明寫「匯入帳單」。

設定提醒：
提醒我 1/5 繳國泰卡費 12846
每個月 5 號提醒我繳房租 15000
下週五早上九點提醒我繳電話費
或傳帳單的照片，說明寫「帳單提醒」
/reminders 提醒清單，可以修改或刪除

查詢：
/today 今天花了多少
/month 本月支出
/budget 預算還剩多少
/recent 最近幾筆
/stock 2330 查收盤價
/report 最新報告

共用帳本：
/owe 誰該還誰多少
/month 我們家　後面加上帳本名稱，就能查那本帳'''
SOURCES={'applepay':'Apple Pay','import':'帳單'}


# ---------- ids that fit in a button (64 bytes) ----------

def short(value):return base64.urlsafe_b64encode(uuid.UUID(value).bytes).decode().rstrip('=')
def full(value):return str(uuid.UUID(bytes=base64.urlsafe_b64decode(value+'==')))
def button(text,data):return {'text':text,'callback_data':data}
def rows(buttons,width):return [buttons[i:i+width] for i in range(0,len(buttons),width)]


def amount_text(value,currency='TWD'):
    number=f'{value:,.2f}'.removesuffix('.00');return number+' 元' if currency==fx.BASE else f'{currency} {number}'


class Refused(ValueError):"""The text is an answer for the person."""


class Chat:
    """One incoming message or button press of one person."""
    def __init__(self,user_id,token,update):
        self.user_id=user_id;self.token=token;self.update=update;self.query=update.get('callback_query')
        self.message=(self.query or update).get('message') or {};self.chat_id=str(self.message['chat']['id'])

    # ---------- talking ----------
    def say(self,text,keyboard=None):
        """A new message; the number of it."""
        extra={'reply_markup':{'inline_keyboard':keyboard}} if keyboard else {}
        return call(self.token,'sendMessage',{'chat_id':self.chat_id,'text':text,'link_preview_options':{'is_disabled':True},**extra})['message_id']

    def show(self,text,keyboard=None):
        """Replace the message whose button was pressed."""
        edit(self.token,self.chat_id,self.message['message_id'],text,keyboard);return self.message['message_id']

    def person(self,db,*scopes):
        """Rights are read from the account every time: a changed role counts at once."""
        user=db.get(User,self.user_id)
        if not user or not user.active:raise Refused('這個帳號已停用。')
        self.who=principal_for(user,'telegram')
        if not self.who.has(*scopes):raise Refused('你的帳號沒有這項權限。')
        rls.allow(db,user.id,*[s.id for s,_ in spaces.households(db,self.who) if not s.archived_at])   # a button only names a transaction, not its ledger
        return user

    def home(self,db):
        """Where new entries go: the ledger chosen on the website, or their own when that one is closed to them."""
        wanted=configuration(db,self.user_id)['ledger'];space=spaces.resolve(db,self.who,wanted) if wanted else None
        return space if space and space.can('add') else spaces.personal(self.user_id)

    def named(self,db,name):
        """A ledger by the beginning of its name."""
        mine=[(spaces.PERSONAL_NAME,None)]+[(s.name,s.id) for s,_ in spaces.households(db,self.who) if not s.archived_at]
        found=next((i for n,i in mine if n==name),False)
        if found is False:found=next((i for n,i in mine if n.startswith(name)),False)
        if found is False:raise Refused('找不到這本帳。可以用：'+'、'.join(n for n,_ in mine))
        return spaces.resolve(db,self.who,found)

    # ---------- incoming ----------
    def sent(self):return datetime.fromtimestamp(self.message['date'],TZ) if self.message.get('date') else now().astimezone(TZ)
    def client_id(self,ref):return f'tg:{self.token.split(":")[0]}:{self.chat_id}:{ref}'

    def handle(self):
        try:
            if self.query:
                try:self.press(self.query.get('data') or '')
                finally:self.answered()
            elif self.message.get('text'):self.read(self.message['text'])
            elif self.message.get('photo') or self.message.get('document'):
                from .modules.reminders.bot import Flow
                Flow(self).photo(self.message)
            elif any(k in self.message for k in ('voice','audio','video','sticker','location','contact')):self.say('目前只看得懂文字、照片和 PDF 帳單，例如：午餐 120')
        except TelegramError:raise
        except ValueError as exc:self.say(str(exc)[:500])

    def answered(self):
        """Stops the waiting sign on the button; not important enough to repeat."""
        try:call(self.token,'answerCallbackQuery',{'callback_query_id':self.query['id']})
        except TelegramError:pass

    def read(self,text):
        from .modules.reminders import words
        from .modules.reminders.bot import Flow
        text=text.strip();first,_,rest=text.partition(' ')
        if text.startswith('/'):return self.command(first[1:].split('@')[0].lower(),rest.strip())
        if text in WORDS:return self.command(WORDS[text],'')
        if words.is_list(text):return Flow(self).list()
        if words.is_statement_photo(text):
            from .modules.statements.bot import Statements
            return Statements(self).pointed()
        if words.is_bill_photo(text) and Flow(self).pointed(text):return
        if words.is_receipt_photo(text):
            from .modules.scan.bot import Receipts
            if Receipts(self).pointed():return
        if Flow(self).answered(text):return
        from .modules.scan.bot import Receipts
        if Receipts(self).typed(text):return
        if Flow(self).typed(text):return
        lines=[x.strip() for x in text.splitlines() if x.strip()]
        if len(lines)>MAX_LINES:raise Refused(f'一次最多 {MAX_LINES} 筆，請分開傳。')
        sent=self.sent()
        for n,line in enumerate(lines):
            ref=f'{self.message["message_id"]}.{n}'
            if words.is_reminder(line):   # before anything looks for an amount: 提醒我 1/5 繳卡費 12846 is no expense
                try:Flow(self).text(line,ref)
                except Refused as exc:self.say(str(exc))   # the other lines still count
            else:self.line(line,ref,sent,alone=len(lines)==1)

    # ---------- bookkeeping ----------
    def line(self,line,ref,sent,alone=True):
        self.text=line
        with transaction() as db:
            self.person(db,'ledger:write');home=self.home(db);entries=self.entries(db,line,sent,home);question=None
            if not entries:
                stock=exact_instrument(db,line) if alone else None
                if not stock:question=(f'看不懂「{line[:60]}」。\n\n記帳請加上金額，例如：午餐 120\n查股票請傳：/stock 2330\n更多用法：/help',None)
            else:
                stocks=[s for s in (exact_instrument(db,e.item or e.amount.removesuffix('.00')) for e in entries) if s and (len(entries)>1 or not entries[0].item or self.follows(db,entries[0],s,home))]
                if len(entries)>1 or stocks or not entries[0].item or entries[0].maybe_transfer:
                    question=self.question(entries,stocks,ref);keep(db,self.user_id,ref,line,sent)
        if question:self.say(*question)
        elif not entries:self.quote(line,hint=True)
        else:self.book(entries[0],ref,sent)

    def entries(self,db,line,sent,home):
        names=[n for a in db.scalars(select(LedgerAccount).where(LedgerAccount.space_id==home.space_id,LedgerAccount.archived.is_(False),LedgerAccount.id.not_in(access.view(db,home).limited))) for n in (a.name,*(a.card_aliases or []))]
        return quick_entry.parse(line,sent.date(),names)

    def follows(self,db,entry,instrument,home):
        """`台積電 1000` may be meant as a share when they follow it and never bought anything there."""
        if entry.item.upper()==instrument.code:return True
        known=db.scalar(select(MerchantMemory.id).where(MerchantMemory.space_id==home.space_id,MerchantMemory.merchant_norm==normalize_merchant(entry.item)))
        return not known and bool(db.scalar(select(WatchItem.instrument_id).where(WatchItem.user_id==self.user_id,WatchItem.instrument_id==instrument.id)))

    def question(self,entries,stocks,ref):
        one=entries[0] if len(entries)==1 else None
        if not one:text='哪一個是金額？'
        elif stocks:text='要記帳，還是查股票？'
        elif one.maybe_transfer:text='這看起來是自己帳戶之間的移動，不是花費。\n\n帳戶互轉請到網站的「記帳總覽」新增。如果真的是花費，請按下面。'
        else:text=f'{amount_text(float(one.amount),one.currency or fx.BASE)}是什麼？\n\n可以重新傳一次並加上品項，例如：午餐 {one.amount.removesuffix(".00")}'
        choices=[[button(('記一筆 ' if one else '')+amount_text(float(e.amount),e.currency or fx.BASE)+('：'+e.item[:20] if e.item else ''),f'b:{ref}:{i}')] for i,e in enumerate(entries)]
        seen={s.id:s for s in stocks}.values()
        return text,choices+[[button(f'查 {s.code} {s.name}',f'q:{s.code}')] for s in seen]

    def book(self,entry,ref,sent,again=False,tell=None):
        """Record, tell, then let the background worker find the category."""
        tell=tell or self.say;today=now().astimezone(TZ).date();day=entry.day
        occurred=datetime.combine(day,time(12),TZ) if day and day!=sent.date() else sent
        payload={'amount':entry.amount,'currency':entry.currency,'merchant':entry.item or NO_ITEM,'direction':entry.direction,'card':entry.card,'occurred_at':min(occurred,now().astimezone(TZ)),'client_id':self.client_id(ref)+(':2' if again else '')}
        def same(db,tx):
            keep(db,self.user_id,ref,self.text,sent)
            return f'剛剛已經記過「{tx.merchant_raw}」{amount_text(tx.amount,tx.currency)}，這次沒有再記。',[[button('是另一筆，再記一次',f'a:{ref}:{self.choice}')]]
        self.record(payload,tell,repeat=again,named=bool(entry.item),same=same)

    def record(self,payload,tell,repeat=False,named=True,same=None,after=None):
        """One transaction into the ledger entries go to. `same(db,tx)` is the answer when it is there already, `after(db,tx)`
        belongs to the same work."""
        with transaction() as db:
            user=self.person(db,'ledger:write');home=self.home(db)
            tx,duplicate=ingest(db,payload,source='telegram',space_id=home.space_id,user_id=user.id,enqueue_job=False,repeat=repeat)
            if duplicate and tx.client_ref!=payload['client_id']:answer=same(db,tx);tx_id=None
            elif (tx.raw_payload or {}).get('telegram_message'):return   # a repeated update; already answered
            else:
                from .modules.ledger.classify import classify_known
                if not named:tx.merchant_norm='';tx.status='needs_review';tx.classify_source='review'   # nothing to learn from or to guess with
                elif tx.status=='pending':classify_known(db,tx)
                if tx.currency!=fx.BASE and tx.amount_twd is None:fx.sync_soon(db,user.id)
                if after:after(db,tx)
                db.flush();answer=confirmation(db,tx,self.who) if named else picker(db,tx);tx_id=tx.id
        number=tell(*answer)
        if not tx_id:return
        with transaction() as db:
            rls.allow(db,home.space_id);tx=db.get(LedgerTransaction,tx_id,with_for_update=True)
            if not tx:return
            raw=dict(tx.raw_payload or {})
            mids=list(raw.get('telegram_messages') or [])
            if number not in mids:mids.append(number)
            tx.raw_payload={**raw,'telegram_message':number,'telegram_messages':mids[-10:]}
            if tx.status=='pending':
                from .workflows import enqueue
                enqueue(db,'ledger_classify',{'transaction_id':tx.id,'user_id':self.user_id},queue='ledger',priority=10)

    choice,text=0,''

    # ---------- buttons ----------
    def press(self,data):
        kind,_,rest=data.partition(':')
        if kind[:1]=='r':
            from .modules.reminders.bot import Flow
            return Flow(self).press(kind,rest)
        if kind[:1]=='i':
            from .modules.statements.bot import Statements
            return Statements(self).press(kind,rest)
        if kind[:1]=='e':
            from .modules.scan.bot import Receipts
            return Receipts(self).press(kind,rest)
        if kind in ('b','a'):
            ref,_,number=rest.rpartition(':')
            with transaction() as db:
                self.person(db,'ledger:write');line,sent=kept(db,self.user_id,ref);self.text=line;found=self.entries(db,line,sent,self.home(db)) if line else []
            if not number.isdigit() or int(number)>=len(found):return self.show('這個問題已經過期，請重新傳一次。')
            self.choice=int(number);return self.book(found[self.choice],ref,sent,again=kind=='a',tell=self.show)
        if kind=='q':return self.quote(rest)
        if kind not in ('c','s','u','v','d','p','n','h'):return
        with transaction() as db:
            self.person(db,'ledger:write');parts=rest.split(':')
            try:ids=[full(x) for x in parts]
            except ValueError:return
            tx=db.get(LedgerTransaction,ids[0],with_for_update=True);space=spaces.resolve(db,self.who,tx.space_id) if tx else None;view=access.view(db,space) if space else None
            if not space or not access.visible_tx(view,tx):answer=('這筆已經不在帳上了。',None)
            elif kind!='v' and not access.editable(space,view,tx):raise Refused('這筆不能由你修改。')
            elif kind=='u':answer=self.undo(db,tx,space)
            elif kind=='c':answer=picker(db,tx)
            elif kind=='d':
                if db.get(TransactionLink,tx.id) or tx.paid_by:raise Refused('這筆已經分帳或分享，請先取消。')
                self.changed(db,space,tx,'改類型');tx.direction='expense' if tx.direction=='income' else 'income';tx.category_id=None;tx.classify_source='review';tx.classify_detail={};tx.status='needs_review';tx.updated_at=now();db.flush();answer=picker(db,tx)
            else:
                if kind=='s':
                    from .modules.ledger.classify import correct
                    category=db.get(Category,ids[1]) if len(ids)>1 else None
                    if not category or category.space_id!=tx.space_id:raise Refused('找不到這個分類。')
                    self.changed(db,space,tx,f'分類 → {category.name}')
                    if correct(db,tx,category.id,True,lambda x:access.editable(space,view,x)).get('embedding_pending'):embed_soon(db)
                elif kind=='p':tx.version+=1;split.assign(db,space,tx,self.user_id,'equal',self.everyone(db,space))
                elif kind=='n':
                    if space.personal:split.unshare(db,self.who,tx);tx=db.get(LedgerTransaction,ids[0])
                    else:tx.version+=1;split.assign(db,space,tx,None,'equal',[])
                elif kind=='h':
                    target=spaces.resolve(db,self.who,ids[1]) if len(ids)>1 else None
                    if not space.personal or not target or target.personal or not target.can('add'):raise Refused('不能記到這本帳。')
                    split.share(db,target,tx,parts=self.everyone(db,target))
                db.flush();answer=confirmation(db,tx,self.who)
        self.show(*answer)

    @staticmethod
    def everyone(db,space):return [(m.user_id,None) for m in spaces.active_members(db,space.space_id)]

    @staticmethod
    def changed(db,space,tx,what):tx.version+=1;spaces.log(db,space.space_id,space.user_id,'tx_changed',f'{access.described(tx)}：{what}',tx.id,(tx.account_id,tx.counter_account_id))

    def undo(self,db,tx,space):
        if tx.source!='telegram' or tx.is_reconciled:return '這筆已經和帳單對過帳，請到網站處理。',None
        if db.get(TransactionLink,tx.id):split.unshare(db,self.who,tx);tx=db.get(LedgerTransaction,tx.id)
        spaces.log(db,space.space_id,space.user_id,'tx_deleted',f'刪除 {access.described(tx)}',tx.id,(tx.account_id,tx.counter_account_id))
        text=f'已復原，這筆沒有記帳：\n{tx.merchant_raw} {amount_text(tx.amount,tx.currency)}';delete_transaction(db,tx);return text,None

    # ---------- look-ups ----------
    def command(self,name,argument):
        if name in ('start','help'):return self.say(HELP)
        if name in ('stock','s','q'):
            if not argument:raise Refused('請加上股票代號或名稱，例如：/stock 2330')
            return self.quote(argument)
        if name=='report':return self.report()
        if name in ('reminders','remind'):
            from .modules.reminders.bot import EXAMPLE,Flow
            if name=='reminders' or not argument:return Flow(self).list() if name=='reminders' else self.say('要提醒你什麼？'+EXAMPLE)
            return Flow(self).text(argument.splitlines()[0],f'{self.message["message_id"]}.0')
        view={'today':today_view,'month':month_view,'budget':budget_view,'recent':recent_view,'assets':assets_view,'owe':owe_view}.get(name)
        if not view:raise Refused('沒有這個指令。傳 /help 看用法。')
        with transaction() as db:
            self.person(db,'wealth:read' if name in ('budget','assets') else 'ledger:read')
            if name=='assets' and not configuration(db,self.user_id)['show_balances']:raise Refused('為了隱私，總資產和帳戶餘額預設不在 Telegram 顯示。\n\n可以到網站的「我的 Telegram」開啟。')
            space=self.named(db,argument) if argument else self.shared(db) if name=='owe' else self.home(db)
            if name=='owe' and space.personal:raise Refused('個人帳本沒有分帳。')
            with rls.only(db,space.space_id):text=('' if space.personal else f'【{space.name}】\n')+view(db,access.view(db,space))
        self.say(text)

    def shared(self,db):
        """The household a question about splitting means."""
        home=self.home(db);mine=[s for s,_ in spaces.households(db,self.who) if not s.archived_at]
        if not home.personal:return home
        if not mine:raise Refused('還沒有共用帳本。可以到網站的「家庭共享」建立。')
        if len(mine)>1:raise Refused('是哪一本帳？例如：/owe '+mine[0].name)
        return spaces.resolve(db,self.who,mine[0].id)

    def quote(self,symbol,hint=False):
        with transaction() as db:
            self.person(db,'research:read')
            try:q=queries.quote(db,symbol)
            except ValueError as exc:raise Refused(str(exc)) from None
            market={'TWSE':'上市','TPEX':'上櫃'}.get(q['market'],q['market']);change=f'（{q["change"]:+.2%}）' if q['change'] is not None else ''
        self.say(f'{q["code"]} {q["name"]}（{market}）\n收盤價 {q["close"]:,.2f} 元{change}\n{q["date"]} 收盤，不是即時報價。'+(f'\n\n要記帳請加上金額，例如：{symbol} 120' if hint else ''))

    def report(self):
        from .workflows import owned_by
        with transaction() as db:
            self.person(db,'research:read');row=db.scalar(select(Report).where(owned_by(db,Report,self.user_id)).order_by(Report.created_at.desc()).limit(1))
            parts=split_text(row.content) if row else []
        if not parts:raise Refused('還沒有報告。')
        for part in parts:self.say(part)


# ---------- texts ----------

def confirmation(db,tx,who):
    """(text, buttons) for a recorded transaction, as it is now, for the person who recorded it."""
    space=spaces.resolve(db,who,tx.space_id)
    names=category_map(db,tx.space_id);local=tx.occurred_at.astimezone(TZ);account=db.get(LedgerAccount,tx.account_id) if tx.account_id else None
    suggested=(tx.classify_detail or {}).get('suggested_category_id') if tx.status=='needs_review' else None
    category=names[tx.category_id]['name'] if tx.category_id in names else '分類中…' if tx.status=='pending' else '還沒有分類'
    lines=[f'已記{"收入" if tx.direction=="income" else "支出"} {amount_text(tx.amount,tx.currency)}',f'{tx.merchant_raw}｜{category}',local.strftime('%m/%d %H:%M')+(f'｜{account.name}' if account else '')]
    if tx.currency!=fx.BASE and tx.amount_twd is not None:lines[0]+=f'（約 {amount_text(tx.amount_twd)}）'
    if not space.personal:lines[0]+=f' → {space.name}'
    has_receipt=isinstance((tx.raw_payload or {}).get('receipt'),dict)
    if has_receipt and tx.note:lines.append(tx.note)
    view=access.view(db,space);together,sharing=togetherness(db,tx,space,who);lines+=together+budget_line(db,tx,view)
    same=recorded_elsewhere(db,tx,view)
    if same:lines+=['',f'可能重複：{same.occurred_at.astimezone(TZ):%m/%d %H:%M} 的{SOURCES[same.source]}「{same.merchant_raw[:40]}」也是 {amount_text(same.amount,same.currency)}。如果是同一筆，請按「復原」。']
    key=short(tx.id);keyboard=[]
    if suggested in names:keyboard.append([button('是「'+names[suggested]['name']+'」',f's:{key}:{short(suggested)}')])
    main=[button('選分類' if not tx.category_id else '改分類','c:'+key)]
    if has_receipt:main.append(button('改品項',f'etp:{key}:0'))
    main.append(button('復原','u:'+key))
    undo_row=[[button('復原上一步','etu:'+key)]] if has_receipt and (tx.raw_payload or {}).get('receipt_undo') else []
    return '\n'.join(lines),keyboard+[main]+undo_row+sharing


def togetherness(db,tx,space,who):
    """What a transaction has to do with others: lines about it, and what can be done."""
    key=short(tx.id)
    if tx.direction=='transfer':return [],[]
    if space.personal:
        link=db.get(TransactionLink,tx.id)
        if link:return [f'已分享到「{db.get(Space,link.space_id).name}」，自己分攤 {amount_text(link.own_amount,tx.currency)}'],[[button('取消分享','n:'+key)]]
        homes=[s for s,m in spaces.households(db,who) if not s.archived_at and spaces.resolve(db,who,s.id).can('add')][:3]
        return [],[[button(f'分享到「{s.name[:12]}」，平分',f'h:{key}:{short(s.id)}')] for s in homes]
    shares={x['user_id']:x['amount'] for x in split.details(db,[tx.id])[0].get(tx.id,[])};text=split.describe(spaces.names(db,tx.space_id),tx.paid_by,shares)
    if text:return [text],[[button('取消分帳','n:'+key)]]
    return [],[[button('我先付，大家平分','p:'+key)]] if len(spaces.active_members(db,tx.space_id))>1 else []


def picker(db,tx):
    from .modules.ledger.classify import category_paths
    key=short(tx.id);choices=[c for c in category_paths(db,tx.space_id) if c['kind']==tx.direction][:90];leaf=[c['name'].split('／')[-1] for c in choices]
    buttons=[button(leaf[i] if leaf.count(leaf[i])==1 else c['name'],f's:{key}:{short(c["id"])}') for i,c in enumerate(choices)]
    return f'「{tx.merchant_raw}」{amount_text(tx.amount,tx.currency)} 是哪一類？'+('\n之後同樣的品項會自動用這個分類。' if tx.merchant_norm else ''),rows(buttons,3)+[[button('改成支出' if tx.direction=='income' else '改成收入','d:'+key),button('返回','v:'+key)]]


def budget_line(db,tx,view):
    category=db.get(Category,tx.category_id) if tx.category_id and tx.direction=='expense' else None
    if not category:return []
    status={b['category_id']:b for b in queries.budget_status(db,tx.occurred_at.astimezone(TZ).strftime('%Y-%m'),**view.rows)}
    b=status.get(category.id) or status.get(category.parent_id)
    return [f'{b["category"]}本月 {b["spent"]:,.0f}／{b["budget"]:,.0f} 元'+('，已超支' if b['remaining']<0 else '')] if b and b['budget'] else []


def recorded_elsewhere(db,tx,view):
    """The same amount on the same day, already recorded by Apple Pay or a statement."""
    T=LedgerTransaction;lo,hi=queries.bounds(*[tx.occurred_at.astimezone(TZ).date()]*2)
    return db.scalar(select(T).where(queries.visible(**view.rows),T.id!=tx.id,T.source.in_(list(SOURCES)),T.amount==tx.amount,T.currency==tx.currency,T.direction==tx.direction,T.occurred_at>=lo,T.occurred_at<=hi).order_by(T.occurred_at.desc()).limit(1))


def left_out(db,start,end,v):
    n=queries.unconverted_count(db,start,end,**v.rows);return [f'另有 {n} 筆外幣還沒有匯率，未計入。'] if n else []


def today_view(db,v):
    day=queries.today();total=queries.spending_total(db,day,day,**v.rows)
    if not total['count']:return '今天還沒有支出。'
    return '\n'.join([f'今天支出 {amount_text(total["amount"])}，共 {total["count"]} 筆']+[f'・{c["category"]} {amount_text(c["amount"])}' for c in total['by_category'][:8]]+left_out(db,day,day,v))


def month_view(db,v):
    start,end=queries.month_range();total=queries.spending_total(db,start,end,**v.rows);income=queries.spending_summary(db,start,end,'category',direction='income',**v.rows)
    lines=[f'{start.month} 月支出 {amount_text(total["amount"])}，共 {total["count"]} 筆']+[f'・{c["category"]} {amount_text(c["amount"])}' for c in queries.spending_summary(db,start,end,'parent',**v.rows)[:8]]
    if income:lines.append(f'收入 {amount_text(sum(c["amount"] for c in income))}')
    return '\n'.join(lines+left_out(db,start,end,v))


def budget_view(db,v):
    found=[b for b in queries.budget_status(db,**v.rows) if b['budget']]
    if not found:return '還沒有設定預算。可以到網站的「記帳設定」設定每個分類的每月預算。'
    return '\n'.join(['本月預算']+[f'・{b["category"]} 還剩 {amount_text(b["remaining"])}（{b["spent"]:,.0f}／{b["budget"]:,.0f}）' if b['remaining']>=0 else f'・{b["category"]} 超支 {amount_text(-b["remaining"])}（{b["spent"]:,.0f}／{b["budget"]:,.0f}）' for b in found])


def recent_view(db,v):
    found=queries.list_transactions(db,limit=8,**v.rows)
    if not found:return '最近 30 天沒有交易。'
    return '\n'.join(['最近的交易']+[f'・{t["time"][5:].replace("-","/")} {t["merchant"][:20]} {"+" if t["direction"]=="income" else ""}{amount_text(t["amount"],t["currency"])}｜{t["category"] or "未分類"}' for t in found])


def assets_view(db,v):
    v=queries.net_worth(db,space_id=v.space_id,view=v);live=[a for a in v['accounts'] if a['balance']]
    lines=[f'淨資產 {amount_text(v["net_worth"])}',f'現金 {amount_text(v["cash"])}・股票 {amount_text(v["securities"])}・卡費 {amount_text(v["liabilities"])}']
    lines+=['']+[f'・{a["name"]} {amount_text(a["balance"],a["currency"])}'+('（待繳）' if a['kind']=='credit_card' else '') for a in live] if live else []
    if v['unpriced_holdings'] or v['unconverted_accounts']:lines.append('部分持股或外幣沒有價格，未計入。')
    return '\n'.join(lines)


def owe_view(db,v):
    b=split.balances(db,v.space_id,v.hidden);name={m['user_id']:m['name'] for m in b['members']};due=[m for m in b['members'] if abs(m['balance'])>=split.SETTLED]
    lines=[f'・{m["name"]} {"可以收回" if m["balance"]>0 else "還要付"} {amount_text(round(abs(m["balance"])))}' for m in due] or ['大家都結清了。']
    if b['suggestions']:lines+=['','建議這樣還：']+[f'{name[x["from_user"]]} → {name[x["to_user"]]} {amount_text(round(x["amount"]))}' for x in b['suggestions']]+['','還了之後，到網站的「記帳總覽 → 分帳」記一筆。']
    if b['waiting']:lines.append(f'另有 {b["waiting"]} 筆外幣還沒有匯率，未計入。')
    return '\n'.join(lines)


def exact_instrument(db,text):
    text=text.strip().upper()
    return db.scalar(select(Instrument).where((Instrument.code==text)|(Instrument.name==text),Instrument.market.in_(['TWSE','TPEX'])).limit(1)) if 0<len(text)<=30 else None


# ---------- questions waiting for an answer ----------

def _asked(space_id):return 'tg_ask:'+space_id


def keep(db,space_id,ref,line,sent,**more):
    """The text a question is about, or Telegram's number for a photo; for a short time and only the newest twenty."""
    row=db.get(AppSetting,_asked(space_id),with_for_update=True);limit=(now()-timedelta(hours=ASK_HOURS)).isoformat()
    items={k:v for k,v in (row.value if row else {}).items() if v['at']>limit}
    items[ref]={'line':line or '','sent':sent.isoformat(),'at':now().isoformat(),**{k:v for k,v in more.items() if v}};items=dict(sorted(items.items(),key=lambda x:x[1]['at'])[-MAX_LINES:])
    if row:row.value=items
    else:db.add(AppSetting(key=_asked(space_id),value=items))
    db.flush()


def kept(db,space_id,ref,part=None):
    row=db.get(AppSetting,_asked(space_id));item=(row.value if row else {}).get(ref)
    if part:return item.get(part) if item and now()-datetime.fromisoformat(item['at'])<timedelta(hours=ASK_HOURS) else None
    return (item['line'],datetime.fromisoformat(item['sent']).astimezone(TZ)) if item else ('',now().astimezone(TZ))


def waiting(db,space_id,ref,lock=True):
    """Everything kept for one question, or None when it is too old."""
    row=db.get(AppSetting,_asked(space_id),with_for_update=lock or None);item=(row.value if row else {}).get(ref)
    return item if item and now()-datetime.fromisoformat(item['at'])<timedelta(hours=ASK_HOURS) else None


def waiting_all(db,space_id,lock=False):
    """All non-expired waiting items for this user."""
    row=db.get(AppSetting,_asked(space_id),with_for_update=lock or None)
    if not row or not row.value:return {}
    limit=(now()-timedelta(hours=ASK_HOURS)).isoformat()
    return {k:v for k,v in row.value.items() if v.get('at','')>limit}


def put(db,space_id,ref,new=False,**more):
    """Change what is kept for a question; None takes something out."""
    if new:keep(db,space_id,ref,'',now())
    item=waiting(db,space_id,ref)
    if item is None:return
    row=db.get(AppSetting,_asked(space_id));row.value={**row.value,ref:{k:v for k,v in {**item,**more}.items() if v is not None}};db.flush()


def last_photo(db,space_id,since,group=None):
    """(Telegram's number, the message) of the newest photo since then, or of an album."""
    row=db.get(AppSetting,_asked(space_id));found=[(v['at'],v['photo'],ref) for ref,v in (row.value if row else {}).items() if v.get('photo') and datetime.fromisoformat(v['at'])>=since and (group is None or v.get('group')==group)]
    return max(found)[1:] if found else None


# ---------- called from outside ----------

def edit(token,chat_id,number,text,keyboard=None):
    try:call(token,'editMessageText',{'chat_id':chat_id,'message_id':number,'text':text,'link_preview_options':{'is_disabled':True},'reply_markup':{'inline_keyboard':keyboard or []}})
    except TelegramError as exc:
        if exc.code!=400:raise   # 400: nothing changed, or the message was deleted


def clear_buttons(token,chat_id,number):
    if not number:return
    try:call(token,'editMessageReplyMarkup',{'chat_id':chat_id,'message_id':number,'reply_markup':{'inline_keyboard':[]}})
    except TelegramError as exc:
        if exc.code!=400:raise


def classified(tx_id):
    """After the background classification: complete the message that announced the entry."""
    with transaction() as db:
        with rls.everything(db):tx=db.get(LedgerTransaction,tx_id)
        number=(tx.raw_payload or {}).get('telegram_message') if tx and tx.source=='telegram' else None
        if not number:return False
        user=db.get(User,tx.created_by or tx.space_id);who=principal_for(user,'telegram') if user and user.active else None
        if not who or not spaces.resolve(db,who,tx.space_id):return False   # no longer in that household
        config=configuration(db,user.id);answer=confirmation(db,tx,who)
        if not config['chat'] or config['token'].split(':')[0]!=(tx.client_ref or '').split(':')[1]:return False   # they changed to another bot
    edit(config['token'],config['chat_id'],number,*answer);return True


def register_commands(token):
    call(token,'setMyCommands',{'commands':[{'command':c,'description':d} for c,d in COMMANDS]})
