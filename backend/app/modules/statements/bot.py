"""A card statement in a person's own Telegram bot: a PDF, or a photo of it. Read, shown line by line, and imported only
after 確認匯入.

Like a receipt (modules/scan/bot.py) it is a draft among the questions that wait for an answer, and forgotten with them
after two days; the file itself is never kept. A password is not asked for here: a chat keeps what was typed.
"""
import logging
from datetime import date,datetime,timedelta
from decimal import Decimal
from ...core import rls,spaces
from ...core.models import User
from ...db import now,transaction
from ...telegram import split_text
from ...telegram_chat import TZ,Chat,Refused,amount_text,button,edit,full,last_photo,put,rows,short,waiting
from ...workflows import enqueue
from ..reminders import bot as reminder_bot
from ..reminders import reader
from ..reminders.service import day_text,today
from . import filing,passwords,pdf,reading

log=logging.getLogger(__name__)
READING='讀取帳單中…（掃描檔或照片可能要一兩分鐘）'
EXPIRED='這份帳單已經過期，請重新傳一次。'
BROKEN='處理時發生問題，沒有匯入。請再傳一次，或到網站的「帳單對帳」上傳。'
LOCKED='這份 PDF 有密碼，或存好的密碼不對。\n\n請不要把密碼傳在這裡：聊天紀錄會一直留著。請到網站的「記帳設定 → 帳戶」，在這張卡填「帳單 PDF 密碼」，再按「再試一次」。也可以直接在網站的「帳單對帳」上傳這個檔案。'
RESULTS={'matched':'對到','created':'新增','payment':'繳款','already_imported':'已匯入過'}


def is_pdf(document):return (document or {}).get('mime_type')=='application/pdf' or str((document or {}).get('file_name','')).lower().endswith('.pdf')


class Statements:
    def __init__(self,chat):self.chat=chat;self.me=chat.user_id

    # ---------- the file ----------
    def received(self,message):
        """A PDF is always read at once: there is nothing else to do with one."""
        document=message['document']
        if document.get('file_size',0)>pdf.MAX_BYTES:raise Refused(f'檔案太大，請傳 {pdf.MAX_BYTES//1_000_000} MB 以內的 PDF。')
        ref=f'{message["message_id"]}.0'
        with transaction() as db:
            self.chat.person(db,'ledger:write');new=waiting(db,self.me,ref) is None
            if new:put(db,self.me,ref,new=True,file=document['file_id'],name=str(document.get('file_name') or '')[:100],sent=self.chat.sent().isoformat())
        self.start(ref)

    def pointed(self):
        """匯入帳單: about the photo or the PDF it answers, or the last photo of the past minutes."""
        about=self.chat.message.get('reply_to_message') or {};flow=reminder_bot.Flow(self.chat)
        if flow.statement(about):return True
        if about.get('photo') or about.get('document'):
            file=flow.file(about);ref=f'{about["message_id"]}.0'
            with transaction() as db:self.chat.person(db,'ledger:write');old=waiting(db,self.me,ref);put(db,self.me,ref,new=old is None,photo=file,**({} if old else {'sent':self.chat.sent().isoformat()}))
            self.start(ref);return True
        with transaction() as db:self.chat.person(db,'ledger:write');found=last_photo(db,self.me,now()-timedelta(minutes=reminder_bot.PHOTO_MINUTES))
        if found:self.start(found[1])
        else:self.chat.say('請先把帳單傳給我：PDF 檔案，或帳單明細的照片。')
        return True

    def start(self,ref,show=False):
        """Read the file or the photo of this message, unless that is under way or done."""
        tell=self.chat.show if show else self.chat.say
        with transaction() as db:
            self.chat.person(db,'ledger:write');item=waiting(db,self.me,ref)
            if not item or not (item.get('file') or item.get('photo')):return tell(EXPIRED)
            if (item.get('statement') or {}).get('state') in ('reading','open','done'):return   # a double tap
            number=tell(READING);put(db,self.me,ref,statement={'state':'reading'})
            enqueue(db,'ledger_statement_read',{'user_id':self.me,'ref':ref,'message':number},queue='ledger',priority=1)

    def cards(self,db):
        """[(ledger, card)] of the ledger entries go to, and of their own."""
        homes={s.space_id:s for s in (self.chat.home(db),spaces.personal(self.me))}.values();return [(s,a) for s in homes if s.can('manage') for a in filing.cards(db,s)]

    def chosen(self,db,x):return next(((s,a) for s,a in self.cards(db) if a.id==x.get('account')),(None,None))

    # ---------- the draft ----------
    def present(self,db,ref,x):
        """(lines to be read, what to decide, buttons)."""
        space,account=self.chosen(db,x);put(db,self.me,ref,statement={**x,'state':'open'})
        if not account:
            found=self.cards(db)
            if not found:raise Refused('還沒有可以匯入的信用卡帳戶。請先到網站的「記帳設定 → 帳戶」新增信用卡，再傳一次。')
            return '',f'{x["issuer"] or "帳單"}｜{len(x["rows"])} 筆\n\n這是哪一張卡的帳單？',rows([button(a.name[:30],f'ia:{ref}:{short(a.id)}') for _,a in found[:20]],2)+[[button('取消','in:'+ref)]]
        stamp=now();count,results=filing.trial(db,space,db.get(User,self.me),account.id,rows=filing.rows_of(x['rows'],account.currency));day=today(stamp)
        lines=[]
        for r in results:
            amount=Decimal(r['amount']) if r['direction']=='expense' else -Decimal(r['amount']);known=r['known_as'] if r['known_as'] and r['known_as']!=r['description'] else ''
            lines.append(f'{date.fromisoformat(r["date"]):%m/%d} {r["description"][:40]} {amount_text(amount,account.currency)}｜{RESULTS[r["status"]]}'+(f'「{known[:20]}」' if known else ''))
        told=[f'{account.name}'+('' if space.personal else f'（{space.name}）')+f'｜{len(x["rows"])} 筆'+(f'｜{day_text(date.fromisoformat(x["closing"]),day)} 結帳' if x['closing'] else ''),'']
        told.append(('✓ ' if x['check']['state']=='ok' else '請注意：')+x['check']['text'])
        if x['unclear']:told.append(f'請注意：有 {len(x["unclear"])} 行沒有讀清楚，不會匯入：'+'；'.join(x['unclear'][:5]))
        if x.get('missed'):told.append('請注意：'+x['missed'])
        if x['from']=='model':told.append('這是從圖片讀的，請核對日期和金額。')
        plan=filing.bill(db,space,account,x,stamp)
        told+=['','確認後：'+'、'.join(t for t in (f'新增 {count["created"]} 筆' if count['created'] else '',f'{count["matched"]} 筆對到原有的記錄' if count['matched'] else '',f'{count["skipped"]} 筆之前匯入過，略過' if count['skipped'] else '') if t)+'。']
        if plan:told.append(plan['text']+('' if plan['text'].endswith('。') else '。'))
        told.append('要改其中幾筆，請到網站的「帳單對帳」上傳。');only=plan and plan['what'] in ('update','create')
        return '\n'.join(lines),'\n'.join(told),[[button('確認匯入','iy:'+ref),button('取消','in:'+ref)],[*([button('只設提醒','io:'+ref)] if only else []),button('改帳戶','if:'+ref)]]

    def decided(self,db,ref,x):
        """After a button: the lines were read before, so only what is to be decided now."""
        lines,told,keys=self.present(db,ref,x);self.chat.show(lines+'\n\n'+told if lines and len(lines)+len(told)<3400 else told,keys)

    # ---------- buttons ----------
    def press(self,kind,rest):
        """ik read a photo as a statement · it try again · iy import · io only the reminder · in cancel · if another card · ia this card"""
        ref,_,more=rest.partition(':')
        if kind in ('ik','it'):return self.start(ref,show=True)
        with transaction() as db:
            user=self.chat.person(db,'ledger:write');item=waiting(db,self.me,ref);x=dict((item or {}).get('statement') or {})
            if kind=='in':
                if x.get('state')=='done':return
                put(db,self.me,ref,statement=None,file=None,photo=None);return self.chat.show('已取消，沒有匯入。')
            if x.get('state')!='open':return self.chat.show(EXPIRED) if not item else None   # imported or cancelled by an earlier tap
            if kind=='if':return self.decided(db,ref,{**x,'account':None})
            if kind=='ia':
                try:x['account']=full(more)
                except ValueError:return
                return self.decided(db,ref,x)
            if kind not in ('iy','io'):return
            space,account=self.chosen(db,x);stamp=now()
            if not account:return self.decided(db,ref,x)
            told=[];results=[]
            if kind=='iy':
                batch,results,_=filing.file(db,space,user,account.id,filename=(item.get('name') or 'Telegram 照片'),rows=filing.rows_of(x['rows'],account.currency),detail={'statement':{k:x[k] for k in ('issuer','last4','closing','due','total','minimum','new')}})
                told.append(f'已匯入「{account.name}」的帳單：新增 {batch.created} 筆、對到 {batch.matched} 筆'+(f'、略過 {batch.skipped} 筆' if batch.skipped else '')+'。')
            said,_r=filing.remind(db,space,account,x,stamp)
            if said:told.append(said)
            filing.paid(db,space,stamp);put(db,self.me,ref,statement={'state':'done'},file=None,photo=None)
            # Told before it is saved: when Telegram is out of reach, nothing has happened and the button is pressed again.
            self.chat.show('\n\n'.join(told))
        filing.counted(results)


# ---------- the background job ----------

def other_bill(db,chat,ref,x,stamp):
    """Something to pay without lines to import: electricity, telephone. A reminder to be confirmed, as from a photo."""
    flow=reminder_bot.Flow(chat);r=flow.draft(db,ref,source='photo',kind='card' if x['card'] else 'other')
    if not r:return None
    money=lambda v:'' if v is None else str(v)
    reader.fill_bill(db,r,reader.BillText(is_bill=True,credit_card=x['card'],issuer=x['issuer'],last4=(x['last4'] or [''])[0],pay_before_date=money(x['due']),total_amount=money(x['total']),minimum_amount=money(x['minimum'])),stamp)
    if r.amount==0 and not r.detail['missing']:db.delete(r);return f'{r.name}這一期應繳 0 元，不需要設定提醒。',None
    return reminder_bot.present(db,r,stamp)


def read(db,p):
    """Job `ledger_statement_read`. Whatever happens, the message that said 讀取中 gets an answer."""
    from ...telegram import TelegramError,configuration,download
    uid,ref=p['user_id'],p['ref'];rls.allow(db,uid);config=configuration(db,uid);user=db.get(User,uid);item=waiting(db,uid,ref,lock=False)   # not locked: other messages are answered meanwhile
    source=(item or {}).get('file') or (item or {}).get('photo')
    if not source or (item.get('statement') or {}).get('state')!='reading' or not user or not user.active or not config['chat'] or not config['token']:return {'status':'not_needed'}
    chat=Chat(uid,config['token'],{'message':{'message_id':p['message'],'chat':{'id':config['chat_id']}}});mine=Statements(chat)
    x=data=None;failure,keys='',None;stamp=now()
    try:
        chat.person(db,'ledger:write');known=passwords.known(db,[a for _,a in mine.cards(db)])
        try:data=download(config['token'],source,pdf.MAX_BYTES)
        except TelegramError:raise ValueError('沒有拿到檔案，請再傳一次。') from None
        x,used=reading.read(data,datetime.fromisoformat(item['sent']).astimezone(TZ).date(),[word for _,word in known],reader.available(db))
    except pdf.Locked:failure=LOCKED;keys=[[button('再試一次','it:'+ref),button('取消','in:'+ref)]]
    except ValueError as exc:failure=str(exc)
    except Exception as exc:log.warning('Statement not read: %s',type(exc).__name__);failure=BROKEN
    finally:data=None
    lines,told='',failure
    if x:
        try:
            with db.begin_nested():
                if x['rows']:
                    account=filing.card_of([a for _,a in mine.cards(db)],x,known[used][0] if used>=0 else None);lines,told,keys=mine.present(db,ref,{**x,'account':account and account.id})
                else:
                    answer=other_bill(db,chat,ref,x,stamp);put(db,uid,ref,statement={'state':'done'},file=None);told,keys=answer or ('這份帳單已經處理過了。',None)
        except Refused as exc:told,keys=str(exc),None;x=None
        except Exception as exc:log.warning('Statement not shown: %s',type(exc).__name__);lines,told,keys='',BROKEN,None;x=None
    if not x:put(db,uid,ref,statement=None)   # it can be sent, or the button pressed, again
    answer=split_text(lines+'\n\n'+told if lines else told) if len(lines)+len(told)<3400 else [*split_text(lines),told]
    edit(config['token'],config['chat_id'],p['message'],answer[0],keys if len(answer)==1 else None)
    for n,part in enumerate(answer[1:],2):chat.say(part,keys if n==len(answer) else None)
    return {'status':'read' if x else 'failed'}
