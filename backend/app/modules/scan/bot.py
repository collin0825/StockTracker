"""A photographed receipt in a person's own Telegram bot: read, shown, and recorded only after 確認記帳.

Until then it is a draft next to Telegram's number of the photo, among the questions that wait for an answer
(telegram_chat.keep), and forgotten with them after two days. The picture itself is never kept.
"""
import logging
import re
from datetime import date,datetime,timedelta
from decimal import Decimal
from sqlalchemy import select
from ...core import rls
from ...db import now,transaction
from ...models import AppSetting
from ...telegram_chat import TZ,Chat,Refused,amount_text,button,edit,full,last_photo,put,rows,short,waiting
from ...workflows import enqueue
from ..ledger import access,quick_entry
from ..ledger.models import LedgerAccount
from ..reminders import reader,words
from ..reminders.bot import ANSWER_MINUTES,PHOTO_MINUTES,Flow,_key
from ..reminders.service import day_text
from . import pictures,receipt

log=logging.getLogger(__name__)
READING='讀取中…（沒有 QR code 的收據可能要一分鐘）'
EXPIRED='這張照片已經過期，請重新傳一次。'
BROKEN='處理時發生問題，沒有記帳。請再傳一次，或直接輸入，例如：午餐 120'
LISTED=8
QUESTIONS={'amount':('金額','實際付了多少錢？\n例如：340、12.5 美元'),'date':('日期','是哪一天的消費？\n例如：昨天、12/24'),'store':('店名','這是哪一家店？\n之後同一家店的發票會自動帶入。')}


def purchase_day(text,today):
    """昨天, 12/24, 2026/12/24 or 115/12/24; nothing still to come."""
    text=quick_entry.clean(text);day=quick_entry.day_of(text,today)
    return day or (words.printed_date(text,today,back=receipt.MAX_AGE,ahead=timedelta()) if re.fullmatch(r'[\d/年月日號民國.\-]+',text) else None)


class Receipts:
    def __init__(self,chat):self.chat=chat;self.me=chat.user_id

    # ---------- the photo ----------
    def start(self,ref,show=False):
        """Read the photo of this message, unless that is under way or done."""
        tell=self.chat.show if show else self.chat.say
        with transaction() as db:
            self.chat.person(db,'ledger:write');item=waiting(db,self.me,ref)
            if not item or not item.get('photo'):return tell(EXPIRED)
            had=(item.get('receipt') or {}).get('state')
            if had:
                if not show and had!='reading':self.chat.say(*(self.present(db,ref,dict(item['receipt'])) if had=='open' else ('這張照片已經記過帳了。',None)))
                return   # a double tap
            number=tell(READING);put(db,self.me,ref,receipt={'state':'reading'})
            enqueue(db,'ledger_receipt_read',{'user_id':self.me,'ref':ref,'message':number},queue='ledger',priority=1)

    def pointed(self):
        """這是發票, 記帳: about the photo it answers, or the last one of the past minutes."""
        about=self.chat.message.get('reply_to_message') or {}
        if Flow(self.chat).statement(about):return True
        if about.get('photo') or about.get('document'):
            file=Flow(self.chat).file(about);ref=f'{about["message_id"]}.0'
            with transaction() as db:
                self.chat.person(db,'ledger:write')
                item=waiting(db,self.me,ref);put(db,self.me,ref,new=item is None,photo=file,**({} if item else {'sent':self.chat.sent().isoformat()}))
            self.start(ref);return True
        with transaction() as db:self.chat.person(db,'ledger:write');found=last_photo(db,self.me,now()-timedelta(minutes=PHOTO_MINUTES))
        if found:self.start(found[1])
        return bool(found)

    # ---------- the draft ----------
    def present(self,db,ref,r):
        """The next open question, or everything to be confirmed."""
        space=self.chat.home(db);x=receipt.completed(db,space,r);had=x['recorded']
        if had is not None:
            put(db,self.me,ref,receipt={'state':'done'})
            return '這張發票已經記過了'+(f'：\n{had["merchant"]} {amount_text(Decimal(had["amount"]),had["currency"])}（{datetime.fromisoformat(had["at"]).astimezone(TZ):%m/%d}）' if had else '。')+'\n\n這次沒有再記。',None
        account=self.account(db,space,r);put(db,self.me,ref,receipt=r)
        for field in ('amount','date','store'):
            if not x[field]:return self.question(db,ref,field,x)
        today=now().astimezone(TZ).date();day=date.fromisoformat(x['date'])
        lines=['請確認這筆支出：'+('' if space.personal else f'（記到「{space.name}」）'),x['store'],f'{amount_text(Decimal(x["amount"]),x["currency"])}｜{day_text(day,today)}'+(f' {x["time"]}' if x['time'] else '')+(f'｜{account.name}' if account else '')]
        if x['number']:lines.append(f'發票 {x["number"]}')
        lines+=[f'・{i["name"]}'+(f' ×{i["quantity"]}' if i['quantity'] not in (None,'1') else '')+(f'　{amount_text(Decimal(i["amount"]),x["currency"])}' if i['amount'] is not None else '') for i in x['items'][:LISTED]]
        left=max(0,len(x['items'])-LISTED)+x['more']
        if left:lines.append(f'・另有 {left} 項')
        if x['warnings']:lines+=['',*[f'請注意：{w}' for w in x['warnings']]]
        if x['similar']:lines+=['',*[f'可能重複：{datetime.fromisoformat(s["at"]).astimezone(TZ):%m/%d %H:%M} 的「{s["merchant"][:40]}」也是 {amount_text(Decimal(s["amount"]),s["currency"])}。' for s in x['similar'][:2]]]
        change=[button('改'+name,f'ef:{ref}:{field}') for field,(name,_) in QUESTIONS.items()]
        return '\n'.join(lines),[[button('確認記帳','ey:'+ref),button('取消','en:'+ref)],change,*([[button('選帳戶' if not account else '改帳戶',f'ef:{ref}:account')]] if self.accounts(db,space) else [])]

    def question(self,db,ref,field,x):
        cancel=[button('取消','en:'+ref)] if any(not x[f] for f in ('amount','date','store')) else [button('返回','eb:'+ref)]
        if field=='account':return '從哪個帳戶付的？',rows([button(a.name[:30],f'ea:{ref}:{short(a.id)}') for a in self.accounts(db,self.chat.home(db))[:20]],2)+[[button('不指定',f'ea:{ref}:-'),*cancel]]
        self.expect(db,ref,field);known=[x['store'],amount_text(Decimal(x['amount']),x['currency']) if x['amount'] else '',x['date'] and x['date'].replace('-','/')]
        about='｜'.join(k for k in known if k)
        if field=='store' and not x['store']:about='\n'.join([about,*['・'+i['name'] for i in x['items'][:3]]])
        own=[button('今天',f'ed:{ref}:0'),button('昨天',f'ed:{ref}:1')] if field=='date' else [button(f'就寫「{x["items"][0]["name"][:20]}」','ei:'+ref)] if field=='store' and x['items'] and not x['store'] else []
        return (about+'\n\n' if about else '')+QUESTIONS[field][1],[*([own] if own else []),cancel]

    def accounts(self,db,space):
        A=LedgerAccount;return list(db.scalars(select(A).where(A.space_id==space.space_id,A.archived.is_(False),A.id.not_in(access.view(db,space).limited)).order_by(A.name)))

    def account(self,db,space,r):
        """The chosen one, as long as it belongs to the ledger that entries go to."""
        found=next((a for a in self.accounts(db,space) if a.id==r.get('account')),None);r['account']=found and found.id;return found

    # ---------- answers ----------
    def expect(self,db,ref,field):
        value={'receipt':ref,'field':field,'at':now().isoformat()};row=db.get(AppSetting,_key(self.me))
        if row:row.value=value
        else:db.add(AppSetting(key=_key(self.me),value=value))
        db.flush()

    def settled(self,db,ref):
        row=db.get(AppSetting,_key(self.me))
        if row and row.value.get('receipt')==ref:db.delete(row);db.flush()

    def draft(self,db,ref):
        r=(waiting(db,self.me,ref) or {}).get('receipt') or {};return dict(r) if r.get('state')=='open' else None

    def answer(self,db,row,text):
        """Whether the message was the answer to the question in `row`."""
        ref,field=row.value['receipt'],row.value['field'];r=self.draft(db,ref)
        if not r or not self.fill(r,field,text):return False
        db.delete(row);db.flush();self.chat.say(*self.present(db,ref,r));return True

    def fill(self,r,field,text):
        text=text.strip();today=now().astimezone(TZ).date()
        if field=='amount':
            found=words.answer_amount(text)
            if not found or not 0<Decimal(found[0])<=100_000_000:return False
            r['amount'],r['currency']=found
        elif field=='date':
            day=purchase_day(text,today)
            if not day:return False
            if day.isoformat()!=r['date']:r['date'],r['time']=day.isoformat(),None
        elif field=='store':
            # 午餐 120 is a new entry; 7-11 and 85度C are shops.
            if words.is_reminder(text) or re.search(r'\s[+$]?(?:NT\$)?\d[\d,.]*\s*(?:元|塊|圓)?$',text) and any(e.item for e in quick_entry.parse(text,today)):return False
            r['store']=re.sub(r'\s+',' ',text)[:80];r.pop('unnamed',None)
        return True

    # ---------- buttons ----------
    def press(self,kind,rest):
        """ek read · ey record · en cancel · eb back · ef change · ed day · ea account · ei an item for a name"""
        ref,_,more=rest.partition(':')
        if kind=='ek':return self.start(ref,show=True)
        with transaction() as db:
            self.chat.person(db,'ledger:write');item=waiting(db,self.me,ref);r=self.draft(db,ref)
            if not r:return self.chat.show(EXPIRED) if not item else None   # recorded or cancelled by an earlier tap
            if kind=='en':put(db,self.me,ref,receipt=None,photo=None);self.settled(db,ref);return self.chat.show('已取消，沒有記帳。')
            if kind=='ef':
                if more not in (*QUESTIONS,'account'):return
                return self.chat.show(*self.question(db,ref,more,receipt.completed(db,self.chat.home(db),r)))
            if kind=='ed' and more in ('0','1'):r['date']=(now().astimezone(TZ).date()-timedelta(days=int(more))).isoformat();r['time']=None
            elif kind=='ei' and r['items']:r['store']=r['items'][0]['name'];r['unnamed']=True
            elif kind=='ea':r['account']=full(more) if more!='-' else None
            elif kind not in ('eb','ey'):return
            self.settled(db,ref)
            found=self.payload(db,r,item) if kind=='ey' else None
            if not found:return self.chat.show(*self.present(db,ref,r))
            payload,names=found;payload['client_id']=self.chat.client_id(ref)
        def recorded(db,tx):
            put(db,self.me,ref,receipt={'state':'done'})
            if not r.get('unnamed'):receipt.remember(db,self.me,*names)
        self.chat.record(payload,self.chat.show,repeat=True,after=recorded,same=lambda db,tx:self.present(db,ref,r))

    def payload(self,db,r,item):
        """What will be recorded, or None while something is open."""
        space=self.chat.home(db);x=receipt.completed(db,space,r)
        if x['recorded'] is not None or not all(x[f] for f in ('amount','date','store')):return None
        account=self.account(db,space,r);day=date.fromisoformat(x['date']);stamp=datetime.fromisoformat(item['sent']).astimezone(TZ)
        if day>stamp.date():stamp=now().astimezone(TZ)   # answered on another day than the photo was sent
        return {'amount':x['amount'],'currency':x['currency'],'merchant':x['store'],'direction':'expense','account_id':account and account.id,'note':x['note'],'occurred_at':receipt.when(day,x['time'],stamp.date(),stamp),
            'invoice_key':receipt.key(x['number'],day)},(x['seller'],x['store'])


# ---------- the background job ----------

def read(db,p):
    """Job `ledger_receipt_read`. Whatever happens, the message that said 讀取中 gets an answer."""
    from ...core.models import User
    from ...telegram import TelegramError,configuration,download
    uid,ref=p['user_id'],p['ref'];rls.allow(db,uid);config=configuration(db,uid);user=db.get(User,uid);item=waiting(db,uid,ref,lock=False)   # not locked: other messages are answered meanwhile
    if not item or not item.get('photo') or (item.get('receipt') or {}).get('state')!='reading' or not user or not user.active or not config['chat'] or not config['token']:return {'status':'not_needed'}
    seen=picture=None;failure=''
    try:
        try:picture=download(config['token'],item['photo'],pictures.MAX_BYTES)
        except TelegramError:raise ValueError('沒有拿到照片，請再傳一次。') from None
        seen=receipt.scanned(picture)
        if not seen:
            if not reader.available(db):raise ValueError(receipt.no_model())
            seen=receipt.understood(picture,datetime.fromisoformat(item['sent']).astimezone(TZ).date())
    except ValueError as exc:failure=str(exc)
    except Exception as exc:log.warning('Receipt not read: %s',type(exc).__name__);failure=BROKEN
    finally:picture=None
    chat=Chat(uid,config['token'],{'message':{'message_id':p['message'],'chat':{'id':config['chat_id']}}});answer=(failure,None)
    if seen:
        try:
            with db.begin_nested():chat.person(db,'ledger:write');answer=Receipts(chat).present(db,ref,{**seen,'state':'open'})
        except Refused as exc:answer=(str(exc),None);seen=None
        except Exception as exc:log.warning('Receipt not shown: %s',type(exc).__name__);answer=(BROKEN,None);seen=None
    if not seen:put(db,uid,ref,receipt=None)   # the photo can be sent, or 記一筆 be pressed, again
    edit(config['token'],config['chat_id'],p['message'],*answer);return {'status':'read' if seen else 'failed'}
