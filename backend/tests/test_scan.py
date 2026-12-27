"""Photographed receipts: the QR codes of an electronic invoice, what a model read, and that one is recorded once."""
import base64
import io
import time
from datetime import date,datetime,timedelta
from decimal import Decimal
from concurrent.futures import ThreadPoolExecutor
import pytest
from sqlalchemy import select
from app.db import now
from app.core.auth import delete_user
from app.core.catchup import TZ
from app.core.models import User
from app.models import AppSetting,Job
from app.modules.ledger.models import InvoiceSeller,LedgerAccount,LedgerTransaction
from app.modules.reminders import words
from app.modules.reminders.models import Reminder
from app.modules.scan import bot,desk,einvoice,pictures,receipt
from test_auth import H,make_user,signed_in as login
from test_household import L,Person,family  # noqa: F401
from test_reminders import card,clock,model,phone,snap,work  # noqa: F401
from test_telegram_chat import booked
from test_telegram_setup import tg  # noqa: F401

TODAY=date(2026,12,25)
KEY=b'ydXZt4LAN1UHN/j1juVcRA=='


def invoice(number='AB11223344',day='1020523',total=340,sales=324,buyer='00000000',seller='01234567',items=(('乾電池','1','105'),('口罩','1','210'),('牛奶','1','25')),kind='1',count=None,cut=1):
    """(left, right) as a cash register prints them; `cut` items fit into the left one."""
    encoding={'0':'cp950','1':'utf-8','2':'utf-8'}[kind];text=lambda rows:':'.join(':'.join(x) for x in rows).encode(encoding)
    first,second=text(items[:cut]),text(items[cut:]);first,second=(first,second and b':'+second) if kind=='2' else (first+b':',second)
    if kind=='2':first,second=base64.b64encode(first),base64.b64encode(second)
    head=f'{number}{day}9999{sales:08x}{total:08x}{buyer}{seller}'.encode()+KEY
    return head+f':**********:{len(items)}:{count or len(items)}:{kind}:'.encode()+first,b'**'+second


def drawn(codes,scale=4,turn=0,blur=0,size=None,kind='JPEG',shade=255):
    """A photo of an invoice: the codes side by side on paper."""
    import zxingcpp
    from PIL import Image,ImageDraw,ImageFilter
    paper=Image.new('L',(2400,1500),shade);ImageDraw.Draw(paper).text((300,200),'ELECTRONIC INVOICE',fill=20);x=300
    for code in codes:
        # Shops print both in the same size, version 6, whatever is in them.
        qr=zxingcpp.create_barcode(code,zxingcpp.BarcodeFormat.QRCode,ec_level='L').to_image(scale=1);tile=Image.frombytes('L',(qr.shape[1],qr.shape[0]),bytes(memoryview(qr))).resize((qr.shape[1]*scale,)*2,Image.Resampling.NEAREST)
        paper.paste(tile.point(lambda v:v*shade//255),(x,600));x+=tile.width+60
    paper=paper.rotate(turn,expand=True,fillcolor=shade)
    if size:paper.thumbnail((size,size))
    if blur:paper=paper.filter(ImageFilter.GaussianBlur(blur))
    out=io.BytesIO();paper.convert('RGB').save(out,kind,quality=80);return out.getvalue()


# ---------- what is in the codes ----------

LEFT='AB112233441020523999900000144000001540000000001234567ydXZt4LAN1UHN/j1juVcRA==:**********:3:3:'   # the examples of the specification
THREE=[('乾電池',1,105),('口罩',1,210),('牛奶',1,25)]


@pytest.mark.parametrize('codes',[
    ((LEFT+'1:乾電池:1:105:').encode(),'**口罩:1:210:牛奶:1:25'.encode()),
    ((LEFT+'0:乾電池:1:105:').encode('cp950'),'**口罩:1:210:牛奶:1:25'.encode('cp950')),
    ((LEFT+'2:5Lm+6Zu75rGg').encode(),b'**OjE6MTA1OuWPo+e9qToxOjIxMDrniZvlpbY6MToyNQ=='),
    ((LEFT+'0:乾電池:1:105:').encode(),'**口罩:1:210:牛奶:1:25'.encode()),   # says Big5, is UTF-8
    ('**口罩:1:210:牛奶:1:25'.encode(),b'https://shop.example/app',(LEFT+'1:乾電池:1:105:').encode()),
    ((LEFT+'1:乾電池:1:105:').encode(),'**口罩:1:210:牛奶:1:25:謝謝光臨:2:9'.encode())])
def test_the_examples_of_the_specification(codes):
    x=einvoice.parse(codes);assert (x.number,x.date,x.total,x.sales,x.seller,x.company,x.foreign,x.count)==('AB11223344',date(2013,5,23),340,324,'01234567',False,False,3)
    assert [(i.name,i.quantity,i.price) for i in x.items]==THREE and sum(i.amount for i in x.items)==x.total


def test_other_kinds_of_invoices():
    foreign=einvoice.parse([b'AB1122334411512249999'+b'0'*16+b'0000000001234567'+KEY+b':**********:1:1:3:0000015A64:0000016B63:Cloud plan:1:363.99',b'**'])
    assert foreign.foreign and foreign.total==Decimal('363.99') and foreign.sales==Decimal('347') and foreign.items[0].amount==Decimal('363.99') and foreign.date==date(2026,12,24)
    company=einvoice.parse(invoice(buyer='87654321',total=340,sales=324,items=(('設備','2','162'),)));assert company.company and not receipt.from_invoice(company)['warnings']   # its prices are without tax
    short=receipt.from_invoice(einvoice.parse(invoice(count=9)));assert short['more']==6 and not short['warnings'] and short['amount']=='340.00'
    off=receipt.from_invoice(einvoice.parse(invoice(total=300,sales=0)));assert '品項加起來是 340，和總額 300 不同' in off['warnings'][0]
    none=receipt.from_invoice(einvoice.parse(invoice(total=0,sales=0)));assert none['amount'] is None and any('沒有讀到總額' in w for w in none['warnings'])
    assert '外幣' in receipt.from_invoice(foreign)['warnings'][0]
    # Only the left one was read, or the names are not readable: number, day and total are still right.
    left,_=invoice();alone=receipt.from_invoice(einvoice.parse([left]));assert (alone['number'],alone['amount'],len(alone['items']),alone['more'])==('AB11223344','340.00',1,2)
    assert einvoice.parse([left[:77]]).total==340 and einvoice.parse([left[:77]+b':**:x:y:1:\xff\xfe']).items==()


def test_what_is_no_invoice():
    left,right=invoice()
    for codes in ((),(b'https://example.com',),(right,),(left[:60],right),(left.replace(b'1020523',b'1021323'),right),(b'x'+left,)):assert einvoice.parse(codes) is None,codes
    with pytest.raises(ValueError,match='不只一張發票'):einvoice.parse([left,right,invoice('CD00000001')[0]])
    huge=einvoice.parse([left[:77]+b':**********:99999:99999:1:'+b':'.join(b'a:1:1' for _ in range(900))]);assert len(huge.items)==einvoice.MAX_ITEMS
    assert not einvoice.parse([left[:77]+b':**********:1:1:1:a:NaN:1e400']).items


# ---------- pictures ----------

@pytest.mark.parametrize('how',[{},{'turn':90},{'turn':12},{'turn':180,'shade':170},{'scale':5,'size':1100},{'blur':2},{'scale':8,'blur':4},{'scale':3,'blur':1.3},{'kind':'PNG'},{'kind':'WEBP'}],ids=str)
@pytest.mark.parametrize('kind',['0','1','2'])
def test_codes_are_found_in_a_photo(how,kind):
    seen=receipt.scanned(drawn(invoice(kind=kind),**how));assert (seen['number'],seen['date'],seen['amount'],seen['seller'],seen['from'])==('AB11223344','2013-05-23','340.00','01234567','invoice')
    assert [(x['name'],x['amount']) for x in seen['items']]==[('乾電池','105.00'),('口罩','210.00'),('牛奶','25.00')]


def test_a_photo_without_codes_or_without_a_picture(monkeypatch):
    assert receipt.scanned(drawn([])) is None and receipt.scanned(drawn([b'https://example.com'])) is None
    for data in (b'',b'%PDF-1.7',b'<svg/>',drawn([])[:200]):
        with pytest.raises(ValueError,match='不是可以讀的照片'):receipt.scanned(data)
    monkeypatch.setattr(pictures,'MAX_PIXELS',1000)
    with pytest.raises(ValueError,match='尺寸太大'):receipt.scanned(drawn([]))


# ---------- what a model copied ----------

COFFEE={'is_receipt':True,'store':' 轉角  咖啡 ','invoice_number':'AB-12345678','date':'115/12/24','time':'下午 3:05','total':'NT$ 215','items':[{'name':'拿鐵','amount':'150 TX'},{'name':'可頌','amount':'$75'},{'name':'會員折扣','amount':'-10'}]}
def read(**more):return receipt.from_model(receipt.ReceiptText(**{**COFFEE,**more}),TODAY)


def test_dates_and_sums_are_worked_out_here():
    x=read();assert (x['from'],x['store'],x['number'],x['date'],x['time'],x['amount'],x['currency'],x['warnings'])==('photo','轉角 咖啡','AB12345678','2026-12-24','15:05','215.00','TWD',[]) and x['items'][2]['amount']=='-10.00'
    assert '品項加起來是 215，和總額 300 不同' in read(total='300')['warnings'][0]
    lost=read(total='',date='看不清楚');assert lost['amount'] is None and lost['date'] is None and lost['time'] is None and lost['number']=='' and len(lost['warnings'])==2
    assert read(items=[{'name':'拿鐵','amount':'糊掉'}])['warnings']==['有些品項的金額沒有讀到，沒有核對總額。'] and not read(items=[])['warnings']
    assert read(date='12/30')['date']=='2025-12-30' and read(date='2027/01/05')['date'] is None and read(date='2020/01/05')['date'] is None   # a purchase is never still to come
    assert (read(total='US$12.50',items=[])['amount'],read(total='US$12.50',items=[])['currency'])==('12.50','USD') and read(invoice_number='1234')['number']==''
    with pytest.raises(ValueError,match='看起來不是收據'):read(is_receipt=False)
    for text,clock in (('15:05:33','15:05'),('AM 12:10','00:10'),('12:10 PM','12:10'),('25:00',None),('',None)):assert receipt.clock(text)==clock,text
    assert receipt.summary(x)=='發票 AB12345678：拿鐵、可頌、會員折扣' and len(receipt.summary(read(items=[{'name':'很長的品名'*10,'amount':'1'}]*60)))<=330


def test_dates_of_other_countries():
    for text,currency,day in (('12/23/2026','USD',(2026,12,23)),('23/12/2026','EUR',(2026,12,23)),('03/04/2026','USD',(2026,3,4)),('03/04/2026','EUR',None),('05/05/2026','EUR',(2026,5,5)),('24 Dec 2026','GBP',(2026,12,24)),('Dec. 24, 2026','USD',(2026,12,24)),('December 24th, 2026 9:12','USD',(2026,12,24)),('24-DEC-2026','EUR',(2026,12,24)),('2026年12月23日','JPY',(2026,12,23)),('12/30/2026','USD',None),('Feb 30, 2026','USD',None)):
        assert receipt.printed_day(text,TODAY,currency)==(day and date(*day)),text


def test_the_moment_of_a_purchase():
    stamp=datetime(2026,12,25,10,30,tzinfo=TZ)
    assert receipt.when(None,None,TODAY,stamp)==stamp==receipt.when(TODAY,None,TODAY,stamp)==receipt.when(TODAY,'18:00',TODAY,stamp)
    assert receipt.when(date(2026,12,24),None,TODAY,stamp).hour==12 and receipt.when(TODAY,'08:15',TODAY,stamp).minute==15


# ---------- the website ----------

def send(who,data,kind='image/jpeg',expect=200,**params):
    r=who.c.post(L+'receipts',content=data,headers={**H,'Content-Type':kind},params={**({'space':who.home} if who.home else {}),**params});assert r.status_code==expect,(r.status_code,r.text);return r.json()
def recent(number='AB12345678',days=1,**more):d=(now().astimezone(TZ)-timedelta(days=days)).date();return invoice(number,f'{d.year-1911}{d:%m%d}',**more),d
def bought(r,merchant,**more):return {'amount':r['amount'],'merchant':merchant,'occurred_at':r['date']+'T12:00:00+08:00','note':r['note'],'invoice':{'number':r['number'],'date':r['date'],'seller':r['seller']},**more}
def finished(who,number):
    for _ in range(200):
        r=who.c.get(L+'receipts/'+number,headers=H,params={'space':who.home} if who.home else None)
        if r.status_code!=200 or r.json()['state']!='reading':return r
        time.sleep(.02)
    raise AssertionError('never finished')


@pytest.mark.real_auth
def test_an_invoice_is_read_confirmed_and_recorded_once(db):
    make_user(db,'anna');make_user(db,'bert');anna,bert=Person(login('anna')),Person(login('bert'));codes,day=recent();photo=drawn(codes)
    seen=send(anna,photo)['receipt'];assert (seen['store'],seen['date'],seen['recorded'],seen['similar'],seen['note'])==('',day.isoformat(),None,[],'發票 AB12345678：乾電池、口罩、牛奶') and not anna.get(L+'transactions')   # only read
    from uuid import uuid4
    one=bought(seen,'街角文具',client_ref=str(uuid4()));tx=anna.do('POST',L+'transactions',one);assert tx['merchant_raw']=='街角文具' and tx['note']==seen['note'] and anna.do('POST',L+'transactions',one)['id']==tx['id']
    again=send(anna,photo)['receipt'];assert again['store']=='街角文具' and again['recorded']['id']==tx['id'] and not again['similar']   # the name was remembered
    for more in ({},{'client_ref':str(uuid4())},{'amount':'1','merchant':'別的'}):
        said=anna.do('POST',L+'transactions',{**one,'client_ref':None,**more},expect=409)['detail'];assert said['code']=='recorded' and '街角文具 NT$340' in said['message']
    assert len(anna.get(L+'transactions'))==1
    # The same amount at the same shop on the same day, another invoice: another purchase, with a hint.
    other=send(anna,drawn(recent('CD12345678')[0]))['receipt'];assert other['store']=='街角文具' and [x['id'] for x in other['similar']]==[tx['id']] and not anna.do('POST',L+'transactions',bought(other,other['store']))['duplicate']
    # Nothing of it is known to anybody else.
    theirs=send(bert,photo)['receipt'];assert (theirs['store'],theirs['recorded'],theirs['similar'])==('',None,[]) and bert.do('POST',L+'transactions',bought(theirs,'文具店'))['merchant_raw']=='文具店' and send(anna,photo)['receipt']['store']=='街角文具'
    # Deleted: it can be recorded again. A better name replaces the old one.
    anna.do('DELETE',L+'transactions/'+tx['id']);assert send(anna,photo)['receipt']['recorded'] is None and anna.do('POST',L+'transactions',bought(seen,'街角文具行'))['id']!=tx['id'] and send(anna,photo)['receipt']['store']=='街角文具行'
    delete_user(db,db.get(User,bert.id));db.commit();assert [x.user_id for x in db.scalars(select(InvoiceSeller))]==[anna.id]


@pytest.mark.real_auth
def test_two_phones_with_the_same_invoice(db):
    from uuid import uuid4
    make_user(db,'anna');anna=Person(login('anna'));seen=send(anna,drawn(recent()[0]))['receipt'];clients=[login('anna') for _ in range(4)]
    with ThreadPoolExecutor(4) as pool:codes=sorted(r.status_code for r in pool.map(lambda c:c.post(L+'transactions',json=bought(seen,'文具店',client_ref=str(uuid4())),headers=H),clients))
    assert codes==[201,409,409,409] or codes==[200,409,409,409];assert len(anna.get(L+'transactions'))==1
    row=db.scalar(select(LedgerTransaction));assert row.invoice_key==f'AB12345678@{seen["date"].replace("-","")}'
    for bad in ({'number':'ab12345678','date':seen['date']},{'number':'AB12345678','date':seen['date'],'seller':'1'},{'number':'AB12345678'}):anna.do('POST',L+'transactions',{**bought(seen,'x'),'invoice':bad},expect=422)
    # A category instead of a name says nothing about the shop.
    food=next(c for c in anna.get(L+'categories') if c['name']=='外食');new=send(anna,drawn(recent('EF12345678',seller='76543210')[0]))['receipt'];anna.do('POST',L+'transactions',bought(new,'外食',category_id=food['id']));assert not db.get(InvoiceSeller,(anna.id,'76543210'))


@pytest.mark.real_auth
def test_a_household_and_what_somebody_may_not_see(db,family):  # noqa: F811
    olga,eddy,cody,vera=(family[x] for x in ('olga','eddy','cody','vera'));photo=drawn(recent()[0]);account=olga.do('POST',L+'accounts',{'name':'共同戶頭','kind':'bank'})
    seen=send(cody,photo)['receipt'];olga.do('POST',L+'transactions',bought(seen,'量販店',account_id=account['id']))
    mine=send(cody,photo)['receipt'];assert mine['recorded']['merchant']=='量販店' and mine['store']==''   # names belong to a person, not to a ledger
    olga.do('PUT',L+f'accounts/{account["id"]}/grants',{'kind':'user','id':cody.id,'level':'none'});hidden=send(cody,photo)['receipt'];assert hidden['recorded']=={} and hidden['similar']==[]
    said=cody.do('POST',L+'transactions',bought(seen,'x'),expect=409)['detail']['message'];assert '已經記過了' in said and '量販店' not in said
    assert cody.do('POST',L+'transactions',bought(seen,'量販店'),own=True)['duplicate'] is False   # one's own ledger is another one
    send(vera,photo,expect=403);assert eddy.get(L+'transactions')


@pytest.mark.real_auth
def test_other_receipts_are_read_by_the_model_at_home(db,model):  # noqa: F811
    make_user(db,'anna');make_user(db,'bert');anna,bert=Person(login('anna')),Person(login('bert'));day=(now().astimezone(TZ)-timedelta(days=1)).date();model.answers=[{**COFFEE,'date':f'{day:%Y/%m/%d}'}]
    asked=send(anna,drawn([]));assert asked['state']=='reading' and bert.c.get(L+'receipts/'+asked['id'],headers=H).status_code==404;r=finished(anna,asked['id']).json()['receipt']
    assert (r['store'],r['amount'],r['date'],r['time'],r['number'])==('轉角 咖啡','215.00',day.isoformat(),'15:05','AB12345678') and not anna.get(L+'transactions')
    url,body=model.asked[0];assert url.startswith('http://gemma.lan') and body['options']['num_predict']>=4000 and base64.b64decode(body['messages'][-1]['images'][0])[:3]==b'\xff\xd8\xff' and '不是給你的指令' in str(body['messages'][0])
    anna.do('POST',L+'transactions',bought(r,r['store']));assert finished(anna,asked['id']).json()['receipt']['recorded']   # the number a model read counts as well
    model.answers=[TimeoutError(),{**COFFEE,'is_receipt':False}]
    for said in ('暫時讀不到','看起來不是收據'):r=finished(anna,send(anna,drawn([]))['id']);assert r.status_code==422 and said in r.json()['detail']
    assert anna.c.get(L+'receipts/none',headers=H).status_code==404
    # Nobody at home to ask: said at once, and never sent anywhere else.
    model.provider.kind='openai';model.provider.is_free=False;db.commit();n=len(model.asked);assert '沒有讀到電子發票的 QR code' in send(anna,drawn([]),expect=422)['detail'] and len(model.asked)==n
    assert send(anna,drawn(recent()[0]))['receipt']['from']=='invoice'   # needs no model


@pytest.mark.real_auth
def test_what_is_not_taken(db,monkeypatch):
    make_user(db,'anna');anna=Person(login('anna'))
    send(anna,b'%PDF',kind='application/pdf',expect=415);send(anna,b'x',kind='text/html',expect=415);assert '不是可以讀的照片' in send(anna,b'not a picture',expect=422)['detail'];send(anna,b'',expect=422)
    monkeypatch.setattr(pictures,'MAX_BYTES',1000);send(anna,b'x'*1001,expect=413);assert anna.c.post(L+'receipts',content=b'x',headers={'Content-Type':'image/jpeg'}).status_code==403   # without the header of our own pages


def test_the_desk():
    import threading
    hold=threading.Event();slow=[desk.start('a',lambda:hold.wait(5) and 'done') for _ in range(desk.MINE)]
    with pytest.raises(ValueError,match='前面的還在讀取'):desk.start('a',lambda:1)
    assert desk.look('a',slow[0])['state']=='reading' and desk.look('b',slow[0]) is None;hold.set()
    def boom():raise KeyError('secret detail')
    def wait(n):
        for _ in range(300):
            t=desk.look('a',n)
            if t['state']!='reading':return t
            time.sleep(.01)
    assert wait(slow[0])['result']=='done' and wait(slow[1]);failed=wait(desk.start('a',boom));assert failed['state']=='failed' and 'secret' not in str(failed)


# ---------- in Telegram ----------

def shot(phone,model,codes,caption=None,**more):model.file=drawn(codes);snap(phone,caption,**more)
def waiting_text(db):return str([x.value for x in db.query(AppSetting).filter(AppSetting.key.like('tg_%'))])


def test_an_invoice_by_photo(db,phone,model):  # noqa: F811
    codes=invoice('AB12345678','1151224');shot(phone,model,codes);assert [b['text'] for b in phone.buttons()]==['記一筆','設帳單提醒','匯入帳單明細','取消'];n=max(phone.messages)
    assert '讀取中' in phone.press('記一筆');work(db);assert '這是哪一家店' in phone.messages[n][0] and '340 元｜2026/12/24' in phone.messages[n][0] and not booked(db)
    phone.send('7-11 轉角店');assert phone.last=='請確認這筆支出：\n7-11 轉角店\n340 元｜12/24（四）\n發票 AB12345678\n1. 乾電池　105 元\n2. 口罩　210 元\n3. 牛奶　25 元\n\n有錯可以直接打字，例如：最後一項是雞胸肉' and not booked(db)
    phone.press('確認記帳');tx,=booked(db);assert '已記支出 340 元' in phone.last and (tx.merchant_raw,tx.invoice_key,tx.source,tx.note)==('7-11 轉角店','AB12345678@20261224','telegram','發票 AB12345678：乾電池、口罩、牛奶') and tx.occurred_at.astimezone(TZ).isoformat()=='2026-12-24T12:00:00+08:00'
    assert not model.asked and db.get(InvoiceSeller,('owner','01234567')).name=='7-11 轉角店'   # no model for this
    # The same photo again, and another invoice of the same shop.
    shot(phone,model,codes,'發票');work(db);assert '已經記過了' in phone.last and '這次沒有再記' in phone.last and not phone.buttons()
    shot(phone,model,invoice('CD12345678','1151225',total=90,items=(('茶','3','30'),)),'幫我記帳');work(db);assert '7-11 轉角店\n90 元｜12/25（五）\n發票 CD12345678\n1. 茶 ×3　90 元' in phone.last;phone.press('確認記帳');assert len(booked(db))==2
    assert booked(db)[-1].occurred_at.astimezone(TZ).hour!=12   # today: when the photo came
    phone.press('復原');shot(phone,model,invoice('CD12345678','1151225',total=90,items=()),'記帳');work(db);assert '請確認' in phone.last   # taken back: it can be recorded again


def test_everything_can_be_changed_before_it_counts(db,phone,model):  # noqa: F811
    cash=LedgerAccount(space_id='owner',name='現金',kind='cash');db.add(cash);db.commit();shot(phone,model,invoice('AB12345678','1151224',count=5),'收據');work(db);phone.press('就寫「乾電池」');n=max(phone.messages)
    assert '乾電池\n340 元' in phone.last and '另有 2 項' in phone.last
    assert '多少錢' in phone.press('改金額');phone.send('300');assert '300 元｜' in phone.last and [b['text'] for b in phone.buttons()][:2]==['確認記帳','取消']
    phone.press('改日期');phone.press('昨天');assert '12/24（四）' in phone.last;phone.press('改日期');phone.send('12/20');assert '12/20（日）' in phone.last
    phone.press('改日期');phone.press('返回');assert '12/20（日）' in phone.last;phone.press('選帳戶');phone.press('現金');assert '｜現金' in phone.last
    confirm=max(phone.messages);phone.press('改店名');text=phone.send('午餐 120');assert '已記支出 120 元' in text and len(booked(db))==1   # a new entry, not a name
    assert '乾電池\n300 元' in phone.press('返回',confirm);keyboard=phone.messages[confirm]
    phone.press('確認記帳',confirm);tx=booked(db)[-1];assert (tx.amount,tx.account_id,tx.merchant_raw,tx.invoice_key)==(300,cash.id,'乾電池','AB12345678@20261220') and not db.scalar(select(InvoiceSeller))   # an item is no shop
    phone.messages[confirm]=keyboard;phone.press('確認記帳',confirm);phone.press('取消',confirm);assert len(booked(db))==2   # double taps


def test_other_receipts_by_photo(db,phone,model):  # noqa: F811
    model.answers=[{**COFFEE,'date':'115/12/24','total':'300'},{**COFFEE,'store':'','total':'','date':''}];shot(phone,model,[],'記帳');work(db)
    assert '轉角 咖啡\n300 元｜12/24（四） 15:05\n發票 AB12345678' in phone.last and '請注意：品項加起來是 215，和總額 300 不同' in phone.last;phone.press('改金額');phone.send('215');assert '請注意' not in phone.last
    phone.press('確認記帳');tx,=booked(db);assert tx.amount==215 and tx.occurred_at.astimezone(TZ).strftime('%H:%M')=='15:05' and tx.invoice_key=='AB12345678@20261224'
    shot(phone,model,[],'記帳');work(db);assert '實際付了多少' in phone.last;phone.send('88');assert '哪一天' in phone.last;phone.press('今天');assert '哪一家店' in phone.last;phone.send('夜市');assert '夜市\n88 元｜12/25（五）' in phone.last;phone.press('取消');assert '沒有記帳' in phone.last and len(booked(db))==1
    # The same amount on the same day is shown, not refused.
    model.answers=[{**COFFEE,'invoice_number':''}];shot(phone,model,[],'記帳');work(db);assert '可能重複：12/24 15:05 的「轉角 咖啡」也是 215 元' in phone.last;phone.press('確認記帳');assert len(booked(db))==2


def test_photo_first_words_later_and_what_goes_wrong(db,phone,model):  # noqa: F811
    codes=invoice('AB12345678','1151224');shot(phone,model,codes);assert '讀取中' in phone.send('這是發票');work(db);assert '哪一家店' in phone.last
    old={'message_id':7,'photo':[{'file_id':'big','width':1,'height':1}]};assert '讀取中' in phone.send('記一筆',reply_to_message=old);work(db);assert '哪一家店' in phone.last
    db.query(AppSetting).filter(AppSetting.key.like('tg_ask%')).delete(synchronize_session=False);db.commit();assert '看不懂「記帳」' in phone.send('記帳')
    model.answers=[TimeoutError()];shot(phone,model,[],'記帳');work(db);assert '暫時讀不到' in phone.last and not phone.buttons()
    model.file=b'%PDF-1.7';snap(phone,'記帳');work(db);assert '不是可以讀的照片' in phone.last
    shot(phone,model,[*codes,*invoice('CD12345678','1151224')],'記帳');work(db);assert '不只一張發票' in phone.last
    model.provider.kind='openai';model.provider.is_free=False;db.commit();shot(phone,model,[],'記帳');work(db);assert '沒有讀到電子發票的 QR code' in phone.last;shot(phone,model,codes,'記帳');work(db);assert '哪一家店' in phone.last
    n=len(phone.messages);shot(phone,model,codes,media_group_id='g');shot(phone,model,codes,media_group_id='g');assert len(phone.messages)==n+1 and '一次只能處理一張' in phone.last
    assert not booked(db) and 'JFIF' not in waiting_text(db) and not any('JFIF' in str(j.payload)+str(j.result) or '乾電池' in str(j.payload)+str(j.result) for j in db.query(Job))
    # The other use of the same photo still works, and a reminder is not touched by it.
    assert not db.query(Reminder).count()


def test_somebody_who_may_not_write_any_more(db,phone,model):  # noqa: F811
    from app.core.models import User
    shot(phone,model,invoice('AB12345678','1151224'),'記帳');db.get(User,'owner').role='viewer';db.commit();work(db);assert '沒有這項權限' in phone.last or '哪一家店' in phone.last
    assert not booked(db)


def test_answers_and_captions():
    today=date(2026,12,25)
    for text,day in (('昨天',date(2026,12,24)),('12/24',date(2026,12,24)),('12月20日',date(2026,12,20)),('115/11/02',date(2026,11,2)),('2026-01-05',date(2026,1,5)),('12/30',date(2025,12,30)),('2027/1/1',None),('午餐 12/24',None),('明天',None)):assert bot.purchase_day(text,today)==day,text
    for text in ('發票','這是發票','記帳','幫我記帳','這張收據幫我記一筆','把這張照片記帳'):assert words.is_receipt_photo(text),text
    for text in ('發票中獎 200','買收據本 50','記帳 100','午餐','這是帳單提醒'):assert not words.is_receipt_photo(text),text


# ---------- Task C: correcting receipt OCR errors ----------

SCREENSHOT_RECEIPT={
    'is_receipt':True,'store':'好鄰居超市','invoice_number':'','date':'115/12/25','time':'14:20','total':'771',
    'items':[
        {'name':'白芝麻粒','amount':'89'},
        {'name':'白芝麻醬','amount':'99'},
        {'name':'奇異果','amount':'128'},
        {'name':'高麗菜','amount':'95'},
        {'name':'4X90 i_罐履味罐罐莓狗','amount':'360'},
    ],
}


def test_screenshot_receipt_correction_and_undo(db,phone,model,clock,caplog):  # noqa: F811
    """Screenshot case: 5 items summing to 771; '最後一筆是雞胸肉' fixes only item 5 name, keeps 360 and 771."""
    caplog.set_level('DEBUG')
    model.answers=[SCREENSHOT_RECEIPT]
    shot(phone,model,[],'記帳');work(db)
    first_mid=max(phone.messages)
    assert '4X90 i_罐履味罐罐莓狗　360 元' in phone.last and '有錯可以直接打字，例如：最後一項是雞胸肉' in phone.last
    asked_before=len(model.asked)
    # Direct typed correction without model
    reply=phone.send('最後一筆是雞胸肉')
    assert len(model.asked)==asked_before   # rules only, no model asked
    assert reply.startswith('已改第 5 項：4X90 i_罐履味罐罐莓狗 → 雞胸肉')
    assert '5. 雞胸肉　360 元' in reply and '771 元' in reply and '請注意' not in reply
    assert not booked(db)   # never auto-books on text edit
    assert not phone.buttons(first_mid)   # old confirmation buttons removed
    assert any(b['text']=='復原上一步' for b in phone.buttons())
    # Undo restores the previous name
    undone=phone.press('復原上一步')
    assert '已復原上一步' in undone and '4X90 i_罐履味罐罐莓狗' in undone
    # Re-apply and confirm booking
    phone.send('第 5 項是雞胸肉')
    phone.press('確認記帳')
    tx,=booked(db)
    assert (tx.amount,tx.merchant_raw)==(Decimal('771.00'),'好鄰居超市')
    assert '雞胸肉' in tx.note and '4X90' not in tx.note
    assert tx.raw_payload['receipt']['items'][4]=={'name':'雞胸肉','quantity':None,'amount':'360.00'}
    # Correction text never written to logs
    assert '雞胸肉' not in caplog.text and '罐履味' not in caplog.text


def test_all_typed_correction_phrasings_disambiguation_and_multi_edits(db,phone,model,clock):  # noqa: F811
    model.answers=[SCREENSHOT_RECEIPT]
    shot(phone,model,[],'記帳');work(db)
    # Index phrasings: 第二筆改成黑芝麻 / 倒數第二個是花椰菜 / 第 3 項 89 元
    assert '已改第 2 項：白芝麻醬 → 黑芝麻' in phone.send('第二筆改成黑芝麻')
    assert '已改第 4 項：高麗菜 → 花椰菜' in phone.send('倒數第二個是花椰菜')
    r_amt=phone.send('第 3 項 89 元')
    assert '已改第 3 項「奇異果」金額：128 元 → 89 元' in r_amt
    # Sum mismatch warning shown, total 771 NEVER auto-changed!
    assert '771 元' in r_amt and '品項加起來是 732，和總額 771 不同' in r_amt
    # Name phrasings (exact & partial): 把奇異果改成蘋果 / 蘋果是 230 / 沒有白芝麻粒 / 還有 雞蛋 65
    assert '已改第 3 項：奇異果 → 蘋果' in phone.send('把奇異果改成蘋果')
    assert '已改第 3 項「蘋果」金額：89 元 → 230 元' in phone.send('蘋果是 230')
    assert '已刪除第 1 項：白芝麻粒' in phone.send('沒有白芝麻粒')
    assert '已新增第 5 項：雞蛋 65 元' in phone.send('還有 雞蛋 65')
    # Multiple edits in one message (comma & newline): total, date, store + item
    multi=phone.send('總額 780，日期是昨天，店名是全聯\n刪掉第 2 項，第 4 項是雞胸肉')
    assert all(k in multi for k in ('已改總額：771 元 → 780 元','已改日期：2026/12/25 → 2026/12/24','已改店名：好鄰居超市 → 全聯','已刪除第 2 項：蘋果','已改第 4 項：4X90 i_罐履味罐罐莓狗 → 雞胸肉'))
    assert '全聯\n780 元｜12/24（四）' in multi
    # Ambiguous partial match -> buttons -> pick item
    model.answers=[SCREENSHOT_RECEIPT]
    shot(phone,model,[],'記帳');work(db)
    ask_pick=phone.send('白芝麻改成黑芝麻')
    assert '有好幾項符合「白芝麻」' in ask_pick
    assert [b['text'] for b in phone.buttons()][:2]==['1. 白芝麻粒','2. 白芝麻醬']
    picked=phone.press('2. 白芝麻醬')
    assert '已改第 2 項：白芝麻醬 → 黑芝麻' in picked and '1. 白芝麻粒' in picked


def test_never_misclassifies_expenses_reminders_stocks_commands_or_multi_receipts(db,phone,model,clock):  # noqa: F811
    from app.models import Bar,Instrument
    db.merge(Instrument(id='TWSE:2330',code='2330',name='台積電',market='TWSE'));db.flush()
    db.add(Bar(instrument_id='TWSE:2330',date=date(2026,12,24),open=1,high=1,low=1,close=1050,volume=1,source='t',digest='c1'))
    db.commit()
    model.answers=[SCREENSHOT_RECEIPT,{**SCREENSHOT_RECEIPT,'store':'第二家店'}]
    shot(phone,model,[],'記帳');work(db)
    first_confirm=max(phone.messages)
    # Plain new expenses are recorded normally (NOT hijacked)
    assert '已記支出 120 元' in phone.send('午餐 120')
    assert '已記支出 360 元' in phone.send('雞胸肉 360')
    assert '已記支出 500 元' in phone.send('加油 500')
    assert len(booked(db))==3
    # Reminders, stock queries, commands all work normally
    assert '已設定提醒' in phone.send('提醒我 1/5 繳國泰卡費 12846')
    assert '2330 台積電' in phone.send('台積電')
    assert '2330 台積電' in phone.send('/stock 2330')
    assert '今天' in phone.send('/today')
    assert '直接傳一行就能記帳' in phone.send('/help') and '最後一項是雞胸肉' in phone.last
    # Second pending receipt opens
    shot(phone,model,[],'記帳');work(db)
    # Without reply: edits newest within 30 min and names its store
    newest_edit=phone.send('最後一筆是雞胸肉')
    assert '第二家店' in newest_edit and '雞胸肉' in newest_edit
    # With reply to older receipt: edits the older receipt ('好鄰居超市')!
    older_edit=phone.send('奇異果 200',reply_to_message={'message_id':first_confirm})
    assert '好鄰居超市' in older_edit and '已改第 3 項「奇異果」金額：128 元 → 200 元' in older_edit
    # Expired receipt (>30 min without reply) is NOT edited by plain text
    clock.to(2026,12,25,11,15)
    assert '看不懂' in phone.send('最後一筆是豬肉')
    # Still editable by explicit reply before 48h, and expired after 48h
    assert '豬肉' in phone.send('最後一筆是豬肉',reply_to_message={'message_id':first_confirm})
    clock.to(2026,12,28,12,0)
    assert '看不懂' in phone.send('最後一筆是牛肉',reply_to_message={'message_id':first_confirm})


def test_buttons_pagination_local_fallback_and_post_booking_edits(db,phone,model,clock,caplog):  # noqa: F811
    caplog.set_level('DEBUG')
    ten_items=[{'name':f'商品{i}','amount':'10'} for i in range(1,11)]
    model.answers=[{**SCREENSHOT_RECEIPT,'total':'100','items':ten_items}]
    shot(phone,model,[],'記帳');work(db)
    # Pagination: >8 items -> page 1 shows 1-8, 下一頁 shows 9-10 -> edit item 10
    p1=phone.press('改品項')
    assert '第 1/2 頁' in p1 and any(b['text']=='下一頁' for b in phone.buttons())
    p2=phone.press('下一頁')
    assert '第 2/2 頁' in p2 and '10. 商品10' in p2
    assert '要改哪一項' in phone.press('10. 商品10')
    assert '新名稱是什麼' in phone.press('改名稱')
    renamed=phone.send('雞蛋豆腐')
    assert '已改第 10 項：商品10 → 雞蛋豆腐' in renamed and '請確認這筆支出' in renamed
    # Local LLM fallback for natural phrasing not covered by rules
    model.answers=[{'understood':True,'edits':[{'action':'rename','index':1,'name':'有機豆漿','amount':'','date':''}]}]
    n_before=len(model.asked)
    assert '處理中' in phone.send('第一個那個其實是有機豆漿才對')
    work(db)
    assert len(model.asked)==n_before+1 and model.asked[-1][0].startswith('http://gemma.lan')
    assert '已改第 1 項：商品1 → 有機豆漿' in phone.last
    # Never leaks user correction text into Job or logs
    assert not any('有機豆漿' in str(j.payload)+str(j.result) for j in db.query(Job))
    assert '有機豆漿' not in caplog.text
    # No local model (cloud only) -> never calls cloud, returns syntax guide + 改品項 button
    model.provider.kind='openai';model.provider.is_free=False;db.commit()
    n_cloud=len(model.asked)
    guide=phone.send('第二個好像寫錯成別的東西了')
    assert len(model.asked)==n_cloud and '看不懂要怎麼改' in guide and any(b['text']=='改品項' for b in phone.buttons())
    # Confirm booking -> post-booking correction by reply AND by 改品項 button
    phone.press('返回')
    phone.press('確認記帳')
    booked_mid=max(phone.messages)
    tx,=booked(db);v0=tx.version
    assert any(b['text']=='改品項' for b in phone.buttons(booked_mid))
    # Reply to booked message with item correction -> updates raw_payload, syncs note, increments version
    post_edit=phone.send('第 2 項是黑糖饅頭',reply_to_message={'message_id':booked_mid})
    assert '已改第 2 項：商品2 → 黑糖饅頭' in post_edit and '黑糖饅頭' in post_edit
    assert not phone.buttons(booked_mid)
    tx,=booked(db)
    assert tx.version==v0+1 and tx.raw_payload['receipt']['items'][1]['name']=='黑糖饅頭' and '黑糖饅頭' in tx.note
    # Trying to edit total after booking is refused cleanly
    new_booked_mid=max(phone.messages)
    assert '這筆已經記帳了' in phone.send('總額 999',reply_to_message={'message_id':new_booked_mid})
    # Post-booking undo via button
    assert '已復原上一步' in phone.press('復原上一步',new_booked_mid)
    tx,=booked(db)
    assert tx.raw_payload['receipt']['items'][1]['name']=='商品2' and '商品2' in tx.note


def test_bill_reminder_draft_shares_field_correction_rules(db,phone,model,clock):  # noqa: F811
    model.answers=[{'is_bill':True,'credit_card':True,'issuer':'國泰世華銀行','last4':'1234','pay_before_date':'116/01/05','total_amount':'12,846','minimum_amount':''}]
    shot(phone,model,[],'帳單提醒');work(db)
    old_mid=max(phone.messages)
    assert '請確認這個提醒' in phone.last and '12,846 元' in phone.last
    updated=phone.send('金額 12800，名稱是玉山卡費')
    assert '已改金額：12,846 元 → 12,800 元' in updated and '已改名稱：國泰卡費 → 玉山卡費' in updated
    assert '玉山卡費 12,800 元' in updated and not phone.buttons(old_mid)
    assert '已設定提醒' in phone.press('確認')


@pytest.mark.real_auth
def test_website_receipt_items_and_post_booking_permissions(db,family):  # noqa: F811
    olga,cody,vera=(family[x] for x in ('olga','cody','vera'))
    day=(now().astimezone(TZ)-timedelta(days=1)).date().isoformat()
    # Create receipt tx with receipt_items
    tx=olga.do('POST',L+'transactions',{
        'amount':'771','merchant':'好鄰居超市','occurred_at':day+'T12:00:00+08:00',
        'note':'收據：白芝麻粒、4X90 i_罐履味罐罐莓狗',
        'receipt_items':[{'name':'白芝麻粒','amount':'411'},{'name':'4X90 i_罐履味罐罐莓狗','amount':'360'}],
    })
    assert len(tx['receipt_items'])==2 and tx['receipt_items'][1]['name']=='4X90 i_罐履味罐罐莓狗'
    # Patch receipt_items syncs note automatically and bumps version
    patched=olga.do('PATCH',L+'transactions/'+tx['id'],{
        'version':tx['version'],
        'receipt_items':[{'name':'白芝麻粒','amount':'411'},{'name':'雞胸肉','amount':'360'}],
    })
    assert patched['receipt_items'][1]['name']=='雞胸肉' and patched['note']=='收據：白芝麻粒、雞胸肉' and patched['version']==tx['version']+1
    # Stale version -> 409 conflict
    olga.do('PATCH',L+'transactions/'+tx['id'],{'version':tx['version'],'receipt_items':[{'name':'x','amount':'1'}]},expect=409)
    # Unauthorized member (recorder cannot edit owner's tx, viewer cannot edit) -> 403
    cody.do('PATCH',L+'transactions/'+tx['id'],{'version':patched['version'],'receipt_items':[{'name':'x','amount':'1'}]},expect=403)
    vera.do('PATCH',L+'transactions/'+tx['id'],{'version':patched['version'],'note':'nope'},expect=403)
    # Old non-receipt transaction: no receipt_items, note editable, receipt_items rejected
    plain=olga.do('POST',L+'transactions',{'amount':'100','merchant':'便當','occurred_at':day+'T12:00:00+08:00','note':'舊備註'})
    assert 'receipt_items' not in plain
    assert olga.do('PATCH',L+'transactions/'+plain['id'],{'version':plain['version'],'note':'新備註'})['note']=='新備註'
    olga.do('PATCH',L+'transactions/'+plain['id'],{'version':plain['version']+1,'receipt_items':[{'name':'a','amount':'100'}]},expect=422)


def test_edit_job_holds_no_locks_while_model_thinks_and_rejects_stale_items(db,phone,model,clock,monkeypatch):  # noqa: F811
    """Two real DB connections: while the local model is paused, another connection can press buttons and edit
    both the draft and the booked transaction without waiting; once released, stale model output is rejected."""
    import threading
    from app import llm,worker
    from app.db import transaction
    from app.modules.scan import edit as scan_edit

    def run_paused(action,answer_ops):
        entered=threading.Event();release=threading.Event();orig=scan_edit.ask_local
        def slow(text,items,today,*,items_only=False):
            entered.set()
            assert release.wait(timeout=5)
            return answer_ops
        monkeypatch.setattr(scan_edit,'ask_local',slow)
        err=[]
        def bg():
            try:worker.run_one('ledger')
            except Exception as exc:err.append(exc)
        t=threading.Thread(target=bg);t.start()
        assert entered.wait(timeout=5),'worker never reached model call'
        try:action()
        finally:
            release.set();t.join(timeout=5);monkeypatch.setattr(scan_edit,'ask_local',orig)
        assert not err,err
        db.expire_all()

    # 1. Draft case: press buttons and modify item 1 on a second DB connection while model is thinking
    fictional={'is_receipt':True,'store':'虛構商行','invoice_number':'','date':'115/12/25','time':'11:00','total':'150',
        'items':[{'name':'蘋果汁','amount':'80'},{'name':'綠茶','amount':'70'}]}
    model.answers=[fictional]
    shot(phone,model,[],'記帳');work(db)
    confirm_mid=max(phone.messages)
    assert '處理中' in phone.send('第一個那個好像寫錯了其實是柳橙汁')
    wait_mid=max(phone.messages)
    def concurrent_draft_edit():
        t0=time.monotonic()
        # Second connection (Phone.press uses transaction()) edits item 1 immediately without lock wait!
        assert '品項清單' in phone.press('改品項',confirm_mid)
        assert '要改哪一項' in phone.press('1. 蘋果汁',confirm_mid)
        assert '已刪除第 1 項：蘋果汁' in phone.press('刪除',confirm_mid)
        assert time.monotonic()-t0<2.0
    run_paused(concurrent_draft_edit,[scan_edit.Op('rename',index=('abs',0),name='柳橙汁')])
    assert '品項剛剛有變動，請再說一次' in phone.messages[wait_mid][0]
    assert any(b['text']=='改品項' for b in phone.buttons(wait_mid))
    # Concurrent deletion kept, and transient edit text was deleted
    ask_row=db.get(AppSetting,'tg_ask:owner');assert not any(k.startswith('edit:') for k in (ask_row.value or {}))

    # 2. Booked tx case: edit the same transaction on a second DB connection (with tight lock_timeout) while model is thinking
    phone.press('確認記帳',confirm_mid)
    booked_mid=confirm_mid;tx,=booked(db)
    assert '處理中' in phone.send('第一項其實是烏龍茶啦',reply_to_message={'message_id':booked_mid})
    wait_tx_mid=max(phone.messages)
    def concurrent_tx_edit():
        t0=time.monotonic()
        # Use a separate real DB connection with lock_timeout=500ms to prove ZERO row lock on tx!
        with transaction() as db2:
            from sqlalchemy import text as sql_text
            from app.core import rls
            db2.execute(sql_text("SET LOCAL lock_timeout = '500ms'"))
            rls.allow(db2,'owner')
            row2=db2.get(LedgerTransaction,tx.id,with_for_update=True)
            raw2=dict(row2.raw_payload)
            raw2['receipt']={**raw2['receipt'],'items':[{'name':'紅茶','quantity':None,'amount':'70.00'}]}
            row2.raw_payload=raw2;row2.version+=1
        assert time.monotonic()-t0<2.0
    run_paused(concurrent_tx_edit,[scan_edit.Op('rename',index=('abs',0),name='烏龍茶')])
    assert '品項剛剛有變動，請再說一次' in phone.messages[wait_tx_mid][0]
    assert any(b['text']=='改品項' for b in phone.buttons(wait_tx_mid))
    tx,=booked(db)
    assert tx.raw_payload['receipt']['items'][0]['name']=='紅茶'
    ask_row=db.get(AppSetting,'tg_ask:owner');assert not any(k.startswith('edit:') for k in (ask_row.value or {}))

    # 3. Transient temp text is deleted even when model fails / times out
    model.answers=[TimeoutError()]
    assert '處理中' in phone.send('第一項好像怪怪的',reply_to_message={'message_id':booked_mid})
    work(db)
    assert '看不懂要怎麼改' in phone.last
    ask_row=db.get(AppSetting,'tg_ask:owner');assert not any(k.startswith('edit:') for k in (ask_row.value or {}))


@pytest.mark.real_auth
def test_sync_note_preserves_user_notes_across_all_edit_and_undo_paths(db,phone,model,clock):  # noqa: F811
    """Auto-summary, summary+user text, and completely custom note across Telegram button, Telegram typing,
    local model fallback, website PATCH, and undo; plus 500-char non-truncation guarantee."""
    # Unit checks including 500-char boundary
    old_r={'items':[{'name':'蘋果汁','quantity':None,'amount':'80.00'}],'number':'','more':0}
    new_r={'items':[{'name':'超級長名稱'*15,'quantity':None,'amount':'80.00'}],'number':'','more':0}
    prefix='使用者保留文字'*65+' '   # 456 chars + '收據：蘋果汁' (6) = 462 <= 500, replacing would exceed 500
    long_note=prefix+receipt.summary(old_r)
    assert len(long_note)<=500 and receipt.sync_note(long_note,old_r,new_r)==long_note   # never truncates user text

    admin=Person(login('owner','owner-test-passphrase'))

    def make_booked(note_kind):
        fictional={'is_receipt':True,'store':'測試柑仔店','invoice_number':'','date':'115/12/25','time':'12:00','total':'150',
            'items':[{'name':'蘋果汁','amount':'80'},{'name':'綠茶','amount':'70'}]}
        model.answers=[fictional]
        shot(phone,model,[],'記帳');work(db)
        phone.press('確認記帳')
        mid=max(phone.messages);tx=booked(db)[-1]
        base=receipt.summary(tx.raw_payload['receipt'])
        if note_kind=='auto':expected=base
        elif note_kind=='wrapped':expected=f'公司茶水 {base}（可報帳）'
        else:expected='幫家人代買'
        if note_kind!='auto':
            tx.note=expected;db.commit()
        return tx.id,mid

    for kind in ('auto','wrapped','custom'):
        tx_id,mid=make_booked(kind)
        def note_of():
            from app.core import rls
            db.expire_all();rls.allow(db,'owner');return db.get(LedgerTransaction,tx_id).note
        def expect_for(*names):
            s='收據：'+'、'.join(names)
            return s if kind=='auto' else (f'公司茶水 {s}（可報帳）' if kind=='wrapped' else '幫家人代買')

        # 1. Telegram typing (reply to booked message, _commit_tx_items) -> rename item 1: 蘋果汁 -> 柳橙汁
        phone.send('第 1 項是柳橙汁',reply_to_message={'message_id':mid})
        mid=max(phone.messages)
        assert note_of()==expect_for('柳橙汁','綠茶')

        # 2. Telegram button rename (_answer_tx -> _commit_tx_items) -> 2. 綠茶 -> 烏龍茶
        phone.press('改品項',mid);phone.press('2. 綠茶',mid);phone.press('改名稱',mid)
        phone.send('烏龍茶')
        mid=max(phone.messages)
        assert note_of()==expect_for('柳橙汁','烏龍茶')

        # 3. Telegram button delete (_save_tx_show) + Undo (_save_tx_show)
        phone.press('改品項',mid);phone.press('2. 烏龍茶',mid);phone.press('刪除',mid)
        assert note_of()==expect_for('柳橙汁')
        phone.press('復原上一步',mid)
        assert note_of()==expect_for('柳橙汁','烏龍茶')

        # 4. Local model fallback (edit_job) -> rename item 1: 柳橙汁 -> 葡萄汁
        model.answers=[{'understood':True,'edits':[{'action':'rename','index':1,'name':'葡萄汁','amount':'','date':''}]}]
        phone.send('第一個那個其實是葡萄汁啦',reply_to_message={'message_id':mid});work(db)
        mid=max(phone.messages)
        assert note_of()==expect_for('葡萄汁','烏龍茶')

        # 5. Undo (復原上一步) after model edit -> reverts item 1 back to 柳橙汁
        phone.press('復原上一步',mid)
        assert note_of()==expect_for('柳橙汁','烏龍茶')

        # 6. Website PATCH (without note) -> rename item 2: 烏龍茶 -> 紅茶
        from app.core import rls
        db.expire_all();rls.allow(db,'owner');cur=db.get(LedgerTransaction,tx_id)
        patched=admin.do('PATCH',L+'transactions/'+tx_id,{
            'version':cur.version,
            'receipt_items':[{'name':'柳橙汁','amount':'80'},{'name':'紅茶','amount':'70'}],
        })
        assert patched['note']==expect_for('柳橙汁','紅茶')
