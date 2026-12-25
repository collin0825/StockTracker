"""Card statements as PDF or photo: opened within limits, read by rules or a model, compared with their own sum, imported once."""
import ctypes
import io
import logging
import os
import subprocess
import time
from datetime import date,datetime
from decimal import Decimal
from types import SimpleNamespace
import pytest
from sqlalchemy import select,text
from app.core.catchup import TZ
from app.models import AppSetting
from app.modules.ledger.models import LedgerAccount,LedgerTransaction,StatementLine,StatementPassword
from app.modules.reminders import words
from app.modules.reminders.models import Reminder
from app.modules.scan import desk
from app.modules.statements import bot,filing,layout,pdf,reading,sheet
from app.modules.statements import router as statement_router
from pdfs import pdf as made
from test_auth import H,make_user,signed_in as login
from test_household import L,Person,family  # noqa: F401
from test_reminders import card,clock,model,phone,rows as reminders,snap,work  # noqa: F401
from test_telegram_chat import booked
from test_telegram_setup import tg  # noqa: F401

TODAY=date(2026,12,28)
ID='A123456789'
SPENT=(('12/02','統一超商－台北車站','150'),('12/05','全聯福利中心','2,360'),('12/09','臺灣高鐵','1,490'))


def table(head,lines,top,places):
    return [(x,top,h) for x,h in zip(places,head)]+[(x,top+16*(n+1),c) for n,line in enumerate(lines) for x,c in zip(places,line) if c]


def statement(spent=SPENT,new='4,000',total='4,000',due='116/01/05',closing='115/12/15',bank='國泰世華銀行信用卡帳單',number='5433-XXXX-XXXX-1234',**more):
    """A bill in the manner of the banks: the figures under their labels, the foreign amount in a column of its own."""
    top=[(40,50,bank,14),(40,75,'卡號 '+number)]+table(['帳單結帳日','繳款截止日','上期帳單總額','本期新增款項','本期應繳總額','本期最低應繳金額'],[[closing,due,'12,000',new,total,'1,000']],110,[40,120,200,300,390,470])
    lines=[('11/28','11/28','感謝您辦理本行自動轉帳繳款','-12,000')]+[(d,d,name,amount,'1234') for d,name,amount in spent]
    return made([top+table(['消費日','入帳日','消費明細','新臺幣金額','末四碼','外幣金額'],lines,170,[40,90,150,360,440,490])],**more)


# ---------- opening the file ----------

def test_a_password_and_a_page_stored_sideways():
    page=[(40,60,'Bill 帳單 115/01/05'),(300,60,'NT$ 1,234')]
    for turn in (0,90,180,270):
        (line,),=pdf.text(made([page],turn=turn))[0];assert [x[2] for x in line]==['Bill 帳單 115/01/05','NT$ 1,234'] and round(line[1][0]-line[0][0])==260
    locked=made([page]*3,password=ID)
    for tried in ((),('x',ID.lower())):
        with pytest.raises(pdf.Locked):pdf.text(locked,tried)
    pages,used=pdf.text(locked,['x',ID]);assert len(pages)==3 and used==1 and pdf.text(made([page]))[1]==-1
    first,=pdf.pictures(locked,[2],[ID]);assert first[:2]==b'\xff\xd8'


def test_what_is_not_opened(monkeypatch):
    for data,said in ((b'%PDF-1.7 nothing','打不開'),(b'PK\3\4','不是 PDF'),(b'%PDF-1.7'+bytes(pdf.MAX_BYTES),'10 MB'),(made([[]]*(pdf.MAX_PAGES+1)),'31 頁')):
        with pytest.raises(ValueError,match=said):pdf.text(data)
    monkeypatch.setattr(pdf,'SECONDS',.01)
    with pytest.raises(ValueError,match='太複雜'):pdf.text(made([[]]))


def test_the_process_that_opens_it_knows_and_leaves_nothing(monkeypatch,tmp_path):
    seen={};real=subprocess.run
    def run(command,**kw):seen.update(command=command,**kw);return real(command,**kw)
    monkeypatch.setattr(pdf.subprocess,'run',run);pdf.text(made([[(40,60,'x')]],password=ID),[ID])
    assert seen['env']=={} and ID not in str(seen['command']) and seen['timeout']==pdf.SECONDS
    # The same limits, tried out: no file grows, no memory without end, no core.
    code=f'import sys;sys.path.insert(0,{str(pdf.CHILD.parent)!r})\nimport pdf_child,resource;pdf_child.limits()\nprint(resource.getrlimit(resource.RLIMIT_CORE)[0])\ntry:bytearray(2_000_000_000)\nexcept MemoryError:print("memory")\nimport signal;signal.signal(signal.SIGXFSZ,signal.SIG_IGN)\ntry:open({str(tmp_path/"x")!r},"wb",0).write(b"secret")\nexcept OSError:print("disk")'
    assert real([pdf.sys.executable,'-c',code],capture_output=True,text=True,env={}).stdout.split()==['0','memory','disk'] and (tmp_path/'x').read_bytes()==b''


def child(code):
    """What a program of ours prints in a process like the one that opens a PDF."""
    done=subprocess.run([pdf.sys.executable,'-I','-c',f'import os,sys,socket,ctypes;sys.path.insert(0,{str(pdf.CHILD.parent)!r})\nimport pdf_child,_posixsubprocess\n'+code],input=b'',capture_output=True,env={},cwd='/',timeout=30);assert not done.returncode,done.stderr;return done.stdout.decode().split()


TRIED='''
parent=os.getppid()
def tried(name,what):
    try:what();print(name)
    except OSError as exc:print(name+":"+type(exc).__name__)
def traced():
    libc=ctypes.CDLL(None,use_errno=True)
    if libc.prctl(4,0,0,0,0)<0:raise OSError(ctypes.get_errno(),"")
{first}
tried("environ",lambda:open(f"/proc/{{parent}}/environ","rb").read(1))
tried("memory",lambda:open(f"/proc/{{parent}}/mem","rb"))
tried("file",lambda:open("/etc/passwd"))
tried("folder",lambda:os.listdir("/"))
tried("network",lambda:socket.socket())
tried("local",lambda:socket.socketpair())
tried("process",os.fork)
tried("program",lambda:os.execv(sys.executable,[sys.executable,"-c",""]))
tried("signal",lambda:os.kill(parent,0))
tried("settings",traced)
'''


def test_a_broken_parser_could_do_nothing_with_the_process():
    names=['environ','memory','file','folder','network','local','process','program','signal','settings']
    assert child(TRIED.format(first='pdf_child.limits();pdf_child.closed()'))==[n+':PermissionError' for n in names]
    # So before a byte of the file is looked at; and not at all when that cannot be done.
    asked="import io,json;sys.stdin=type('',(),{'buffer':io.BytesIO(json.dumps({'passwords':[],'render':None,'side':1,'pages':1}).encode()+b'\\n%PDF-')})\n"
    look='pdf_child.opened=lambda *a:open("/etc/passwd")\ntry:pdf_child.main()\nexcept PermissionError:print("refused")\n'
    assert child(asked+look)==['refused'] and child(asked+'pdf_child.ALLOWED={}\n'+look+'\nprint("not opened")')==['not','opened']


def test_a_computer_that_cannot_close_the_process_off(monkeypatch,caplog):
    monkeypatch.setattr(pdf.subprocess,'run',lambda *a,**k:type('',(),{'stdout':b'{"error":"open"}','returncode':0}))
    with pytest.raises(ValueError,match='沒辦法安全地開啟 PDF'):pdf.text(made([[]]))
    assert 'seccomp' in caplog.text


def test_others_cannot_read_the_environment_of_the_application(monkeypatch):
    """The second lock, without the first: what any other process of the same user sees."""
    from fastapi.testclient import TestClient
    from app import main,worker
    monkeypatch.setattr(main,'seed',lambda db:None);libc=ctypes.CDLL(None);look='try:open(f"/proc/{os.getppid()}/environ","rb").read();print("read")\nexcept PermissionError:print("refused")'
    try:
        libc.prctl(4,1,0,0,0);assert child(look)==['read']   # else this test proves nothing
        with TestClient(main.app):assert child(look)==['refused']
        libc.prctl(4,1,0,0,0);assert child(look)==['read']
        monkeypatch.setattr('sys.argv',['worker','--queue','data','--once']);monkeypatch.setattr(worker,'run_one',lambda queue:True);worker.main()
        assert child(look)==['refused']
    finally:libc.prctl(4,1,0,0,0)


# ---------- reading by rules ----------

def by_rules(data,today=TODAY):return reading.by_rules(pdf.text(data)[0],today)
def lines(x):return [(r['date'],r['description'],r['amount']) for r in x['rows']]


def test_a_statement_is_read_without_a_model():
    x=by_rules(statement());assert (x['bank'],x['last4'],x['card'],x['closing'],x['due'],x['total'],x['minimum'],x['new'],x['previous'])==('國泰',['1234'],True,'2026-12-15','2027-01-05','4000.00','1000.00','4000.00','12000.00')
    assert lines(x)==[('2026-11-28','感謝您辦理本行自動轉帳繳款','-12000.00'),('2026-12-02','統一超商-台北車站','150.00'),('2026-12-05','全聯福利中心','2360.00'),('2026-12-09','台灣高鐵','1490.00')] and x['check']['state']=='ok' and reading.finished(x)


def test_foreign_money_years_and_refunds():
    pages=[[(40,50,'中國信託銀行 信用卡帳單'),(40,70,'結帳日：2026/01/12'),(40,90,'繳款截止日 2026/01/28（三）'),(40,110,'本期新增金額'),(200,110,'NT$ 2,630'),(40,130,'本期應繳總額 新臺幣 2,630 元')],
        table(['消費日','入帳日','消費明細','消費地','幣別','外幣金額','折算日','新臺幣金額'],[['12/20','12/22','UNIQLO TOKYO','TOKYO','JPY','12,000.00','12/22','2,530'],['12/31','01/02','momo 分期 03/06','TAIPEI','TWD','','','400'],['01/03','01/04','退貨 IKEA','TAIPEI','TWD','','','300CR']],60,[40,90,140,250,310,350,430,490])]
    x=by_rules(made(pages));assert lines(x)==[('2025-12-20','UNIQLO TOKYO','2530.00'),('2025-12-31','momo 分期 03/06','400.00'),('2026-01-03','退貨 IKEA','-300.00')] and x['check']['state']=='ok' and x['due']=='2026-01-28'
    # 民國 years, no table head, no columns: every line is one string.
    x=by_rules(made([[(40,50,'台新銀行 信用卡'),(40,70,'本期應繳總額 1,999 元，請於繳款截止日前繳清'),(40,90,'繳款截止日 115/12/30'),(40,110,'本期新增消費 1,999 元')]+[(40,140+16*n,t) for n,t in enumerate(('115/11/25 115/11/27 路易莎 7-11門市旁 135','115/11/28 115/11/30 Google One 65','115/12/02 115/12/03 寶雅 POYA 1,799'))]]))
    assert [(d,a) for d,_,a in lines(x)]==[('2026-11-25','135.00'),('2026-11-28','65.00'),('2026-12-02','1799.00')] and x['rows'][0]['description']=='路易莎 7-11門市旁' and reading.finished(x)


def test_other_bills_have_no_lines():
    x=by_rules(made([[(40,50,'台灣電力公司 繳費通知單')]+table(['計費期間','繳費期限','應繳總金額'],[['115/10/12 至 115/12/10','116/01/08','2,346 元']],90,[40,240,400])]));assert not x['rows'] and not x['card'] and (x['due'],x['total'])==('2027-01-08','2346.00') and reading.finished(x)


def test_the_sum_is_checked():
    def check(new=None,extra=(),**facts):return layout.check([{'description':d,'amount':a} for d,a in (('店','100'),('餐廳','250.50'),('感謝您繳款','-900'),*extra)],{'new':new,**facts})
    assert check('350.50')['state']=='ok' and check('351')['state']=='ok' and check('400')['state']=='differs' and '差 49.50 元' in check('400')['text'] and check()['state']=='unknown'
    assert check('300.50',[('退款 書店','-50')])['state']=='ok' and check('350.50',[('退款 書店','-50')])['state']=='ok'   # some banks list refunds apart
    assert check(None,total='1350.50',previous='1900',paid='900')['state']=='ok' and '推算' in check(None,total='1350.50',previous='1900',paid='-900')['text']


def test_dates_without_a_year():
    end=date(2026,1,10);assert [layout.row_day(t,end) for t in ('12/27','01/05','1/12','114/12/27','2025/12/27','99/99')]==[date(2025,12,27),date(2026,1,5),date(2026,1,12),date(2025,12,27),date(2025,12,27),None]


# ---------- reading by a model ----------

PAGE={'is_bill':True,'credit_card':True,'issuer':'國泰世華銀行','last4':'1234','closing_date':'115/12/15','pay_before_date':'116/01/05','total_amount':'4,000','minimum_amount':'1,000','new_charges':'4,000','previous_amount':'12,000','paid_amount':'-12,000','rows':[{'date':d,'description':n,'amount':a} for d,n,a in (('11/28','感謝您辦理本行自動轉帳繳款','-12,000'),*SPENT)]}
def answer(**more):return reading.PageText(**{**PAGE,**more})


def test_what_a_model_read_is_worked_out_and_checked():
    x=reading.by_model([(answer(),None)],TODAY);assert x['check']['state']=='ok' and lines(x)[1]==('2026-12-02','統一超商－台北車站','150.00') and x['last4']==['1234'] and x['due']=='2027-01-05'
    swapped=reading.by_model([(answer(closing_date='116/01/05',pay_before_date='115/12/15'),None)],TODAY);assert (swapped['closing'],swapped['due'])==('2026-12-15','2027-01-05')   # a bill is never due before it is made
    odd=[{'date':'','description':'沒有日期','amount':'50'},{'date':'12/10','description':'糊掉的店','amount':'1?0'},{'date':'12/27','description':'上期帳單總額','amount':'12,000'},{'date':'12/11','description':'免年費','amount':'0'}]
    x=reading.by_model([(answer(rows=PAGE['rows']+odd),None)],TODAY);assert len(x['rows'])==4 and x['unclear']==['沒有日期 50','12/10 糊掉的店 1?0']
    # From the text of a PDF: an amount that stands nowhere in it was made up.
    said='\n'.join(' | '.join(r.values()) for r in PAGE['rows']);x=reading.by_model([(answer(rows=PAGE['rows']+[{'date':'12/12','description':'憑空','amount':'777'}]),said)],TODAY);assert len(x['rows'])==4
    assert reading.by_model([(answer(is_bill=False,rows=[]),None)],TODAY) is None


def test_two_readings():
    good,short=reading.by_model([(answer(),None)],TODAY),reading.by_model([(answer(rows=PAGE['rows'][:2],pay_before_date=''),None)],TODAY)
    assert reading.better(short,good)['check']['state']=='ok' and reading.better(good,short)['due']=='2027-01-05' and reading.better(short,None) is short
    blind=reading.by_model([(answer(new_charges='',previous_amount='',rows=PAGE['rows']),None)],TODAY);both=reading.better(blind,short);assert both['check']['state']=='ok' and len(both['rows'])==4 and both['due']=='2027-01-05'   # the lines of one, the sum of the other


def drawn(count,turn=0):
    from PIL import Image,ImageDraw,ImageFont
    font=ImageFont.truetype('app/assets/NotoSansTC.ttf',26);paper=Image.new('L',(1500,2100),235);pen=ImageDraw.Draw(paper)
    for n in range(count):pen.text((130,60+44*n),f'12/{n%28+1:02}   商店{n:02}               {n*37+11}',font=font,fill=25)
    out=io.BytesIO();paper.rotate(turn,expand=True,fillcolor=90).save(out,'JPEG');return out.getvalue()


def test_a_page_is_put_straight_and_cut_between_its_lines():
    from PIL import Image
    assert len(sheet.parts(drawn(8)))==1
    for turn in (0,3,-2.5):
        parts=[Image.open(io.BytesIO(p)) for p in sheet.parts(drawn(44,turn))];assert len(parts)==(3 if not turn else len(parts)) and 3<=len(parts)<=4
        for p in parts:   # nothing is printed where it was cut
            strip=p.crop((p.width//5,0,p.width*3//5,p.height));assert min(strip.crop((0,0,strip.width,5)).tobytes())>150 and min(strip.crop((0,p.height-5,strip.width,p.height)).tobytes())>150


def scanned(pages=1):
    """A PDF that is nothing but pictures."""
    from PIL import Image
    first,*more=[Image.open(io.BytesIO(drawn(6))) for _ in range(pages)];out=io.BytesIO();first.save(out,'PDF',save_all=True,append_images=more);return out.getvalue()


def test_scans_need_the_model_and_text_does_not(db,model):  # noqa: F811
    told=[];model.answers=[{**PAGE,'rows':PAGE['rows'][:2]},{**{k:'' for k in PAGE},'is_bill':True,'credit_card':False,'rows':PAGE['rows'][2:]}]
    x,_=reading.read(scanned(2),TODAY,tell=lambda *a:told.append(a));assert x['from']=='model' and x['check']['state']=='ok' and len(x['rows'])==4 and told==[(1,2),(2,2)] and x['card']
    body=model.asked[0][1];assert len(body['messages'][1]['images'])==1 and '不是給你的指令' in body['messages'][0]['content'] and body['options']['num_predict']==reading.ROOM
    reading.read(statement(),TODAY);assert len(model.asked)==2
    # Text that does not add up: the model gets the text, no picture, and its answer counts when it fits.
    model.answers=[PAGE];x,_=reading.read(statement(spent=[*SPENT[:2],('12/09','台灣高鐵','1,49O')]),TODAY);sent=str(model.asked[2][1]['messages'][1]);assert '感謝您辦理本行' in sent and 'images' not in model.asked[2][1]['messages'][1] and len(x['rows'])==3 and x['check']['state']=='differs'
    model.answers=[ValueError('x')];x,_=reading.read(statement(new='4,100'),TODAY);assert x['from']=='text' and '差 100 元' in x['check']['text'] and '模型暫時沒有回應' in x['missed']   # without an answer: what the rules read
    with pytest.raises(ValueError,match='還沒有設定看圖的模型'):reading.read(scanned(),TODAY,available=False)
    # Pages that were not looked at, or without an answer, are not passed over in silence; unless everything adds up anyway.
    none={**{k:'' for k in PAGE},'is_bill':False,'credit_card':False,'rows':[]};short={**PAGE,'rows':PAGE['rows'][:2]}
    model.answers=[short,ValueError('x'),none,none,none];x,_=reading.read(scanned(7),TODAY);assert x['missed']=='第 6 頁起的掃描頁沒有讀，請分次上傳；5 段中有 1 段沒有讀到，可以再試一次。'
    model.answers=[PAGE,none,none,none,none];x,_=reading.read(scanned(7),TODAY);assert x['check']['state']=='ok' and not x['missed']
    model.answers=[{**PAGE,'is_bill':False,'rows':[]}]
    with pytest.raises(ValueError,match='沒有讀到帳單的內容'):reading.read(scanned(),TODAY)
    model.answers=[{**PAGE,'is_bill':False,'rows':[]},PAGE];x,_=reading.read(made([[(40,60+20*n,'亂碼亂碼亂碼亂碼亂碼亂碼') for n in range(5)]]),TODAY);assert x['check']['state']=='ok' and 'images' in model.asked[-1][1]['messages'][1]   # text without meaning: what the page shows
    model.answers=[ValueError('x')]
    with pytest.raises(ValueError,match='模型暫時沒有回應'):reading.read(scanned(),TODAY)


# ---------- on the website ----------

def send(who,data,kind='application/pdf',expect=200):r=who.c.post(L+'statements',content=data,headers={**H,'Content-Type':kind},params={'space':who.home} if who.home else None);assert r.status_code==expect,(r.status_code,r.text);return r.json()
def result(who,number):
    for _ in range(400):
        r=who.c.get(L+'statements/'+number,headers=H,params={'space':who.home} if who.home else None)
        if r.status_code!=200 or r.json()['state']!='reading':return r
        time.sleep(.02)
    raise AssertionError('never finished')
def read(who,data,**more):return result(who,send(who,data,**more)['id']).json()
def confirm(x,**more):s=x['statement'];return {'account_id':x['account_id'],'filename':'帳單.pdf','rows':s['rows'],'statement':{k:s[k] for k in ('issuer','last4','closing','due','total','minimum','new','previous','paid')},**more}


@pytest.fixture
def then(monkeypatch,clock):  # noqa: F811
    for module in (statement_router,bot):monkeypatch.setattr(module,'now',lambda:clock.now)
    return clock


@pytest.mark.real_auth
def test_a_statement_is_shown_first_then_imported_once(db,then):
    make_user(db,'anna');anna=Person(login('anna'));cathay=anna.do('POST',L+'accounts',{'name':'國泰卡','kind':'credit_card'})['id'];anna.do('POST',L+'accounts',{'name':'中信卡','kind':'credit_card'})
    anna.do('POST',L+'transactions',{'amount':'150','merchant':'7-11 飲料','occurred_at':'2026-12-02T08:00:00+08:00','account_id':cathay})
    x=read(anna,statement());assert x['state']=='done' and x['account_id']==cathay and x['statement']['from']=='text'
    seen=anna.do('POST',L+'imports',confirm(x,preview=True));assert [(r['status'],r['known_as']) for r in seen['results']]==[('payment',None),('matched','7-11 飲料'),('created',None),('created',None)] and seen['check']['state']=='ok' and seen['reminder']=={'what':'create','text':'設定繳款提醒：01/05（二） 截止，應繳 4,000 元'.replace('01/05','2027/01/05')}
    assert len(booked(db,anna.id))==1 and not anna.get(L+'imports') and not db.scalars(select(Reminder)).all()   # nothing has happened
    done=anna.do('POST',L+'imports',confirm(x));assert (done['import']['matched'],done['import']['created'])==(1,3) and '已設定繳款提醒：國泰卡費 4,000 元' in done['reminder']['text']
    r,=reminders(db);assert (r.account_id,r.due_on,r.amount,r.source,r.detail['closing'])==(cathay,date(2027,1,5),4000,'statement','2026-12-15')
    again=anna.do('POST',L+'imports',confirm(x));assert {r['status'] for r in again['results']}=={'already_imported'} and len(booked(db,anna.id))==4 and len(reminders(db))==1
    # The same statement as a photo spells the shops a little differently: still the same lines. A CSV as well.
    other=confirm(x);other['rows']=[{**r,'description':r['description'].replace('-台北車站',' 台北').replace('台灣高鐵','臺灣高鐵 TW')} for r in other['rows']];assert {r['status'] for r in anna.do('POST',L+'imports',other)['results']}=={'already_imported'}
    csv=anna.do('POST',L+'imports',{'account_id':cathay,'csv_text':'消費日,說明,新臺幣金額\n2026/12/05,全聯福利中心,2360\n2026/12/05,全聯福利中心,2360\n2026/12/06,全聯福利中心,90\n'});assert [r['status'] for r in csv['results']]==['already_imported','created','created']


@pytest.mark.real_auth
def test_a_password_is_typed_kept_and_never_shown(db,then,caplog):
    caplog.set_level(logging.DEBUG);make_user(db,'anna');anna=Person(login('anna'));cathay=anna.do('POST',L+'accounts',{'name':'國泰卡','kind':'credit_card'})['id'];locked=statement(password=ID)
    first=send(anna,locked)['id'];assert result(anna,first).json()=={'state':'locked','wrong':False}
    wrong=anna.do('POST',L+f'statements/{first}/password',{'password':'nonsense'})['id'];assert result(anna,wrong).json()=={'state':'locked','wrong':True} and result(anna,first).status_code==404
    right=anna.do('POST',L+f'statements/{wrong}/password',{'password':ID})['id'];assert result(anna,right).json()['account_id']==cathay
    assert anna.do('PUT',L+f'accounts/{cathay}/statement-password',{'password':ID})=={'stored':True};assert [a['statement_password'] for a in anna.get(L+'accounts')]==[True]
    row=db.scalars(select(StatementPassword)).one();assert ID not in row.encrypted and read(anna,locked)['state']=='done'
    # Nowhere: not in what the API says, not in a log, not in the database.
    everything=str([anna.get(L+'accounts'),anna.get(L+'imports'),caplog.text,[[tuple(x) for x in db.execute(text(f'SELECT * FROM {t}'))] for t in ('jobs','app_settings','ledger.accounts','ledger.statement_passwords','core.space_events','llm_usage')]]);assert ID not in everything
    bank=anna.do('POST',L+'accounts',{'name':'薪轉','kind':'bank'})['id'];anna.do('PUT',L+f'accounts/{bank}/statement-password',{'password':'x'},expect=422);anna.do('POST',L+'imports',{'account_id':bank,'rows':[{'date':'2026-12-01','description':'x','amount':'5'}]},expect=422)
    row.encrypted='broken';db.commit();assert read(anna,locked)['state']=='locked'   # made with another key: asked for again
    anna.do('PUT',L+f'accounts/{cathay}/statement-password',{'password':''});assert [a['statement_password'] for a in anna.get(L+'accounts')]==[False,False] and not db.scalars(select(StatementPassword)).all()


@pytest.mark.real_auth
def test_who_may_and_what_is_not_taken(db,family,then):  # noqa: F811
    olga,eddy,cody,vera=(family[n] for n in ('olga','eddy','cody','vera'));shared=olga.do('POST',L+'accounts',{'name':'國泰卡','kind':'credit_card'})['id']
    x=read(eddy,statement());assert x['account_id']==shared;seen=eddy.do('POST',L+'imports',confirm(x,preview=True));assert seen['reminder'] is None   # reminders are personal
    eddy.do('POST',L+'imports',confirm(x));assert not reminders(db)
    for who in (cody,vera):send(who,statement(),expect=403);who.do('PUT',L+f'accounts/{shared}/statement-password',{'password':'x'},expect=403)
    assert all('statement_password' not in a for a in vera.get(L+'accounts'))
    number=send(eddy,statement())['id'];result(eddy,number);assert result(olga,number).status_code==404   # somebody else's reading
    send(eddy,b'x',kind='text/html',expect=415);send(eddy,b'',expect=422);send(eddy,b'%PDF-'+bytes(pdf.MAX_BYTES),expect=413);assert '打不開' in result(eddy,send(eddy,b'%PDF-1.7 x')['id']).json()['detail']
    make_user(db,'nina');nina=Person(login('nina'));nina.home=olga.home;send(nina,statement(),expect=404)
    eddy.do('POST',L+'imports',{'account_id':shared},expect=422);eddy.do('POST',L+'imports',{**confirm(x),'csv_text':'a'},expect=422)


def test_nothing_of_a_locked_file_stays(monkeypatch):
    monkeypatch.setattr(desk,'KEPT',.05);number=desk.start('a',lambda:{'locked':b'file'});time.sleep(.3);assert desk.look('a',number) is None
    monkeypatch.setattr(desk,'KEPT',60);number=desk.start('a',lambda:1);time.sleep(.1);assert desk.take('b',number) is None and desk.take('a',number)['result']==1 and desk.look('a',number) is None


# ---------- the reminder ----------

def test_the_reminder_of_the_card_follows(db,then):
    from app.core import spaces
    from app.modules.reminders import service
    cathay=card(db,due_day=5);mine=spaces.personal('owner');stamp=then.now;x=by_rules(statement());monthly=service.follow_card(db,cathay,True,stamp);assert monthly.amount is None
    assert filing.bill(db,mine,cathay,x,stamp)['what']=='update' and '已更新' in filing.remind(db,mine,cathay,x,stamp)[0];r,=reminders(db);assert (r.id,r.amount,r.due_on,r.repeat,r.detail['minimum'])==(monthly.id,4000,date(2027,1,5),'monthly','1000.00')
    # The payment of the bill before, a few days late but before this one was made, does not pay this one.
    late=LedgerTransaction(space_id='owner',counter_account_id=cathay.id,occurred_at=datetime(2026,12,14,9,tzinfo=TZ),amount=12000,direction='transfer',merchant_raw='繳款',created_by='owner');db.add(late);db.commit()
    filing.paid(db,mine,stamp);assert reminders(db)[0].due_on==date(2027,1,5);late.occurred_at=datetime(2026,12,16,9,tzinfo=TZ);db.commit();filing.paid(db,mine,stamp);db.commit();r,=reminders(db);assert r.due_on==date(2027,2,5) and 'closing' not in r.detail
    old={**x,'due':'2026-12-05'};assert filing.bill(db,mine,cathay,old,stamp)['what'] is None and '已經過了' in filing.remind(db,mine,cathay,old,stamp)[0]
    nothing={**x,'due':'2027-02-05','total':'0.00','closing':'2027-01-15'};assert filing.bill(db,mine,cathay,nothing,stamp)['what']=='clear' and '不用繳款' in filing.remind(db,mine,cathay,nothing,stamp)[0] and reminders(db)[0].due_on==date(2027,3,5)
    assert filing.bill(db,mine,None,x,stamp) is None and filing.bill(db,mine,cathay,{**x,'due':None},stamp) is None


def test_which_card():
    card=lambda i,name,*aliases:SimpleNamespace(id=i,name=name,card_aliases=list(aliases));a,b,c=card('a','國泰 CUBE 1234'),card('b','國泰世界卡','Cathay 8888'),card('c','玉山卡');x=lambda issuer='',*last:{'issuer':issuer,'last4':list(last)}
    assert filing.card_of([a,b,c],x('國泰世華','1234')) is a and filing.card_of([a,b,c],x('國泰世華','0000','8888')) is b and filing.card_of([a,b,c],x('玉山銀行')) is c
    assert filing.card_of([a,b,c],x('國泰世華')) is None and filing.card_of([a,b,c],x('國泰世華'),'b') is b and filing.card_of([a,b],x('國泰世華','1234','8888')) is None


# ---------- in Telegram ----------

def pdf_sent(phone,model,data,name='12月帳單.pdf',**more):model.file=data;return phone.send(None,document={'file_id':'pdf1','mime_type':'application/pdf','file_name':name,'file_size':len(data)},**more)  # noqa: F811


def test_a_pdf_in_the_chat(db,phone,model,then):  # noqa: F811
    cathay=card(db);phone.send('午餐 150');lunch=booked(db)[-1];lunch.occurred_at=datetime(2026,12,2,12,tzinfo=TZ);lunch.merchant_raw='飲料';db.commit()
    assert '讀取帳單中' in pdf_sent(phone,model,statement());number=max(phone.messages);work(db);said=phone.messages[number][0]
    assert '12/02 統一超商-台北車站 150 元｜對到「飲料」' in said and '11/28 感謝您辦理本行自動轉帳繳款 -12,000 元｜繳款' in said and '✓ 明細加總 4,000 元' in said and '確認後：新增 3 筆、1 筆對到原有的記錄。' in said and '應繳 4,000 元' in said and len(booked(db))==1 and not model.asked
    assert [b['text'] for b in phone.buttons()]==['確認匯入','取消','只設提醒','改帳戶'];phone.press('確認匯入',number)
    assert '已匯入「國泰卡」的帳單：新增 3 筆、對到 1 筆。' in phone.messages[number][0] and '已設定繳款提醒' in phone.messages[number][0] and len(booked(db))==4 and reminders(db)[0].amount==4000 and db.query(StatementLine).count()==4
    assert '4000' not in str([x.value for x in db.query(AppSetting).filter(AppSetting.key.like('tg_%'))])   # the draft is gone
    pdf_sent(phone,model,statement());work(db);assert '4 筆之前匯入過，略過' in phone.last;phone.press('取消');assert '沒有匯入' in phone.last and len(booked(db))==4


def test_a_locked_pdf_in_the_chat(db,phone,model,then):  # noqa: F811
    from app.modules.statements import passwords
    cathay=card(db);pdf_sent(phone,model,statement(password=ID));work(db);assert '不要把密碼傳在這裡' in phone.last and [b['text'] for b in phone.buttons()]==['再試一次','取消'];number=max(phone.messages)
    passwords.save(db,cathay,ID);db.commit();phone.press('再試一次',number);work(db);assert '✓ 明細加總' in phone.messages[number][0];phone.press('只設提醒',number);assert '已設定繳款提醒' in phone.messages[number][0] and not booked(db) and len(reminders(db))==1


def test_photos_other_bills_and_long_ones(db,phone,model,then):  # noqa: F811
    assert '這張照片要做什麼' in snap(phone) and '匯入帳單明細' in [b['text'] for b in phone.buttons()];model.answers=[PAGE];phone.press('匯入帳單明細');work(db);assert '還沒有可以匯入的信用卡帳戶' in phone.last
    card(db);card(db,name='玉山卡');model.answers=[{**PAGE,'issuer':'','last4':'','new_charges':'5,000','rows':PAGE['rows']+[{'date':'','description':'糊掉','amount':'9'}]}];snap(phone,'匯入帳單');work(db);assert '這是哪一張卡的帳單' in phone.last
    phone.press('玉山卡');assert '差 1,000 元' in phone.last and '有 1 行沒有讀清楚' in phone.last and '請核對日期和金額' in phone.last;phone.press('改帳戶');assert '哪一張卡' in phone.last;phone.press('國泰卡');phone.press('確認匯入');assert len(booked(db))==4
    # Electricity: nothing to import, but something to pay.
    power=made([[(40,50,'台灣電力公司 繳費通知單'),(40,70,'用電地址 台北市中正區某某路一段 1 號')]+table(['繳費期限','應繳總金額'],[['116/01/08','2,346 元']],90,[40,240])]);pdf_sent(phone,model,power);work(db);assert '請確認這個提醒：\n台灣電力公司' in phone.last;phone.press('確認');assert [(r.kind,r.amount) for r in reminders(db)][-1]==('other',2346)
    # A hundred and fifty lines are shown in full, over several messages; the buttons are under the last one.
    many=[(f'12/{n%14+1:02}',f'有一個很長名字的商店第{n:03}分店',f'{n+100}') for n in range(150)];total=f'{sum(n+100 for n in range(150)):,}';before=max(phone.messages)
    pages=[[(40,50,'國泰世華銀行 信用卡帳單'),(40,70,f'本期新增款項 {total}'),(40,90,f'本期應繳總額 {total}'),(40,110,'繳款截止日 116/01/05')]]+[[(40,40+14*i,f'{d}  {name}  {amount}') for i,(d,name,amount) in enumerate(many[k:k+50])] for k in (0,50,100)]
    pdf_sent(phone,model,made(pages));work(db);shown=[phone.messages[k][0] for k in sorted(phone.messages) if k>before];assert len(shown)>=2 and all(f'第{n:03}分店' in ''.join(shown) for n in range(150)) and '✓ 明細加總' in shown[-1] and '確認匯入' in [b['text'] for b in phone.buttons()]


def test_words_about_a_statement():
    for t in ('匯入帳單','這是信用卡帳單明細','幫我匯入這張','對帳'):assert words.is_statement_photo(t),t
    for t in ('帳單','這是帳單提醒','明細','午餐 120','匯入帳單 120','帳單明細在哪裡看'):assert not words.is_statement_photo(t),t
    assert words.wants_statement('12月刷卡明細') and not words.wants_statement('12月帳單') and not words.wants_statement('消費明細')
