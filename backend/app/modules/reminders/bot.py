"""Reminders in a person's own Telegram bot: by a sentence, by a photographed bill, and the buttons.

A sentence the rules understand is set up at once and can be taken back. Whatever a model read, a sentence
or a bill, is shown first and only counts after 確認. Until then it is a draft: the same row, the same
questions and the same buttons for changing it.
"""
from datetime import datetime,timedelta
from decimal import Decimal
from ...core import rls
from ...core.catchup import TZ,at
from ...db import now,transaction
from ...models import AppSetting
from ...telegram_chat import Refused,button,clear_buttons,full,kept,keep,last_photo,rows,short
from ...workflows import enqueue
from ..ledger import quick_entry
from ..ledger.models import LedgerAccount
from . import reader,service,words
from .models import Reminder
from .service import day_text,money,own,to_come,today

ANSWER_MINUTES=30
PHOTO_MINUTES=10
LISTED=20
EXAMPLE='例如：\n提醒我 1/5 繳國泰卡費 12846\n每個月 5 號提醒我繳房租 15000\n下週五早上九點提醒我繳電話費\n\n也可以傳帳單的照片，說明寫「帳單提醒」。'
FIELDS={'date':('日期','哪一天？\n例如：1/8、下週五、每月 5 號'),'month':('月份','下一次是哪個月？'),'time':('時間','幾點提醒？\n例如：早上 9 點、20:30'),'amount':('金額','多少錢？\n例如：12846'),'name':('名稱','要提醒你什麼？\n例如：國泰卡費')}
DAY_CHOICES=(7,3,1,0)
REPEAT_NAMES={'none':'不重複','weekly':'每週','monthly':'每月','bimonthly':'每兩個月','yearly':'每年'}


def _key(user_id):return 'tg_expect:'+user_id
def _days(n):return '當天' if n==0 else f'{n} 天前'
def _due(r):return f'{r.due_on:%y%m%d}'
def _done(r):return '已繳' if service.is_payment(r) else '完成'


# ---------- what is shown ----------

def describe(db,r,stamp):
    day=today(stamp);lines=[service.title(r) or '（還沒有名稱）']
    if r.due_on:
        rhythm=service.rhythm(r);lines.append((f'{rhythm}，下一次 ' if rhythm else '到期：')+day_text(r.due_on,day))
        if r.status!='paused':
            times=to_come(r,stamp);left=(r.due_on-day).days
            lines.append(f'提醒：{"、".join(day_text(t.astimezone(TZ).date(),day) for t in times)} {r.remind_at}' if times else '這一次的提醒時間都過了'+('，隔天會再問你一次。' if left>=0 else '。'))
    account=db.get(LedgerAccount,r.account_id) if r.account_id else None
    if account:lines.append(f'信用卡：{account.name}')
    if r.detail.get('minimum'):lines.append(f'最低應繳 {money(float(r.detail["minimum"]),r.currency)}')
    if r.status=='paused':lines.append('（已停止提醒）')
    return '\n'.join(lines)


def buttons(r):
    """Under a reminder that was sent."""
    key=short(r.id);return [[button(_done(r),f'rp:{key}:{_due(r)}'),button('明天再提醒',f'rs:{key}:{_due(r)}')],[button('修改','re:'+key),button('停止提醒','rx:'+key)]]


def created(db,r,stamp,said='已設定提醒'):
    key=short(r.id);return f'{said}\n{describe(db,r,stamp)}',[[button('修改','re:'+key),button('復原','rd:'+key)]]


def manage(db,r,stamp):
    key=short(r.id);line=[button('修改','re:'+key),button('停止提醒','rx:'+key) if r.status=='active' else button('重新開始','rg:'+key),button('刪除','rd:'+key)]
    return describe(db,r,stamp),([[button(_done(r),f'rp:{key}:{_due(r)}')]] if r.status=='active' else [])+[line,[button('回到清單','rl:')]]


def menu(db,r,stamp):
    """What can be changed."""
    key=short(r.id);field=lambda f:button(FIELDS[f][0],f'rf:{key}:{f}');more=[field('name'),button('提前提醒','rf:'+key+':days'),button('重複','rf:'+key+':repeat')]
    end=[button('確認','ry:'+key),button('取消','rn:'+key)] if r.status=='draft' else [button('改好了','ro:'+key)]
    return describe(db,r,stamp)+'\n\n要改哪一項？',[[field('date'),field('time'),field('amount')],more,*([[button('信用卡','rf:'+key+':account')]] if reader.cards(db,r.user_id) else []),end]


def list_view(db,user_id,stamp):
    found=service.view(db,user_id,stamp);live=sorted((x for x in found if x['status'] in ('active','paused')),key=lambda x:(x['status']!='active',x['due_on']))
    if not live:return '還沒有提醒。\n\n'+EXAMPLE,None
    day=today(stamp);lines=['提醒清單'];keys=[]
    for n,x in enumerate(live[:LISTED],1):
        due=datetime.fromisoformat(x['due_on']).date();amount=f' {money(x["amount"],x["currency"])}' if x['amount'] is not None else ''
        lines.append(f'{n}. {x["name"]}{amount}｜'+('已停止' if x['status']=='paused' else f'已過期 {-x["days_left"]} 天' if x['days_left']<0 else day_text(due,day))+(f'｜{x["rhythm"]}' if x['rhythm'] else ''))
        keys.append(button(f'{n}. {x["name"][:14]}','ro:'+short(x['id'])))
    if len(live)>LISTED:lines.append(f'另有 {len(live)-LISTED} 個，請到網站的「提醒」查看。')
    return '\n'.join([*lines,'','按下面的按鈕修改或刪除。']),rows(keys,2)


# ---------- drafts: one question after another ----------

def use(db,r,seen,stamp):
    """Put what a sentence says into a draft."""
    r.name=seen.name;r.amount=Decimal(seen.amount) if seen.amount else None;r.currency=seen.currency;r.repeat=seen.repeat;r.remind_at=seen.time or words.DEFAULT_TIME;r.days_before=list(words.DEFAULT_DAYS if seen.days is None else seen.days)
    account,_=reader.match_card(db,r.user_id,text=words.normal(r.name)) if seen.card or r.name else (None,[])
    if account and (seen.card or account.name in r.name):r.account_id=account.id
    r.kind='card' if seen.card or r.account_id else 'other'
    if seen.due:service.set_due(r,seen.due,seen.anchor)
    r.detail={**r.detail,'missing':list(seen.missing),**({'day':seen.anchor} if 'month' in seen.missing else {}),'either':list(seen.either),**({'over':seen.over.isoformat()} if seen.over else {})}


def expect(db,user_id,rid,name,stamp):
    value={'id':rid,'field':name,'at':stamp.isoformat()};row=db.get(AppSetting,_key(user_id))
    if row:row.value=value
    else:db.add(AppSetting(key=_key(user_id),value=value))
    db.flush()


def soon(r,anchor,stamp):
    """The first such day of a month whose hour is still to come."""
    day=today(stamp);first=words.first_from(day,'monthly',anchor);return words.following(first,'monthly',anchor) if at(first,r.remind_at)<=stamp else first


def question(db,r,name,stamp):
    """(text, buttons) for one open point; a typed answer is understood for a while."""
    key=short(r.id);cancel=[button('取消','rn:'+key)] if r.status=='draft' else [button('返回','re:'+key)];either=r.detail.get('either') if name=='time' else None
    if name=='account':
        mine=reader.cards(db,r.user_id);return f'{service.title(r)}\n\n這是哪一張卡的帳單？',rows([button(a.name[:30],f'ra:{key}:{short(a.id)}') for a in mine[:12]],2)+[[button('不連到信用卡',f'ra:{key}:-')],cancel]
    if name=='days':
        have=set(r.days_before);return describe(db,r,stamp)+'\n\n什麼時候提醒？可以選好幾個。',[[button(('✓ ' if d in have else '')+_days(d),f'rv:{key}:d:{d}') for d in sorted({*DAY_CHOICES,*have},reverse=True)][:8],[button('改好了','re:'+key)]]
    if name=='repeat':return describe(db,r,stamp)+'\n\n多久一次？',[*rows([button(('✓ ' if r.repeat==k else '')+text,f'rv:{key}:r:{k[0]}') for k,text in REPEAT_NAMES.items()],3),[button('返回','re:'+key)]]
    expect(db,r.user_id,r.id,name,stamp);text=FIELDS[name][1]
    if name=='month':
        first=soon(r,r.detail['day'],stamp);both=(first,words.following(first,'monthly',r.detail['day']))
        return service.title(r)+('\n\n' if r.name else '')+f'每兩個月{service.of_month(r.detail["day"])}。'+text,[[button(f'{d.month} 月（{d:%m/%d}）',f'rv:{key}:m:{d.month}') for d in both],cancel]
    if name=='date' and r.repeat=='bimonthly':text='下一次是哪一天？請連月份一起寫。\n例如：1/8'
    if name=='date' and r.detail.get('over'):text=f'{r.detail["over"].replace("-","/")} 已經過了。'+text
    if name=='amount':cancel=[button('不填金額',f'rv:{key}:a:-'),*cancel]
    if either:hour=int(either[0][:2]);return f'{service.title(r)}\n\n{hour} 點是早上還是下午？',[[button(f'早上 {either[0]}',f'rv:{key}:t:{either[0].replace(":","")}'),button(f'下午 {either[1]}',f'rv:{key}:t:{either[1].replace(":","")}')],cancel]
    return (service.title(r)+'\n\n' if r.name else '')+text,[cancel]


def present(db,r,stamp):
    """The next question of a draft; when nothing is open, the draft to be confirmed or the finished reminder."""
    missing=[m for m in r.detail.get('missing',[])]
    if missing:return question(db,r,missing[0],stamp)
    if not r.detail.get('confirm'):return finish(db,r,stamp)
    key=short(r.id);same=service.same_bill(db,r.user_id,r.account_id,r.due_on,r.detail,besides=r.id) if r.kind=='card' else None
    text='請確認這個提醒：\n'+describe(db,r,stamp)
    if same:text+=f'\n\n這一期已經有提醒（{service.title(same)}，{day_text(same.due_on,today(stamp))}），確認後會更新它，不會多一筆。'
    r.updated_at=stamp;return text,[[button('確認','ry:'+key),button('修改','re:'+key),button('取消','rn:'+key)]]


def finish(db,r,stamp):
    """A draft becomes a reminder, or updates the one that is there for the same bill."""
    same=service.same_bill(db,r.user_id,r.account_id,r.due_on,r.detail,besides=r.id) if r.kind=='card' else None
    if same:
        if r.repeat!='none':   # another rhythm for the same card
            same.repeat=r.repeat;service.set_due(same,r.due_on,r.anchor_day);same.days_before=r.days_before;same.remind_at=r.remind_at;same.amount=r.amount if r.amount is not None else same.amount;service.touch(db,same,stamp);moved(db,same)
        else:service.apply_bill(db,same,r.due_on,r.amount,stamp,{k:v for k,v in r.detail.items() if k in ('bank','last4','minimum')})
        db.delete(r);db.flush();r=same;said='已更新原有的提醒'
    else:r.status='active';r.detail={k:v for k,v in r.detail.items() if k in ('bank','last4','minimum')};service.touch(db,r,stamp);said='已設定提醒'
    due=r.due_on
    if service.settle(db,r,stamp):return f'帳上已經有轉入這張卡的繳款，這一期（{day_text(due,today(stamp))}）視為已繳，不會再提醒。',[[button('還沒繳，照樣提醒',f'ru:{short(r.id)}:{due:%y%m%d}')]]
    return created(db,r,stamp,said) if not same else (f'{said}\n{describe(db,r,stamp)}',[[button('修改','re:'+short(r.id))]])


def moved(db,r):
    """The due day of the card on the website follows its reminder."""
    account=db.get(LedgerAccount,r.account_id) if r.follows_card and r.account_id else None
    if account and r.repeat=='monthly' and account.due_day!=r.anchor_day:account.due_day=r.anchor_day;account.version+=1


# ---------- a message or a button ----------

class Flow:
    def __init__(self,chat):self.chat=chat;self.stamp=now();self.local=self.stamp.astimezone(TZ)

    def ref(self,ref):return f'tg:{self.chat.token.split(":")[0]}:{self.chat.chat_id}:{ref}'

    def draft(self,db,ref,**given):
        """A new draft, or None when this message was already answered."""
        found=db.query(Reminder).filter_by(user_id=self.chat.user_id,client_ref=self.ref(ref)).first()
        return None if found else service.make(db,self.chat.user_id,self.stamp,name=given.pop('name',''),status='draft',client_ref=self.ref(ref),**given)

    # The answer is sent before the work is saved: when Telegram is out of reach, nothing has happened and
    # the message is simply read again.
    def text(self,line,ref):
        seen=words.read(line,self.local)
        if seen.problem:raise Refused(seen.problem)
        with transaction() as db:
            self.chat.person(db,'ledger:write');r=self.draft(db,ref,source='text')
            if not r:return
            use(db,r,seen,self.stamp)
            if not seen.sure:
                r.detail={**r.detail,'confirm':True}
                if reader.available(db):
                    number=self.chat.say('我想一下…');r.detail={**r.detail,'line':line[:500],'message':number,'reading':True}
                    db.flush();enqueue(db,'reminder_read',{'reminder_id':r.id,'user_id':self.chat.user_id},queue='ledger',priority=1);return
            self.chat.say(*present(db,r,self.stamp))

    def answered(self,text):
        """Whether this message was the answer to the last question."""
        with transaction() as db:
            row=db.get(AppSetting,_key(self.chat.user_id),with_for_update=True);asked=row.value if row else {}
            if not asked or self.stamp-datetime.fromisoformat(asked['at'])>timedelta(minutes=ANSWER_MINUTES) or '\n' in text:return False
            self.chat.person(db,'ledger:write')
            if asked.get('receipt') or asked.get('tx'):
                from ..scan.bot import Receipts
                return Receipts(self.chat).answer(db,row,text)
            r=own(db,self.chat.user_id,asked['id'])
            if not r or r.status=='done':return False
            fits=self.fill(db,r,asked['field'],text)
            if fits=='which':self.chat.say(*question(db,r,'time',self.stamp));return True
            if not fits:return False
            db.delete(row);db.flush();self.chat.say(*self.after(db,r,asked['field']));return True

    def typed(self,text):
        """Direct typed field correction (amount, date, name) on a bill reminder draft awaiting confirmation."""
        if words.is_reminder(text):return False
        from ..scan import edit as scan_edit
        reply_mid=(self.chat.message.get('reply_to_message') or {}).get('message_id')
        with transaction() as db:
            rls.allow(db,self.chat.user_id)
            drafts=list(db.query(Reminder).filter_by(user_id=self.chat.user_id,status='draft').order_by(Reminder.updated_at.desc()).limit(10))
            drafts=[d for d in drafts if (d.detail or {}).get('confirm') and not (d.detail or {}).get('reading')]
            if not drafts:return False
            target=None
            if reply_mid:
                target=next((d for d in drafts if (d.detail or {}).get('message')==reply_mid or reply_mid in ((d.detail or {}).get('messages') or [])),None)
            else:
                cutoff=self.stamp-timedelta(minutes=ANSWER_MINUTES)
                target=next((d for d in drafts if d.updated_at and d.updated_at>=cutoff),None)
            if not target:return False
            ops=scan_edit.parse_reminder_edit(text,self.local,target.repeat)
            if not ops:return False
            self.chat.person(db,'ledger:write')
            changes=[]
            for op in ops:
                if op.kind=='set_total':
                    old=money(float(target.amount),target.currency) if target.amount is not None else '未填'
                    target.amount,target.currency=Decimal(op.amount),op.currency
                    changes.append(f'已改金額：{old} → {money(float(target.amount),target.currency)}')
                elif op.kind=='set_date':
                    old=target.due_on.isoformat().replace('-','/') if target.due_on else '未填'
                    service.set_due(target,op.day);moved(db,target)
                    changes.append(f'已改日期：{old} → {op.day.isoformat().replace("-","/")}')
                elif op.kind=='set_name':
                    old=target.name or '未填'
                    target.name=op.name[:100]
                    changes.append(f'已改名稱：{old} → {target.name}')
            old_mid=(target.detail or {}).get('message')
            body,kb=present(db,target,self.stamp)
            clear_buttons(self.chat.token,self.chat.chat_id,old_mid)
            new_mid=self.chat.say('\n'.join(changes)+'\n\n'+body,kb)
            mids=list((target.detail or {}).get('messages') or [])
            if old_mid and old_mid not in mids:mids.append(old_mid)
            if new_mid not in mids:mids.append(new_mid)
            target.detail={**(target.detail or {}),'message':new_mid,'messages':mids[-5:]}
            db.flush()
            return True

    def fill(self,db,r,name,text):
        if name=='date':
            seen=words.answer_date(text,self.local,r.repeat)
            if not seen:return False
            if r.follows_card and seen.repeat not in ('none','monthly'):raise Refused('這是信用卡帳戶每月的繳款提醒，不能改成其他頻率。')
            if seen.repeat!='none':r.repeat=seen.repeat
            if seen.due:service.set_due(r,seen.due,seen.anchor)
            else:r.detail={**r.detail,'missing':['month',*r.detail.get('missing',[])],'day':seen.anchor}
            if seen.time:r.remind_at=seen.time
            if seen.days is not None:r.days_before=list(seen.days)
            if seen.either:r.detail={**r.detail,'missing':[*r.detail.get('missing',[]),'time'],'either':list(seen.either)}
            moved(db,r)
        elif name=='month':
            seen=words.answer_month(text,self.local,r.detail.get('day') or 1)
            if not seen:return False
            self.begin(db,r,*seen)
        elif name=='time':
            clock,either=words.answer_time(text)
            if either:r.detail={**r.detail,'either':list(either)};return 'which'
            if not clock:return False
            r.remind_at=clock;r.detail={k:v for k,v in r.detail.items() if k!='either'}
        elif name=='amount':
            money_=words.answer_amount(text)
            if not money_:return False
            r.amount,r.currency=Decimal(money_[0]),money_[1]
        elif name=='name':
            if words.is_reminder(text) or any(e.item for e in quick_entry.parse(text,self.local.date())):return False   # a new message
            r.name=text.strip()[:100]
        return True

    def begin(self,db,r,due,anchor):
        """The first time of something of every two months."""
        while at(due,r.remind_at)<=self.stamp:due=words.following(due,'bimonthly',anchor)
        service.set_due(r,due,anchor);r.detail={k:v for k,v in r.detail.items() if k!='day'};moved(db,r)

    def after(self,db,r,name):
        r.detail={**r.detail,'missing':[m for m in r.detail.get('missing',[]) if m!=name]}
        if r.status=='draft':r.updated_at=self.stamp;db.flush();return present(db,r,self.stamp)
        service.touch(db,r,self.stamp);left=r.detail['missing'];return question(db,r,left[0],self.stamp) if left else menu(db,r,self.stamp)

    def list(self):
        with transaction() as db:self.chat.person(db,'ledger:read');answer=list_view(db,self.chat.user_id,self.stamp)
        self.chat.say(*answer)

    # ---------- pictures ----------
    def file(self,message):
        """The picture to read, as Telegram's number for it."""
        if message.get('photo'):
            fits=[p for p in message['photo'] if p.get('file_size',0)<=reader.MAX_BYTES];return max(fits or message['photo'],key=lambda p:p.get('width',0)*p.get('height',0))['file_id']
        document=message.get('document') or {};kind=document.get('mime_type','')
        if kind not in reader.FORMATS:raise Refused('只能讀照片（JPEG、PNG、WebP）和 PDF 帳單。'+('iPhone 的 HEIC 照片請直接用「照片」傳送，不要用檔案。' if 'hei' in kind else ''))
        if document.get('file_size',0)>reader.MAX_BYTES:raise Refused(f'檔案太大，請傳 {reader.MAX_BYTES//1_000_000} MB 以內的照片。')
        return document['file_id']

    def photo(self,message):
        from ..statements.bot import Statements,is_pdf
        if is_pdf(message.get('document')):return Statements(self.chat).received(message)
        file=self.file(message);ref=f'{message["message_id"]}.0';group=message.get('media_group_id')
        with transaction() as db:
            self.chat.person(db,'ledger:write')
            if group and last_photo(db,self.chat.user_id,self.stamp-timedelta(minutes=PHOTO_MINUTES),group):return   # one question for an album
            keep(db,self.chat.user_id,ref,message.get('caption') or '',self.local,photo=file,group=group)
        alone='一次只能處理一張，其他的請分開傳。' if group else ''
        if words.wants_statement(message.get('caption')):
            if alone:self.chat.say(alone)
            return Statements(self.chat).start(ref)
        if words.wants_bill(message.get('caption')):return self.bill(file,ref)
        if words.wants_receipt(message.get('caption')):
            if alone:self.chat.say(alone)
            from ..scan.bot import Receipts
            return Receipts(self.chat).start(ref)
        self.chat.say('這張照片要做什麼？'+('\n'+alone if alone else ''),[[button('記一筆','ek:'+ref),button('設帳單提醒','rk:'+ref)],[button('匯入帳單明細','ik:'+ref),button('取消','rc:'+ref)]])

    def pointed(self,text):
        """這是帳單提醒: about the photo it answers, or the last one of the past minutes."""
        about=self.chat.message.get('reply_to_message') or {}
        if self.statement(about):return True
        if about.get('photo') or about.get('document'):self.bill(self.file(about),f'{about["message_id"]}.0');return True
        with transaction() as db:self.chat.person(db,'ledger:write');found=last_photo(db,self.chat.user_id,self.stamp-timedelta(minutes=PHOTO_MINUTES))
        if found:self.bill(*found);return True
        if words.is_reminder(text):self.chat.say('請先把帳單的照片傳給我。也可以直接用文字設定，'+EXAMPLE);return True
        return False

    def statement(self,about):
        """Whether these words answer a PDF: that is read in one way only."""
        from ..statements.bot import Statements,is_pdf
        if not is_pdf(about.get('document')):return False
        Statements(self.chat).received(about);return True

    def bill(self,file,ref,show=False):
        with transaction() as db:
            self.chat.person(db,'ledger:write')
            if not reader.available(db):raise Refused(reader.NO_MODEL)
            r=self.draft(db,ref,source='photo',kind='card')
            if not r:return
            text='讀取中…（第一張可能要一分鐘）';number=self.chat.show(text) if show else self.chat.say(text)
            r.detail={'file_id':file,'message':number,'reading':True};db.flush();enqueue(db,'reminder_read',{'reminder_id':r.id,'user_id':self.chat.user_id},queue='ledger',priority=1)

    # ---------- buttons ----------
    def press(self,kind,rest):
        if kind in ('rk','rc'):
            if kind=='rc':return self.chat.show('好，這張照片沒有使用。')
            with transaction() as db:self.chat.person(db,'ledger:write');file=kept(db,self.chat.user_id,rest,'photo')
            return self.bill(file,rest,show=True) if file else self.chat.show('這張照片已經過期，請重新傳一次。')
        if kind=='rl':
            with transaction() as db:self.chat.person(db,'ledger:read');answer=list_view(db,self.chat.user_id,self.stamp)
            return self.chat.show(*answer)
        first,_,more=rest.partition(':')
        try:rid=full(first)
        except ValueError:return
        with transaction() as db:
            self.chat.person(db,'ledger:write');r=own(db,self.chat.user_id,rid);act=getattr(self,'on_'+kind,None)
            if not act:return
            answer=act(db,r,more) if r else ('這個提醒已經不在了。',None)
            if answer:self.chat.show(*answer)

    def on_ro(self,db,r,_):return manage(db,r,self.stamp)
    def on_re(self,db,r,_):
        if r.status!='draft' and r.detail.get('missing'):r.detail={k:v for k,v in r.detail.items() if k not in ('missing','either','day')}   # back, without an answer
        return menu(db,r,self.stamp) if not r.detail.get('missing') else present(db,r,self.stamp)
    def on_rf(self,db,r,name):return question(db,r,name,self.stamp) if name in (*FIELDS,'days','repeat','account') else None

    def on_rv(self,db,r,more):
        name,_,value=more.partition(':')
        if name=='d':
            if not value.isdigit() or int(value)>words.MAX_DAYS:return None
            chosen=set(r.days_before)^{int(value)};r.days_before=sorted(chosen or {int(value)},reverse=True);self.save(db,r);return question(db,r,'days',self.stamp)
        if name=='r':
            wanted=next((k for k in words.REPEATS if k[0]==value),r.repeat)
            if r.follows_card and wanted!='monthly':raise Refused('這是信用卡帳戶每月的繳款提醒，不能改成其他頻率。')
            r.repeat=wanted
            if 'month' in r.detail.get('missing',[]) and r.repeat!='bimonthly':r.detail={**r.detail,'missing':['date' if m=='month' else m for m in r.detail['missing']]}
            if r.due_on:r.cycle_on=r.due_on;r.anchor_day=r.anchor_day or r.due_on.day
            self.save(db,r);return question(db,r,'repeat',self.stamp)
        if name=='t' and len(value)==4 and value.isdigit() and int(value[:2])<24 and int(value[2:])<60:r.remind_at=value[:2]+':'+value[2:];r.detail={k:v for k,v in r.detail.items() if k!='either'};return self.after(db,r,'time')
        if name=='m' and value.isdigit() and 1<=int(value)<=12 and r.repeat=='bimonthly' and r.detail.get('day'):
            day=r.detail['day'];self.begin(db,r,words.two_monthly(today(self.stamp),int(value),day),day);return self.after(db,r,'month')
        if name=='a':r.amount=None;return self.after(db,r,'amount')

    def save(self,db,r):
        if r.status=='draft':r.updated_at=self.stamp;db.flush()
        else:service.touch(db,r,self.stamp)

    def on_ra(self,db,r,more):
        r.account_id=service.check_account(db,r.user_id,full(more)).id if more!='-' else None
        if r.account_id:r.kind='card'
        return self.after(db,r,'account')

    def on_ry(self,db,r,_):
        if r.status!='draft':return manage(db,r,self.stamp)
        r.detail={**r.detail,'confirm':False};return present(db,r,self.stamp)

    def on_rn(self,db,r,_):
        if r.status!='draft':return manage(db,r,self.stamp)
        db.delete(r);return '已取消，沒有設定提醒。',None

    def on_rd(self,db,r,_):
        text=f'已刪除提醒：{service.title(r)}';db.delete(r);return text,None

    def on_rx(self,db,r,_):
        r.status='paused';service.touch(db,r,self.stamp);return f'已停止提醒：{service.title(r)}',[[button('重新開始','rg:'+short(r.id)),button('刪除','rd:'+short(r.id))]]

    def on_rg(self,db,r,_):
        service.resume(db,r,self.stamp);return created(db,r,self.stamp,'重新開始提醒')

    def day(self,more):return datetime.strptime(more[:6],'%y%m%d').date()

    def on_rp(self,db,r,more):
        due=self.day(more);event,new=service.pay(db,r,due,self.stamp,'telegram')
        if not event:return '這一期已經結束了。\n\n'+describe(db,r,self.stamp),[[button('修改','re:'+short(r.id))]]
        return self.paid(db,r,due,event)

    def paid(self,db,r,due,event,note=''):
        key=short(r.id);day=today(self.stamp);amount=f' {money(event.amount,r.currency)}' if event.amount else ''
        lines=[('已標記繳款：' if service.is_payment(r) else '已完成：')+f'{r.name}{amount}（{day_text(due,day)}）']+([f'下一次：{day_text(r.due_on,day)}'] if r.repeat!='none' and r.status=='active' else [])
        choices=[];recorded=event.transaction_id or event.detail.get('transactions')
        if not note and r.account_id and event.amount and not recorded:
            choices=[button(a.name[:20],f'rt:{key}:{due:%y%m%d}:{short(a.id)}') for a in service.payers(db,r)]
            if choices:lines+=['','要順便記一筆轉帳嗎？錢從哪個帳戶繳的？'];choices.append(button('不用記',f'rz:{key}:{due:%y%m%d}'))
        return '\n'.join(lines+([note] if note else [])),rows(choices,2)+[[button('復原',f'ru:{key}:{due:%y%m%d}')]]

    def on_rz(self,db,r,more):
        event=service.period(db,r,self.day(more));return self.paid(db,r,event.due_on,event,'沒有記帳。') if event else None

    def on_rt(self,db,r,more):
        due=self.day(more);event=service.period(db,r,due);account=full(more[7:])
        if event and (event.transaction_id or event.detail.get('transactions')):return self.paid(db,r,due,event,'這一期已經記過帳了。')   # a double tap
        tx,new=service.record_payment(db,r,due,account,self.stamp,source='telegram');name=db.get(LedgerAccount,account).name
        return self.paid(db,r,due,service.period(db,r,due),f'已記一筆轉帳：{name} → {db.get(LedgerAccount,r.account_id).name}' if new else '帳上已經有這筆轉帳，沒有再記。')

    def on_ru(self,db,r,more):
        due=self.day(more)
        if not service.unpay(db,r,due,self.stamp):return describe(db,r,self.stamp),buttons(r)
        r.detail={**r.detail,'by_hand':True};db.flush();return '已復原，還沒有繳。\n\n'+describe(db,r,self.stamp),buttons(r)

    def on_rs(self,db,r,more):
        if r.due_on!=self.day(more) or r.status!='active':return '這一期已經結束了。',None
        r.snoozed_to=today(self.stamp)+timedelta(days=1);service.touch(db,r,self.stamp);key=short(r.id)
        return f'{service.message(r,self.stamp)}\n\n好，{day_text(r.snoozed_to,today(self.stamp))} {r.remind_at} 再提醒你。',[[button(_done(r),f'rp:{key}:{_due(r)}'),button('修改','re:'+key)]]
