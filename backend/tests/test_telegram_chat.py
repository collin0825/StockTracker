"""Bookkeeping and look-ups in a person's own bot, against the fake Bot API of test_telegram_setup."""
from datetime import date,timedelta
from decimal import Decimal
import pytest
from sqlalchemy.exc import OperationalError
from app import telegram,telegram_chat as chat,telegram_listener as listener,telegram_setup as setup,worker
from app.core.auth import delete_user
from app.db import now
from app.models import AppSetting,Bar,Instrument,Job,Report,WatchItem
from app.modules.ledger.models import Category,LedgerAccount,LedgerTransaction,MerchantMemory
from app.modules.ledger.service import ingest
from app.telegram import TelegramError
from test_auth import H,make_user,signed_in as login
from test_telegram_alerts import bot
from test_telegram_setup import Telegram,tg  # noqa: F401

ME=42


class Phone:
    """What one person does in one bot, and what they see."""
    def __init__(self,monkeypatch,db,user_id='owner',me=ME,**settings):
        self.db=db;self.me=me;self.messages={};self.number=100;self.down=[];self.calls=[]
        self.token=bot(db,user_id,str(me),**settings);monkeypatch.setattr(chat,'call',self.call);self.receiver=listener.Receiver(self.token);self.receiver.people={str(me):user_id}
    def call(self,token,method,payload=None,photo=None,timeout=None):
        self.calls.append(method)
        if self.down:raise self.down.pop(0)
        if method=='sendMessage':self.number+=1;self.messages[self.number]=(payload['text'],payload.get('reply_markup'));self.to=payload['chat_id'];return {'message_id':self.number}
        if method=='editMessageText':self.messages[payload['message_id']]=(payload['text'],payload['reply_markup'])
        if method=='editMessageReplyMarkup':
            mid=payload['message_id']
            if mid in self.messages:self.messages[mid]=(self.messages[mid][0],payload.get('reply_markup'))
        return True
    def update(self,text,sender=None,kind='private',**extra):
        self.number+=1;who=sender or self.me
        return {'update_id':self.number,'message':{'message_id':self.number,'date':int(chat.now().timestamp()),'chat':{'id':who if kind=='private' else -5,'type':kind},'from':{'id':who},'text':text,**extra}}
    def send(self,text,**k):self.receiver.dispatch(self.update(text,**k));self.db.expire_all();return self.last
    @property
    def last(self):return self.messages[max(self.messages)][0] if self.messages else ''
    def buttons(self,number=None):return [b for row in (self.messages[number or max(self.messages)][1] or {}).get('inline_keyboard',[]) for b in row]
    def press(self,label,number=None,sender=None):
        number=number or max(self.messages);data=next(b['callback_data'] for b in self.buttons(number) if b['text'].startswith(label));assert len(data.encode())<=64
        who=sender or self.me;self.number+=1
        self.receiver.dispatch({'update_id':self.number,'callback_query':{'id':'1','from':{'id':who},'data':data,'message':{'message_id':number,'date':1,'chat':{'id':who,'type':'private'}}}});self.db.expire_all();return self.messages[number][0]


@pytest.fixture
def phone(db,tg,monkeypatch):return Phone(monkeypatch,db)  # noqa: F811


def booked(db,user_id='owner'):
    db.expire_all();return db.query(LedgerTransaction).filter_by(space_id=user_id).order_by(LedgerTransaction.created_at).all()
def category(db,name,user_id='owner'):return db.query(Category).filter_by(space_id=user_id,name=name).one()
def classify(db):
    while worker.run_one('ledger'):pass
    db.expire_all()


def test_record_choose_category_and_learn_it(db,phone):
    assert '已記支出 120 元\n午餐｜分類中…' in phone.send('午餐 120');tx,=booked(db)
    assert (tx.amount,tx.merchant_raw,tx.source,tx.status)==(Decimal('120.00'),'午餐','telegram','pending') and db.query(Job).filter_by(kind='ledger_classify').count()==1
    number=max(phone.messages);classify(db);assert '午餐｜還沒有分類' in phone.messages[number][0]  # the same message is completed
    assert '哪一類' in phone.press('選分類') and '餐飲／外食' in phone.press('外食',number);tx,=booked(db)
    assert tx.category_id==category(db,'外食').id and tx.classify_source=='user'
    assert '午餐｜餐飲／外食' in phone.send('午餐 95') and booked(db)[1].status=='classified'  # known now, at once
    assert '已復原' in phone.press('復原') and len(booked(db))==1 and not phone.buttons()


def test_nothing_is_recorded_twice(db,phone):
    update=phone.update('午餐 120');phone.receiver.dispatch(update);phone.receiver.dispatch(update);assert len(booked(db))==1 and len(phone.messages)==1
    # The reply was lost: the same update is read again, recorded once and answered.
    phone.down=[TelegramError('x',0)];update=phone.update('晚餐 300')
    with pytest.raises(TelegramError):phone.receiver.dispatch(update)
    phone.receiver.dispatch(update);assert [t.merchant_raw for t in booked(db)]==['午餐','晚餐'] and '晚餐' in phone.last
    # The same purchase typed twice is asked about; a double tap on the answer still records one.
    assert '剛剛已經記過' in phone.send('晚餐 300') and len(booked(db))==2
    number=max(phone.messages);data=phone.buttons()[0];phone.press('是另一筆',number);phone.messages[number]=(phone.messages[number][0],{'inline_keyboard':[[data]]});phone.press('是另一筆',number);assert len(booked(db))==3


def test_unclear_messages_are_asked_not_recorded(db,phone):
    db.merge(Instrument(id='TWSE:2330',code='2330',name='台積電',market='TWSE'));db.merge(Instrument(id='TWSE:5903',code='5903',name='全家',market='TPEX'))
    db.add_all([Bar(instrument_id='TWSE:2330',date=date(2026,12,23),open=1,high=1,low=1,close=1000,volume=1,source='t',digest='a'),Bar(instrument_id='TWSE:2330',date=date(2026,12,24),open=1,high=1,low=1,close=1050,volume=1,source='t',digest='b')]);db.commit()
    assert '要記帳，還是查股票' in phone.send('2330') and [b['text'] for b in phone.buttons()]==['記一筆 2,330 元','查 2330 台積電'] and not booked(db)
    phone.press('查 2330');assert '收盤價 1,050.00 元（+5.00%）' in phone.last and '不是即時報價' in phone.last
    assert '1,050.00' in phone.send('台積電') and '台積電 120' in phone.last and not booked(db)
    phone.send('台積電 1000');assert len(booked(db))==1  # nobody follows it: a name with an amount is a purchase
    db.add(WatchItem(user_id='owner',instrument_id='TWSE:2330'));db.commit()
    assert '還是查股票' in phone.send('台積電 900') and '還是查股票' not in phone.send('全家 45') and len(booked(db))==2
    assert '哪一個是金額' in phone.send('iPhone 15 30000');phone.press('30,000 元');assert booked(db)[-1].merchant_raw=='iPhone 15'
    assert '是什麼' in phone.send('77') and '哪一類' in phone.press('記一筆');tx=booked(db)[-1];assert (tx.amount,tx.merchant_norm,tx.status)==(77,'','needs_review')
    phone.press('外食');assert not db.query(MerchantMemory).filter(MerchantMemory.merchant_norm.in_(['','未填品項'])).count()
    count=len(booked(db));assert '不是花費' in phone.send('ATM 3000') and '看不懂' in phone.send('你好') and '只看得懂文字' in phone.send('',voice={}) and len(booked(db))==count


def test_accounts_dates_income_currency_and_several_lines(db,phone):
    db.add(LedgerAccount(space_id='owner',name='現金',kind='cash'));db.commit()
    phone.send('昨天 計程車 250 現金\n+50000 薪水\n拉麵 1200日圓');cab,pay,ramen=booked(db)
    assert cab.account_id and (now()-cab.occurred_at)>timedelta(hours=11) and (pay.direction,pay.amount)==('income',50000) and (ramen.currency,ramen.amount,ramen.amount_twd)==('JPY',1200,None)
    assert '現金' in phone.messages[min(phone.messages)][0] and '已記收入 50,000 元' in str(phone.messages) and 'JPY 1,200' in phone.last
    phone.send('紅包 600');phone.press('選分類');phone.press('改成收入');assert booked(db)[-1].direction=='income' and any(b['text']=='薪資' for b in phone.buttons())
    assert '一次最多' in phone.send('\n'.join(['a 1']*21)) and len(booked(db))==4


def test_apple_pay_already_has_it(db,phone):
    ingest(db,{'amount':'120','merchant':'全家便利商店'},space_id='owner',user_id='owner',enqueue_job=False);db.commit()
    assert '可能重複' in phone.send('午餐 120') and 'Apple Pay「全家便利商店」' in phone.last and '可能重複' not in phone.send('午餐 121')
    imported=booked(db)[0];phone.messages={1:('x',{'inline_keyboard':[[{'text':'復原','callback_data':'u:'+chat.short(imported.id)}]]})}
    assert '到網站處理' in phone.press('復原') and len(booked(db))==3  # only what was typed here can be taken back here


def test_only_the_connected_person_in_private(db,phone):
    assert not phone.send('午餐 120',sender=666) and not phone.send('午餐 120',kind='group') and not booked(db)
    phone.send('午餐 120');number=max(phone.messages);before=phone.messages[number]
    phone.press('復原',sender=666);assert phone.messages[number]==before and len(booked(db))==1
    other=make_user(db,'rita');ingest(db,{'amount':'50','merchant':'祕密'},space_id=other.id,user_id=other.id,enqueue_job=False);db.commit();theirs=booked(db,other.id)[0]
    for kind in 'cuvd':
        phone.messages[number]=('x',{'inline_keyboard':[[{'text':'go','callback_data':f'{kind}:{chat.short(theirs.id)}'}]]});assert '不在帳上' in phone.press('go',number)
    phone.messages[number]=('x',{'inline_keyboard':[[{'text':'go','callback_data':f's:{chat.short(booked(db)[0].id)}:{chat.short(category(db,"外食",other.id).id)}'}]]});phone.press('go',number)
    assert '找不到這個分類' in phone.last and len(booked(db,other.id))==1
    for data in ('','c:','c:!!','s:x:y','b:9:0','b:9:x','z:1'):  # made-up button data
        phone.messages[number]=('x',{'inline_keyboard':[[{'text':'go','callback_data':data}]]});phone.press('go',number)


def test_look_ups_and_hidden_balances(db,phone):
    assert '還沒有支出' in phone.send('/today') and '還沒有設定預算' in phone.send('預算') and '還沒有報告' in phone.send('/report') and '沒有這個指令' in phone.send('/drop')
    food=category(db,'外食');food.monthly_budget=1000;db.add(LedgerAccount(space_id='owner',name='活存',kind='bank',opening_balance=98765));db.add(Report(user_id='owner',title='盤後',content='大盤\n'*1200));db.commit()
    phone.send('午餐 1200');phone.press('選分類');assert '餐飲／外食本月 1,200／1,000 元，已超支' in phone.press('外食')
    assert '今天支出 1,200 元，共 1 筆' in phone.send('今天') and '餐飲 1,200 元' in phone.send('/month') and '超支 200 元' in phone.send('/budget') and '午餐 1,200 元｜餐飲／外食' in phone.send('/recent')
    count=len(phone.messages);phone.send('報告');assert len(phone.messages)==count+2
    assert '預設不在 Telegram 顯示' in phone.send('/assets') and '98,765' not in str(phone.messages)
    row=db.get(AppSetting,'telegram:owner');row.value={**row.value,'show_balances':True};db.commit();assert '活存 98,765 元' in phone.send('總資產')
    assert '午餐 120' in phone.send('/start') and '請加上股票代號' in phone.send('/stock') and '找不到商品' in phone.send('/stock zzz')


@pytest.mark.real_auth
def test_rights_are_checked_each_time(db,tg,monkeypatch):  # noqa: F811
    user=make_user(db,'sara');phone=Phone(monkeypatch,db,user.id,me=9);phone.send('午餐 120');assert len(booked(db,user.id))==1
    monkeypatch.setitem(chat.principal_for.__globals__['policy'].ROLE_SCOPES,'member',frozenset({'ledger:read'}))
    assert '沒有這項權限' in phone.send('午餐 130') and '今天支出 120' in phone.send('/today') and '沒有這項權限' in phone.send('/stock 2330')
    user=db.get(type(user),user.id);user.active=False;db.commit();assert '已停用' in phone.send('/today') and not telegram.chatters(db)
    phone.db.commit();delete_user(db,user);db.commit();assert not db.query(AppSetting).filter(AppSetting.key.like('tg\\_%')).count()


@pytest.mark.real_auth
def test_settings_page(db,tg,monkeypatch):  # noqa: F811
    user=make_user(db,'tina');bot(db,user.id,'9');tina=login('tina');view=tina.get('/api/v1/me/telegram').json();assert view['chat'] and not view['show_balances'] and not view['receiving']
    body={'enabled':True,'chat_id':'9','chat':False,'show_balances':True};view=tina.put('/api/v1/me/telegram',json=body,headers=H).json();assert not view['chat'] and view['show_balances'];db.expire_all();assert not telegram.chatters(db)
    body.pop('chat');assert not tina.put('/api/v1/me/telegram',json=body,headers=H).json()['chat']  # not sent = unchanged
    row=db.get(AppSetting,'telegram:'+user.id);row.value={**row.value,'chat':True,'chat_id':'-100'};db.commit();assert not telegram.chatters(db)  # groups only receive


def test_one_receiver_per_bot_and_chats_noted_for_the_settings_page(db,tg,monkeypatch):  # noqa: F811
    token=bot(db,'owner','42');tg.bots[token]={'id':int(token.split(':')[0]),'username':'MineBot'};monkeypatch.setattr(chat,'call',tg.call);monkeypatch.setattr(tg,'call',tg.call)
    db.add(AppSetting(key=setup.ALERTS,value={'encrypted_token':db.get(AppSetting,'telegram:owner').value['encrypted_token'],'username':'MineBot','bot_id':1,'people':{}}));db.commit()
    menus=[];monkeypatch.setattr(listener,'register_commands',menus.append);running={};launched=[]
    for _ in range(2):listener.supervise(running,launched.append)
    receiver,=launched;assert receiver.uses()==['alerts','user:owner'] and menus==[token] and set(receiver.wanted_updates())=={'message','callback_query','my_chat_member'};db.expire_all();assert listener.listening(db)=={'alerts':'','user:owner':''}
    db.delete(db.get(AppSetting,setup.ALERTS));db.commit();listener.supervise(running,launched.append);assert len(launched)==1 and receiver.uses()==['user:owner']
    receiver.dispatch({'update_id':1,'my_chat_member':{'chat':{'id':-7,'type':'group','title':'家庭群組'},'from':{'id':5}}});db.expire_all()
    found=telegram.discover_chats(db,'owner');assert [c['id'] for c in found['chats']]==['42','-7'] and not any(m=='getUpdates' for m,_ in tg.calls)


def test_a_message_survives_an_outage(db,phone,monkeypatch):
    update=phone.update('午餐 120');monkeypatch.setattr(listener,'call',lambda *a,**k:[update]);real=chat.transaction
    def broken():raise OperationalError('x',None,Exception())
    monkeypatch.setattr(chat,'transaction',broken)
    for _ in range(listener.TRIES+2):
        with pytest.raises(OperationalError):phone.receiver.step()
    assert phone.receiver.offset==0;monkeypatch.setattr(chat,'transaction',real);phone.receiver.step();assert len(booked(db))==1 and phone.receiver.offset==update['update_id']+1
    # Telegram itself unreachable: try a few times, then go on with the next message.
    phone.down=[TelegramError('x',0)]*listener.TRIES;update=phone.update('/today')
    for _ in range(listener.TRIES-1):
        with pytest.raises(TelegramError):phone.receiver.step()
    phone.receiver.step();assert phone.receiver.offset==update['update_id']+1
