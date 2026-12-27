"""A photographed receipt in a person's own Telegram bot: read, shown, editable by typing or buttons, and recorded only after 確認記帳.

Until then it is a draft next to Telegram's number of the photo, among the questions that wait for an answer
(telegram_chat.keep), and forgotten with them after two days. The picture itself is never kept, and correction
content is never written to logs or sent to cloud models.
"""
import logging
import re
from datetime import date,datetime,timedelta
from decimal import Decimal
from sqlalchemy import select
from ...core import rls,spaces
from ...db import now,transaction
from ...models import AppSetting
from ...telegram_chat import (
    TZ,Chat,Refused,amount_text,button,clear_buttons,confirmation,edit,exact_instrument,
    full,keep,last_photo,put,rows,short,waiting,waiting_all,
)
from ...workflows import enqueue
from ..ledger import access,quick_entry
from ..ledger.models import LedgerAccount,LedgerTransaction
from ..reminders import reader,words
from ..reminders.bot import ANSWER_MINUTES,PHOTO_MINUTES,Flow,_key
from ..reminders.service import day_text
from . import edit as scan_edit,pictures,receipt

log=logging.getLogger(__name__)
READING='讀取中…（沒有 QR code 的收據可能要一分鐘）'
EXPIRED='這張照片已經過期，請重新傳一次。'
BROKEN='處理時發生問題，沒有記帳。請再傳一次，或直接輸入，例如：午餐 120'
LISTED=8
RECENT_MINUTES=30
TYPING_HINT='有錯可以直接打字，例如：最後一項是雞胸肉'
SYNTAX_GUIDE=(
    '看不懂要怎麼改。可以直接這樣打：\n'
    '・最後一項是雞胸肉\n'
    '・第 3 項 89 元\n'
    '・白芝麻粒改成黑芝麻粒\n'
    '・刪掉第 2 項\n'
    '・還有 雞蛋 65\n'
    '也可以按下面的「改品項」用按鈕修改。'
)
QUESTIONS={
    'amount':('金額','實際付了多少錢？\n例如：340、12.5 美元'),
    'date':('日期','是哪一天的消費？\n例如：昨天、12/24'),
    'store':('店名','這是哪一家店？\n之後同一家店的發票會自動帶入。'),
}


def purchase_day(text,today):
    """昨天, 12/24, 2026/12/24 or 115/12/24; nothing still to come."""
    text=quick_entry.clean(text);day=quick_entry.day_of(text,today)
    return day or (words.printed_date(text,today,back=receipt.MAX_AGE,ahead=timedelta()) if re.fullmatch(r'[\d/年月日號民國.\-]+',text) else None)


def _track_msg(r,mid):
    if not mid:return r
    mids=list(r.get('messages') or [])
    if r.get('message') and r['message'] not in mids:mids.append(r['message'])
    if mid not in mids:mids.append(mid)
    return {**r,'message':mid,'messages':mids[-5:],'updated':now().isoformat()}


def _item_line(idx,item,currency):
    qty=f' ×{item["quantity"]}' if item.get('quantity') not in (None,'1') else ''
    amt=f'　{amount_text(Decimal(item["amount"]),currency)}' if item.get('amount') is not None else ''
    return f'{idx+1}. {item["name"]}{qty}{amt}'


def _item_list_view(items,more,currency,prefix,target_id,page,has_undo,back_data):
    total=len(items);pages=max(1,(total+LISTED-1)//LISTED);page=max(0,min(page,pages-1))
    start=page*LISTED;chunk=items[start:start+LISTED]
    head=f'品項清單（共 {total} 項'+(f'，第 {page+1}/{pages} 頁' if pages>1 else '')+'）'
    lines=[head]
    if chunk:lines+=[_item_line(start+i,x,currency) for i,x in enumerate(chunk)]
    else:lines.append('目前沒有品項。')
    if more:lines.append(f'另有 {more} 項未列出。')
    lines+=['','點品項可改名稱、改金額或刪除：']
    kb=rows([button(f'{start+i+1}. {x["name"][:14]}',f'{prefix}o:{target_id}:{start+i}') for i,x in enumerate(chunk)],2)
    nav=[]
    if page>0:nav.append(button('上一頁',f'{prefix}p:{target_id}:{page-1}'))
    if page+1<pages:nav.append(button('下一頁',f'{prefix}p:{target_id}:{page+1}'))
    if nav:kb.append(nav)
    foot=[button('加一項',f'{prefix}f:{target_id}:add_item')]
    if has_undo:foot.append(button('復原上一步',f'{prefix}u:{target_id}'))
    foot.append(button('返回',back_data))
    kb.append(foot)
    return '\n'.join(lines),kb


def _item_detail_view(item,idx,currency,prefix,target_id):
    amt=amount_text(Decimal(item['amount']),currency) if item.get('amount') is not None else '未填金額'
    text=f'第 {idx+1} 項：{item["name"]}\n金額：{amt}\n\n要改哪一項？'
    kb=[
        [button('改名稱',f'{prefix}f:{target_id}:item_name:{idx}'),button('改金額',f'{prefix}f:{target_id}:item_amount:{idx}')],
        [button('刪除',f'{prefix}r:{target_id}:{idx}'),button('返回品項清單',f'{prefix}p:{target_id}:{idx//LISTED}')],
    ]
    return text,kb


def _disambiguate_view(items,ambiguous,prefix,target_id,back_data):
    lines=[f'有好幾項符合「{ambiguous["query"]}」，要改哪一項？']
    kb=rows([button(f'{i+1}. {items[i]["name"][:16]}',f'{prefix}c:{target_id}:{i}') for i in ambiguous['matches'][:10]],2)
    kb.append([button('返回',back_data)])
    return '\n'.join(lines),kb


def _receipt_payload(x):
    return {'items':[dict(i) for i in x['items']],'more':x['more'],'number':x['number'],'currency':x['currency'],'from':x['from']}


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
                if not show and had!='reading':
                    if had=='open':
                        r=dict(item['receipt']);text,kb=self.present(db,ref,r);mid=self.chat.say(text,kb);put(db,self.me,ref,receipt=_track_msg(r,mid))
                    else:self.chat.say('這張照片已經記過帳了。',None)
                return   # a double tap
            number=tell(READING);put(db,self.me,ref,receipt={'state':'reading','message':number,'messages':[number]})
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
    def present(self,db,ref,r,prefix=''):
        """The next open question, or everything to be confirmed."""
        space=self.chat.home(db);x=receipt.completed(db,space,r);had=x['recorded']
        if had is not None:
            put(db,self.me,ref,receipt={'state':'done'})
            return '這張發票已經記過了'+(f'：\n{had["merchant"]} {amount_text(Decimal(had["amount"]),had["currency"])}（{datetime.fromisoformat(had["at"]).astimezone(TZ):%m/%d}）' if had else '。')+'\n\n這次沒有再記。',None
        account=self.account(db,space,r);r['updated']=now().isoformat();put(db,self.me,ref,receipt=r)
        for field in ('amount','date','store'):
            if not x[field]:return self.question(db,ref,field,x)
        today=now().astimezone(TZ).date();day=date.fromisoformat(x['date'])
        lines=['請確認這筆支出：'+('' if space.personal else f'（記到「{space.name}」）'),x['store'],f'{amount_text(Decimal(x["amount"]),x["currency"])}｜{day_text(day,today)}'+(f' {x["time"]}' if x['time'] else '')+(f'｜{account.name}' if account else '')]
        if x['number']:lines.append(f'發票 {x["number"]}')
        lines+=[_item_line(i,it,x['currency']) for i,it in enumerate(x['items'][:LISTED])]
        left=max(0,len(x['items'])-LISTED)+x['more']
        if left:lines.append(f'・另有 {left} 項')
        if x['warnings']:lines+=['',*[f'請注意：{w}' for w in x['warnings']]]
        if x['similar']:lines+=['',*[f'可能重複：{datetime.fromisoformat(s["at"]).astimezone(TZ):%m/%d %H:%M} 的「{s["merchant"][:40]}」也是 {amount_text(Decimal(s["amount"]),s["currency"])}。' for s in x['similar'][:2]]]
        lines+=['',TYPING_HINT]
        body=('\n'.join(lines))
        if prefix:body=prefix+'\n\n'+body
        change=[button('改'+name,f'ef:{ref}:{field}') for field,(name,_) in QUESTIONS.items()]+[button('改品項',f'ep:{ref}:0')]
        extra=[]
        if self.accounts(db,space):extra.append(button('選帳戶' if not account else '改帳戶',f'ef:{ref}:account'))
        if r.get('undo'):extra.append(button('復原上一步',f'eu:{ref}'))
        return body,[[button('確認記帳','ey:'+ref),button('取消','en:'+ref)],change,*([extra] if extra else [])]

    def question(self,db,ref,field,x,idx=None):
        if field=='item_name':
            item=x['items'][idx];self.expect(db,ref,field,index=idx)
            return f'第 {idx+1} 項的新名稱是什麼？（原本：{item["name"]}）',[[button('返回',f'eo:{ref}:{idx}')]]
        if field=='item_amount':
            item=x['items'][idx];self.expect(db,ref,field,index=idx)
            return f'第 {idx+1} 項「{item["name"]}」的金額是多少？\n例如：89、-10',[[button('清除金額',f'em:{ref}:{idx}:-'),button('返回',f'eo:{ref}:{idx}')]]
        if field=='add_item':
            self.expect(db,ref,field)
            return '要加什麼品項？請輸入名稱和金額，例如：雞蛋 65（也可以只寫名稱）',[[button('返回',f'ep:{ref}:0')]]
        cancel=[button('取消','en:'+ref)] if any(not x[f] for f in ('amount','date','store')) else [button('返回','eb:'+ref)]
        if field=='account':return '從哪個帳戶付的？',rows([button(a.name[:30],f'ea:{ref}:{short(a.id)}') for a in self.accounts(db,self.chat.home(db))[:20]],2)+[[button('不指定',f'ea:{ref}:-'),*cancel]]
        self.expect(db,ref,field);known=[x['store'],amount_text(Decimal(x['amount']),x['currency']) if x['amount'] else '',x['date'] and x['date'].replace('-','/')]
        about='｜'.join(k for k in known if k)
        if field=='store' and not x['store']:about='\n'.join([about,*['・'+i['name'] for i in x['items'][:3]]])
        own=[button('今天',f'ed:{ref}:0'),button('昨天',f'ed:{ref}:1')] if field=='date' else [button(f'就寫「{x["items"][0]["name"][:20]}」','ei:'+ref)] if field=='store' and x['items'] and not x['store'] else []
        return (about+'\n\n' if about else '')+QUESTIONS[field][1],[*([own] if own else []),cancel]

    def tx_question(self,db,tx,field,idx=None):
        key=short(tx.id);items=(tx.raw_payload or {}).get('receipt',{}).get('items') or []
        if field=='item_name':
            item=items[idx];self.expect_tx(db,tx.id,field,index=idx)
            return f'第 {idx+1} 項的新名稱是什麼？（原本：{item["name"]}）',[[button('返回',f'eto:{key}:{idx}')]]
        if field=='item_amount':
            item=items[idx];self.expect_tx(db,tx.id,field,index=idx)
            return f'第 {idx+1} 項「{item["name"]}」的金額是多少？\n例如：89、-10',[[button('清除金額',f'etm:{key}:{idx}:-'),button('返回',f'eto:{key}:{idx}')]]
        if field=='add_item':
            self.expect_tx(db,tx.id,field)
            return '要加什麼品項？請輸入名稱和金額，例如：雞蛋 65（也可以只寫名稱）',[[button('返回',f'etp:{key}:0')]]
        return None

    def accounts(self,db,space):
        A=LedgerAccount;return list(db.scalars(select(A).where(A.space_id==space.space_id,A.archived.is_(False),A.id.not_in(access.view(db,space).limited)).order_by(A.name)))

    def account(self,db,space,r):
        """The chosen one, as long as it belongs to the ledger that entries go to."""
        found=next((a for a in self.accounts(db,space) if a.id==r.get('account')),None);r['account']=found and found.id;return found

    # ---------- answers ----------
    def expect(self,db,ref,field,index=None):
        value={'receipt':ref,'field':field,'at':now().isoformat(),**({'index':index} if index is not None else {})}
        row=db.get(AppSetting,_key(self.me))
        if row:row.value=value
        else:db.add(AppSetting(key=_key(self.me),value=value))
        db.flush()

    def expect_tx(self,db,tx_id,field,index=None):
        value={'tx':tx_id,'field':field,'at':now().isoformat(),**({'index':index} if index is not None else {})}
        row=db.get(AppSetting,_key(self.me))
        if row:row.value=value
        else:db.add(AppSetting(key=_key(self.me),value=value))
        db.flush()

    def settled(self,db,ref=None,tx_id=None):
        row=db.get(AppSetting,_key(self.me))
        if not row:return
        if (ref and row.value.get('receipt')==ref) or (tx_id and row.value.get('tx')==tx_id):db.delete(row);db.flush()

    def draft(self,db,ref,lock=True):
        r=(waiting(db,self.me,ref,lock=lock) or {}).get('receipt') or {};return dict(r) if r.get('state')=='open' else None

    def answer(self,db,row,text):
        """Whether the message was the answer to the single-field question in `row`."""
        if row.value.get('tx'):return self._answer_tx(db,row,text)
        ref,field=row.value['receipt'],row.value['field'];idx=row.value.get('index');r=self.draft(db,ref)
        if not r:return False
        if field in ('item_name','item_amount','add_item'):
            change=self._fill_item(r,field,idx,text)
            if not change:return False
            db.delete(row);db.flush();old_mid=r.get('message')
            clear_buttons(self.chat.token,self.chat.chat_id,old_mid)
            body,kb=self.present(db,ref,r,prefix=change);mid=self.chat.say(body,kb)
            put(db,self.me,ref,receipt=_track_msg(r,mid));return True
        had_all=all(r.get(f) for f in ('amount','date','store'))
        if had_all:scan_edit.push_undo(r)
        if not self.fill(r,field,text):
            if had_all:scan_edit.pop_undo(r)
            return False
        db.delete(row);db.flush();old_mid=r.get('message')
        if had_all:clear_buttons(self.chat.token,self.chat.chat_id,old_mid)
        body,kb=self.present(db,ref,r);mid=self.chat.say(body,kb)
        put(db,self.me,ref,receipt=_track_msg(r,mid));return True

    def _fill_item(self,r,field,idx,text):
        text=text.strip();items=list(r.get('items') or []);currency=r.get('currency') or 'TWD'
        if field=='item_name':
            if idx is None or idx>=len(items) or words.is_reminder(text):return None
            if re.search(r'\s[+$]?(?:NT\$)?\d[\d,.]*\s*(?:元|塊|圓)?$',text) and any(e.item for e in quick_entry.parse(text,now().astimezone(TZ).date())):return None
            scan_edit.push_undo(r);old=items[idx]['name'];items[idx]={**items[idx],'name':re.sub(r'\s+',' ',text)[:100]};r['items']=items
            return f'已改第 {idx+1} 項：{old} → {items[idx]["name"]}'
        if field=='item_amount':
            if idx is None or idx>=len(items):return None
            amt=scan_edit.signed_item_amount(text)
            if amt is None:return None
            scan_edit.push_undo(r);old=items[idx].get('amount');items[idx]={**items[idx],'amount':amt};r['items']=items
            return f'已改第 {idx+1} 項「{items[idx]["name"]}」金額：{scan_edit._money_show(old,currency)} → {scan_edit._money_show(amt,currency)}'
        if field=='add_item':
            if len(items)>=scan_edit.MAX_ITEMS or words.is_reminder(text):return None
            name,amt=scan_edit.split_name_amount(text)
            if not name:return None
            scan_edit.push_undo(r);items.append(receipt.told(name[:100],None,Decimal(amt) if amt is not None else None));r['items']=items
            amt_part=f' {scan_edit._money_show(amt,currency)}' if amt is not None else ''
            return f'已新增第 {len(items)} 項：{name[:100]}{amt_part}'
        return None

    def _answer_tx(self,db,row,text):
        tx_id,field,idx=row.value['tx'],row.value['field'],row.value.get('index')
        tx,space=self._load_tx(db,tx_id)
        if not tx:return False
        raw=dict(tx.raw_payload or {});rec=dict(raw.get('receipt') or {})
        tmp={'items':[dict(x) for x in rec.get('items') or []],'currency':tx.currency,'undo':list(raw.get('receipt_undo') or [])}
        change=self._fill_item(tmp,field,idx,text)
        if not change:return False
        db.delete(row);db.flush()
        self._commit_tx_items(db,space,tx,tmp['items'],tmp['undo'],change)
        return True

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

    # ---------- direct typed corrections ----------
    def _find_open_drafts(self,db):
        """[(ref, item, receipt_dict)] for open receipt drafts."""
        found=[]
        for ref,item in waiting_all(db,self.me).items():
            r=(item or {}).get('receipt')
            if isinstance(r,dict) and r.get('state')=='open':found.append((ref,item,dict(r)))
        return found

    def _find_booked_tx(self,db,reply_mid):
        if not reply_mid:return None,None
        self.chat.person(db,'ledger:write')
        T=LedgerTransaction
        rows_=list(db.scalars(select(T).where(T.source=='telegram').order_by(T.created_at.desc()).limit(100)))
        for tx in rows_:
            raw=tx.raw_payload or {}
            if not isinstance(raw.get('receipt'),dict):continue
            mids=raw.get('telegram_messages') or []
            if raw.get('telegram_message')==reply_mid or reply_mid in mids:
                return self._load_tx(db,tx.id)
        return None,None

    def _load_tx(self,db,tx_id,lock=True):
        self.chat.person(db,'ledger:write')
        tx=db.get(LedgerTransaction,tx_id,with_for_update=lock or None)
        space=spaces.resolve(db,self.chat.who,tx.space_id) if tx else None
        view=access.view(db,space) if space else None
        if not space or not access.visible_tx(view,tx):return None,None
        if not access.editable(space,view,tx):raise Refused('這筆不能由你修改。')
        if not isinstance((tx.raw_payload or {}).get('receipt'),dict):return None,None
        return tx,space

    def _commit_tx_items(self,db,space,tx,new_items,new_undo,change_text):
        raw=dict(tx.raw_payload or {});old_rec=raw['receipt'];rec={**old_rec,'items':new_items}
        old_mid=raw.get('telegram_message')
        tx.note=receipt.sync_note(tx.note,old_rec,rec);tx.version+=1;tx.updated_at=now()
        raw['receipt']=rec;raw['receipt_undo']=new_undo[-scan_edit.MAX_UNDO:];raw.pop('receipt_pick',None)
        tx.raw_payload=raw
        spaces.log(db,space.space_id,space.user_id,'tx_changed',f'{access.described(tx)}：改品項',tx.id,(tx.account_id,tx.counter_account_id))
        db.flush()
        body,kb=confirmation(db,tx,self.chat.who)
        clear_buttons(self.chat.token,self.chat.chat_id,old_mid)
        new_mid=self.chat.say(change_text+'\n\n'+body,kb)
        mids=list(raw.get('telegram_messages') or [])
        if old_mid and old_mid not in mids:mids.append(old_mid)
        if new_mid not in mids:mids.append(new_mid)
        tx.raw_payload={**raw,'telegram_message':new_mid,'telegram_messages':mids[-10:]}
        db.flush()

    def _apply_draft_ops(self,db,ref,r,ops,multiple=False):
        updated,changes,ambiguous,err=scan_edit.apply_ops(r,ops)
        if err:self.chat.say(err,[[button('改品項',f'ep:{ref}:0'),button('返回確認',f'eb:{ref}')]]);return True
        if ambiguous:
            put(db,self.me,ref,receipt={**r,'pick':ambiguous['op']})
            self.chat.say(*_disambiguate_view(r['items'],ambiguous,'e',ref,'eb:'+ref));return True
        scan_edit.push_undo(r)
        updated['undo']=r['undo'];updated.pop('pick',None)
        old_mid=r.get('message');clear_buttons(self.chat.token,self.chat.chat_id,old_mid)
        head=(f'（針對「{updated.get("store") or r.get("store") or "最新一張"}」收據）\n' if multiple else '')+'\n'.join(changes)
        body,kb=self.present(db,ref,updated,prefix=head)
        mid=self.chat.say(body,kb)
        put(db,self.me,ref,receipt=_track_msg(updated,mid))
        return True

    def _apply_tx_ops(self,db,space,tx,ops):
        raw=dict(tx.raw_payload or {});rec=dict(raw['receipt'])
        rec_view={**rec,'currency':tx.currency,'amount':receipt.plain(tx.amount),'store':tx.merchant_raw}
        updated,changes,ambiguous,err=scan_edit.apply_ops(rec_view,ops,items_only=True)
        key=short(tx.id)
        if err:self.chat.say(err,[[button('改品項',f'etp:{key}:0')]]);return True
        if ambiguous:
            tx.raw_payload={**raw,'receipt_pick':ambiguous['op']};db.flush()
            self.chat.say(*_disambiguate_view(rec['items'],ambiguous,'et',key,'v:'+key));return True
        undo=list(raw.get('receipt_undo') or []);undo.append({'items':[dict(x) for x in rec.get('items') or []]})
        self._commit_tx_items(db,space,tx,updated['items'],undo,'\n'.join(changes))
        return True

    def _fallback_local_or_hint(self,db,text,*,kind,target_id,old_mid,multiple=False):
        prefix='e' if kind=='draft' else 'et'
        back=('eb:'+target_id) if kind=='draft' else ('v:'+short(target_id))
        btn_id=target_id if kind=='draft' else short(target_id)
        if not reader.available(db):
            self.chat.say(SYNTAX_GUIDE,[[button('改品項',f'{prefix}p:{btn_id}:0'),button('返回',back)]])
            return True
        temp_ref=f'edit:{self.chat.message.get("message_id",0)}'
        keep(db,self.me,temp_ref,text[:300],self.chat.sent())
        mid=self.chat.say('處理中…')
        enqueue(db,'ledger_receipt_edit',{'user_id':self.me,'kind':kind,'target_id':target_id,'temp_ref':temp_ref,'message':mid,'old_message':old_mid,'multiple':multiple},queue='ledger',priority=1)
        return True

    def typed(self,text):
        """Direct typed correction for an open receipt draft or a replied booked receipt."""
        about=self.chat.message.get('reply_to_message') or {}
        reply_mid=about.get('message_id')
        today=now().astimezone(TZ).date()
        # 1. Explicit reply: check open receipt draft first, then booked receipt tx.
        if reply_mid:
            with transaction() as db:
                drafts=self._find_open_drafts(db)
                hit=next(((ref,it,r) for ref,it,r in drafts if r.get('message')==reply_mid or reply_mid in (r.get('messages') or [])),None)
                if hit:
                    self.chat.person(db,'ledger:write');ref,_,r=hit
                    if words.is_reminder(text):return False
                    ops=scan_edit.parse(text,r.get('items') or [],today,is_reply=True)
                    if ops:return self._apply_draft_ops(db,ref,r,ops,multiple=False)
                    return self._fallback_local_or_hint(db,text,kind='draft',target_id=ref,old_mid=r.get('message'))
                tx,space=self._find_booked_tx(db,reply_mid)
                if tx:
                    if words.is_reminder(text):return False
                    items=(tx.raw_payload or {}).get('receipt',{}).get('items') or []
                    ops=scan_edit.parse(text,items,today,is_reply=True)
                    if ops:return self._apply_tx_ops(db,space,tx,ops)
                    return self._fallback_local_or_hint(db,text,kind='tx',target_id=tx.id,old_mid=(tx.raw_payload or {}).get('telegram_message'))
            return False
        # 2. Non-reply: NEVER hijack reminders or exact stock queries.
        if words.is_reminder(text):return False
        with transaction() as db:
            if '\n' not in text and exact_instrument(db,text):return False
            cutoff=(now()-timedelta(minutes=RECENT_MINUTES)).isoformat()
            drafts=[(ref,it,r) for ref,it,r in self._find_open_drafts(db) if (r.get('updated') or it.get('at') or '')>=cutoff]
            if not drafts:return False
            drafts.sort(key=lambda x:(x[2].get('updated') or x[1].get('at') or '',x[2].get('message') or 0),reverse=True)
            ref,_,r=drafts[0];multiple=len(drafts)>1;items=r.get('items') or []
            ops=scan_edit.parse(text,items,today,is_reply=False)
            if ops:
                self.chat.person(db,'ledger:write')
                return self._apply_draft_ops(db,ref,r,ops,multiple=multiple)
            if scan_edit.looks_like_receipt_edit(text,items,today):
                self.chat.person(db,'ledger:write')
                return self._fallback_local_or_hint(db,text,kind='draft',target_id=ref,old_mid=r.get('message'),multiple=multiple)
        return False

    # ---------- buttons ----------
    def press(self,kind,rest):
        """ek read · ey record · en cancel · eb back · ef change · ed day · ea account · ei an item for a name
        ep/eo/er/em/eu/ec draft items · etp/eto/etf/etr/etm/etu/etc booked tx items"""
        if kind.startswith('et'):return self._press_tx(kind,rest)
        ref,_,more=rest.partition(':')
        if kind=='ek':return self.start(ref,show=True)
        with transaction() as db:
            self.chat.person(db,'ledger:write');item=waiting(db,self.me,ref);r=self.draft(db,ref)
            if not r:return self.chat.show(EXPIRED) if not item else None   # recorded or cancelled by an earlier tap
            if kind=='en':put(db,self.me,ref,receipt=None,photo=None);self.settled(db,ref=ref);return self.chat.show('已取消，沒有記帳。')
            if kind=='ep':
                page=int(more) if more.isdigit() else 0;self.settled(db,ref=ref)
                return self.chat.show(*_item_list_view(r.get('items') or [],r.get('more',0),r.get('currency') or 'TWD','e',ref,page,bool(r.get('undo')),'eb:'+ref))
            if kind=='eo':
                idx=int(more) if more.isdigit() else -1;items=r.get('items') or []
                if not 0<=idx<len(items):return self.chat.show(*_item_list_view(items,r.get('more',0),r.get('currency') or 'TWD','e',ref,0,bool(r.get('undo')),'eb:'+ref))
                self.settled(db,ref=ref)
                return self.chat.show(*_item_detail_view(items[idx],idx,r.get('currency') or 'TWD','e',ref))
            if kind=='er':
                idx=int(more) if more.isdigit() else -1;items=list(r.get('items') or [])
                if not 0<=idx<len(items):return self.chat.show(*self.present(db,ref,r))
                scan_edit.push_undo(r);old=items.pop(idx)['name'];r['items']=items;self.settled(db,ref=ref)
                body,kb=self.present(db,ref,r,prefix=f'已刪除第 {idx+1} 項：{old}')
                mid=self.chat.show(body,kb);put(db,self.me,ref,receipt=_track_msg(r,mid));return
            if kind=='em':
                i_s,_,val=more.partition(':');idx=int(i_s) if i_s.isdigit() else -1;items=list(r.get('items') or [])
                if val=='-' and 0<=idx<len(items):
                    scan_edit.push_undo(r);items[idx]={**items[idx],'amount':None};r['items']=items;self.settled(db,ref=ref)
                    body,kb=self.present(db,ref,r,prefix=f'已清除第 {idx+1} 項「{items[idx]["name"]}」的金額')
                    mid=self.chat.show(body,kb);put(db,self.me,ref,receipt=_track_msg(r,mid));return
                return
            if kind=='eu':
                self.settled(db,ref=ref)
                if not scan_edit.pop_undo(r):return self.chat.show(*self.present(db,ref,r))
                body,kb=self.present(db,ref,r,prefix='已復原上一步。')
                mid=self.chat.show(body,kb);put(db,self.me,ref,receipt=_track_msg(r,mid));return
            if kind=='ec':
                idx=int(more) if more.isdigit() else -1;pick=r.get('pick')
                if not pick or not 0<=idx<len(r.get('items') or []):return self.chat.show(*self.present(db,ref,r))
                op=scan_edit.Op(pick['kind'],index=('abs',idx),name=pick.get('name') or '',amount=pick.get('amount'))
                updated,changes,_,err=scan_edit.apply_ops(r,[op])
                if err:return self.chat.show(err,[[button('返回',f'eb:{ref}')]])
                scan_edit.push_undo(r);updated['undo']=r['undo'];updated.pop('pick',None)
                body,kb=self.present(db,ref,updated,prefix='\n'.join(changes))
                mid=self.chat.show(body,kb);put(db,self.me,ref,receipt=_track_msg(updated,mid));return
            if kind=='ef':
                field,_,sub=more.partition(':')
                if field in ('item_name','item_amount'):
                    idx=int(sub) if sub.isdigit() else -1
                    if not 0<=idx<len(r.get('items') or []):return
                    return self.chat.show(*self.question(db,ref,field,receipt.completed(db,self.chat.home(db),r),idx=idx))
                if field=='add_item':return self.chat.show(*self.question(db,ref,'add_item',receipt.completed(db,self.chat.home(db),r)))
                if field not in (*QUESTIONS,'account'):return
                return self.chat.show(*self.question(db,ref,field,receipt.completed(db,self.chat.home(db),r)))
            if kind=='ed' and more in ('0','1'):
                scan_edit.push_undo(r);r['date']=(now().astimezone(TZ).date()-timedelta(days=int(more))).isoformat();r['time']=None
            elif kind=='ei' and r['items']:
                r['store']=r['items'][0]['name'];r['unnamed']=True
            elif kind=='ea':
                scan_edit.push_undo(r);r['account']=full(more) if more!='-' else None
            elif kind not in ('eb','ey'):return
            self.settled(db,ref=ref)
            found=self.payload(db,r,item) if kind=='ey' else None
            if not found:
                body,kb=self.present(db,ref,r);mid=self.chat.show(body,kb);put(db,self.me,ref,receipt=_track_msg(r,mid));return
            payload,names,rec_meta=found;payload['client_id']=self.chat.client_id(ref)
        def recorded(db,tx):
            tx.raw_payload={**(tx.raw_payload or {}),'receipt':rec_meta}
            put(db,self.me,ref,receipt={'state':'done'})
            if not r.get('unnamed'):receipt.remember(db,self.me,*names)
        self.chat.record(payload,self.chat.show,repeat=True,after=recorded,same=lambda db,tx:self.present(db,ref,r))

    def _press_tx(self,kind,rest):
        key,_,more=rest.partition(':')
        try:tx_id=full(key)
        except ValueError:return
        with transaction() as db:
            tx,space=self._load_tx(db,tx_id)
            if not tx:return self.chat.show('這筆已經不在帳上了。',None)
            raw=dict(tx.raw_payload or {});rec=dict(raw['receipt']);items=list(rec.get('items') or [])
            if kind=='etp':
                page=int(more) if more.isdigit() else 0;self.settled(db,tx_id=tx.id)
                return self.chat.show(*_item_list_view(items,rec.get('more',0),tx.currency,'et',key,page,bool(raw.get('receipt_undo')),'v:'+key))
            if kind=='eto':
                idx=int(more) if more.isdigit() else -1;self.settled(db,tx_id=tx.id)
                if not 0<=idx<len(items):return self.chat.show(*_item_list_view(items,rec.get('more',0),tx.currency,'et',key,0,bool(raw.get('receipt_undo')),'v:'+key))
                return self.chat.show(*_item_detail_view(items[idx],idx,tx.currency,'et',key))
            if kind=='etf':
                field,_,sub=more.partition(':')
                if field in ('item_name','item_amount'):
                    idx=int(sub) if sub.isdigit() else -1
                    if not 0<=idx<len(items):return
                    return self.chat.show(*self.tx_question(db,tx,field,idx=idx))
                if field=='add_item':return self.chat.show(*self.tx_question(db,tx,'add_item'))
                return
            if kind=='etr':
                idx=int(more) if more.isdigit() else -1
                if not 0<=idx<len(items):return
                undo=list(raw.get('receipt_undo') or []);undo.append({'items':[dict(x) for x in items]})
                old=items.pop(idx)['name'];self.settled(db,tx_id=tx.id)
                self._save_tx_show(db,space,tx,items,undo,f'已刪除第 {idx+1} 項：{old}');return
            if kind=='etm':
                i_s,_,val=more.partition(':');idx=int(i_s) if i_s.isdigit() else -1
                if val=='-' and 0<=idx<len(items):
                    undo=list(raw.get('receipt_undo') or []);undo.append({'items':[dict(x) for x in items]})
                    items[idx]={**items[idx],'amount':None};self.settled(db,tx_id=tx.id)
                    self._save_tx_show(db,space,tx,items,undo,f'已清除第 {idx+1} 項「{items[idx]["name"]}」的金額');return
                return
            if kind=='etu':
                undo=list(raw.get('receipt_undo') or [])
                if not undo:return self.chat.show(*confirmation(db,tx,self.chat.who))
                prev=undo.pop()['items'];self.settled(db,tx_id=tx.id)
                self._save_tx_show(db,space,tx,prev,undo,'已復原上一步。');return
            if kind=='etc':
                idx=int(more) if more.isdigit() else -1;pick=raw.get('receipt_pick')
                if not pick or not 0<=idx<len(items):return self.chat.show(*confirmation(db,tx,self.chat.who))
                op=scan_edit.Op(pick['kind'],index=('abs',idx),name=pick.get('name') or '',amount=pick.get('amount'))
                rec_view={**rec,'currency':tx.currency,'amount':receipt.plain(tx.amount),'store':tx.merchant_raw}
                updated,changes,_,err=scan_edit.apply_ops(rec_view,[op],items_only=True)
                if err:return self.chat.show(err,[[button('返回','v:'+key)]])
                undo=list(raw.get('receipt_undo') or []);undo.append({'items':[dict(x) for x in items]})
                self._save_tx_show(db,space,tx,updated['items'],undo,'\n'.join(changes));return

    def _save_tx_show(self,db,space,tx,new_items,new_undo,change_text):
        raw=dict(tx.raw_payload or {});old_rec=raw['receipt'];rec={**old_rec,'items':new_items}
        tx.note=receipt.sync_note(tx.note,old_rec,rec);tx.version+=1;tx.updated_at=now()
        raw['receipt']=rec;raw['receipt_undo']=new_undo[-scan_edit.MAX_UNDO:];raw.pop('receipt_pick',None)
        tx.raw_payload=raw
        spaces.log(db,space.space_id,space.user_id,'tx_changed',f'{access.described(tx)}：改品項',tx.id,(tx.account_id,tx.counter_account_id))
        db.flush()
        body,kb=confirmation(db,tx,self.chat.who)
        self.chat.show(change_text+'\n\n'+body,kb)

    def payload(self,db,r,item):
        """What will be recorded, or None while something is open."""
        space=self.chat.home(db);x=receipt.completed(db,space,r)
        if x['recorded'] is not None or not all(x[f] for f in ('amount','date','store')):return None
        account=self.account(db,space,r);day=date.fromisoformat(x['date']);stamp=datetime.fromisoformat(item['sent']).astimezone(TZ)
        if day>stamp.date():stamp=now().astimezone(TZ)   # answered on another day than the photo was sent
        return {'amount':x['amount'],'currency':x['currency'],'merchant':x['store'],'direction':'expense','account_id':account and account.id,'note':x['note'],'occurred_at':receipt.when(day,x['time'],stamp.date(),stamp),
            'invoice_key':receipt.key(x['number'],day)},(x['seller'],x['store']),_receipt_payload(x)


# ---------- the background jobs ----------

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
            with db.begin_nested():
                chat.person(db,'ledger:write')
                draft=_track_msg({**seen,'state':'open'},p['message'])
                answer=Receipts(chat).present(db,ref,draft)
        except Refused as exc:answer=(str(exc),None);seen=None
        except Exception as exc:log.warning('Receipt not shown: %s',type(exc).__name__);answer=(BROKEN,None);seen=None
    if not seen:put(db,uid,ref,receipt=None)   # the photo can be sent, or 記一筆 be pressed, again
    edit(config['token'],config['chat_id'],p['message'],*answer);return {'status':'read' if seen else 'failed'}


def edit_job(db,p):
    """Job `ledger_receipt_edit`: local-only model fallback for unclear receipt corrections.
    Holds NO row locks while waiting on the model, re-reads and checks for concurrent item changes after it answers,
    and always deletes the transient user text. Never logs user text."""
    from ...core.models import User
    from ...telegram import configuration
    uid,kind,target_id,temp_ref=p['user_id'],p['kind'],p['target_id'],p['temp_ref']
    def drop_temp():
        row=db.get(AppSetting,'tg_ask:'+uid,with_for_update=True,populate_existing=True)
        if row and temp_ref in (row.value or {}):
            row.value={k:v for k,v in row.value.items() if k!=temp_ref};db.flush()
    dropped=False
    try:
        # Phase 1: unlocked reads only, so buttons/messages/web edits never block while the model thinks.
        rls.allow(db,uid);config=configuration(db,uid);user=db.get(User,uid)
        temp=waiting(db,uid,temp_ref,lock=False)
        text=(temp or {}).get('line') or ''
        if not text or not user or not user.active or not config['chat'] or not config['token']:return {'status':'not_needed'}
        chat=Chat(uid,config['token'],{'message':{'message_id':p['message'],'chat':{'id':config['chat_id']}}})
        prefix='e' if kind=='draft' else 'et'
        btn_id=target_id if kind=='draft' else short(target_id)
        back=('eb:'+target_id) if kind=='draft' else ('v:'+short(target_id))
        hint_kb=[[button('改品項',f'{prefix}p:{btn_id}:0'),button('返回',back)]]
        today=now().astimezone(TZ).date()
        try:
            chat.person(db,'ledger:write')
            if kind=='draft':
                r=Receipts(chat).draft(db,target_id,lock=False)
                if not r:edit(config['token'],config['chat_id'],p['message'],EXPIRED,None);return {'status':'expired'}
                seen_items=[dict(x) for x in r.get('items') or []]
            else:
                tx,_=Receipts(chat)._load_tx(db,target_id,lock=False)
                if not tx:edit(config['token'],config['chat_id'],p['message'],'這筆已經不在帳上了。',None);return {'status':'missing'}
                seen_items=[dict(x) for x in (tx.raw_payload or {}).get('receipt',{}).get('items') or []]
            has_model=reader.available(db)
            ops=scan_edit.ask_local(text,seen_items,today,items_only=(kind=='tx')) if has_model else None
        except Refused as exc:
            edit(config['token'],config['chat_id'],p['message'],str(exc),None);return {'status':'refused'}
        except Exception as exc:
            log.warning('Receipt edit not understood: %s',type(exc).__name__);ops=None
        if not ops:
            edit(config['token'],config['chat_id'],p['message'],SYNTAX_GUIDE,hint_kb);return {'status':'unclear'}
        # Phase 2: model finished; expire cached rows, acquire locks, re-read latest state, and verify items did not change.
        db.expire_all()
        try:chat.person(db,'ledger:write')
        except Refused as exc:edit(config['token'],config['chat_id'],p['message'],str(exc),None);return {'status':'refused'}
        if kind=='draft':
            r=Receipts(chat).draft(db,target_id,lock=True)
            if not r:edit(config['token'],config['chat_id'],p['message'],EXPIRED,None);return {'status':'expired'}
            if [dict(x) for x in r.get('items') or []]!=seen_items:
                edit(config['token'],config['chat_id'],p['message'],'品項剛剛有變動，請再說一次。',hint_kb);return {'status':'stale'}
            updated,changes,ambiguous,err=scan_edit.apply_ops(r,ops)
            if err:edit(config['token'],config['chat_id'],p['message'],err,hint_kb);return {'status':'invalid'}
            if ambiguous:
                put(db,uid,target_id,receipt={**r,'pick':ambiguous['op']})
                edit(config['token'],config['chat_id'],p['message'],*_disambiguate_view(r['items'],ambiguous,'e',target_id,back));return {'status':'ambiguous'}
            scan_edit.push_undo(r);updated['undo']=r['undo'];updated.pop('pick',None)
            clear_buttons(config['token'],config['chat_id'],p.get('old_message'))
            head=(f'（針對「{updated.get("store") or r.get("store") or "最新一張"}」收據）\n' if p.get('multiple') else '')+'\n'.join(changes)
            body,kb=Receipts(chat).present(db,target_id,updated,prefix=head)
            put(db,uid,target_id,receipt=_track_msg(updated,p['message']))
            edit(config['token'],config['chat_id'],p['message'],body,kb);return {'status':'edited'}
        try:tx,space=Receipts(chat)._load_tx(db,target_id,lock=True)
        except Refused as exc:edit(config['token'],config['chat_id'],p['message'],str(exc),None);return {'status':'refused'}
        if not tx:edit(config['token'],config['chat_id'],p['message'],'這筆已經不在帳上了。',None);return {'status':'missing'}
        raw=dict(tx.raw_payload or {});old_rec=dict(raw['receipt'])
        if [dict(x) for x in old_rec.get('items') or []]!=seen_items:
            edit(config['token'],config['chat_id'],p['message'],'品項剛剛有變動，請再說一次。',hint_kb);return {'status':'stale'}
        rec_view={**old_rec,'currency':tx.currency,'amount':receipt.plain(tx.amount),'store':tx.merchant_raw}
        updated,changes,ambiguous,err=scan_edit.apply_ops(rec_view,ops,items_only=True)
        if err:edit(config['token'],config['chat_id'],p['message'],err,hint_kb);return {'status':'invalid'}
        if ambiguous:
            tx.raw_payload={**raw,'receipt_pick':ambiguous['op']};db.flush()
            edit(config['token'],config['chat_id'],p['message'],*_disambiguate_view(old_rec['items'],ambiguous,'et',short(tx.id),back));return {'status':'ambiguous'}
        undo=list(raw.get('receipt_undo') or []);undo.append({'items':[dict(x) for x in old_rec.get('items') or []]})
        rec={**old_rec,'items':updated['items']}
        tx.note=receipt.sync_note(tx.note,old_rec,rec);tx.version+=1;tx.updated_at=now()
        mids=list(raw.get('telegram_messages') or [])
        if p.get('old_message') and p['old_message'] not in mids:mids.append(p['old_message'])
        if p['message'] not in mids:mids.append(p['message'])
        tx.raw_payload={**raw,'receipt':rec,'receipt_undo':undo[-scan_edit.MAX_UNDO:],'telegram_message':p['message'],'telegram_messages':mids[-10:]}
        spaces.log(db,space.space_id,space.user_id,'tx_changed',f'{access.described(tx)}：改品項',tx.id,(tx.account_id,tx.counter_account_id))
        db.flush()
        clear_buttons(config['token'],config['chat_id'],p.get('old_message'))
        body,kb=confirmation(db,tx,chat.who)
        edit(config['token'],config['chat_id'],p['message'],'\n'.join(changes)+'\n\n'+body,kb);return {'status':'edited'}
    except BaseException:
        db.rollback()
        drop_temp();db.commit();dropped=True
        raise
    finally:
        if not dropped:drop_temp()
