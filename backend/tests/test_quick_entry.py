"""One line of text → one transaction: every clear line is read right, every unclear one is asked."""
from datetime import date
import pytest
from app.modules.ledger.quick_entry import parse

TODAY=date(2026,12,25)
def one(text,labels=()):
    found=parse(text,TODAY,labels);assert len(found)==1,found;e=found[0];return e.item,e.amount,e.currency,e.direction


@pytest.mark.parametrize('text,item,amount',[
    ('午餐 120','午餐','120.00'),('120 午餐','午餐','120.00'),('午餐120','午餐','120.00'),('午餐　１２０元','午餐','120.00'),('午餐，120','午餐','120.00'),('午餐:120','午餐','120.00'),
    ('星巴克 拿鐵 150','星巴克 拿鐵','150.00'),('7-11 85','7-11','85.00'),('85度C 60','85度C','60.00'),('房租 15,000','房租','15000.00'),('100元商店 49','100元商店','49.00'),
    ('停車 2小時 60','停車 2小時','60.00'),('iPhone 15 30000元','iPhone 15','30000.00'),('頭期款 5萬','頭期款','50000.00'),('牛奶 $89.5','牛奶','89.50'),('-120 午餐','午餐','120.00'),('支出 紅包 600','紅包','600.00')])
def test_clear_lines(text,item,amount):
    found=one(text);assert found[:2]==(item,amount) and found[3]=='expense'


@pytest.mark.parametrize('text,expected',[('+50000 薪水',('薪水','50000.00',None,'income')),('薪水 50000',('薪水','50000.00',None,'income')),('收入 稿費 3000',('稿費','3000.00',None,'income')),('退款 199',('退款','199.00',None,'income'))])
def test_income(text,expected):assert one(text)==expected


@pytest.mark.parametrize('text,currency',[('拉麵 1200日圓','JPY'),('拉麵 1200 日圓','JPY'),('拉麵 JPY 1200','JPY'),('拉麵 1200 jpy','JPY'),('App US$4.99','USD'),('咖啡 €3.5','EUR'),('咖啡 NT$80','TWD'),('午餐 120','')])
def test_currency(text,currency):assert (one(text)[2] or '')==currency


@pytest.mark.parametrize('text,day',[('昨天 午餐 120',date(2026,12,24)),('前天 午餐 120',date(2026,12,23)),('12/20 午餐 120',date(2026,12,20)),('午餐 120 12月1日',date(2026,12,1)),('午餐 120',None)])
def test_days(text,day):
    found,=parse(text,TODAY);assert (found.item,found.amount,found.day)==('午餐','120.00',day)


def test_dates_in_the_new_year_and_dates_that_cannot_be_meant():
    assert parse('12/31 午餐 120',date(2027,1,2))[0].day==date(2026,12,31)
    assert parse('1/5 午餐 120',TODAY)[0].item=='1/5 午餐'  # almost a year ago: kept as text, visible in the reply


def test_account_names():
    labels=['現金','國泰 CUBE','玉山']
    assert [(e.item,e.card) for e in parse('計程車 250 現金',TODAY,labels)]==[('計程車','現金')] and parse('午餐 120 國泰 cube',TODAY,labels)[0].card=='國泰 CUBE'
    assert parse('玉山 午餐 120',TODAY,labels)[0].card=='玉山' and (parse('現金 100',TODAY,labels)[0].item,parse('現金 100',TODAY,labels)[0].card)==('現金','')


def test_unclear_lines_give_every_reading():
    assert [(e.item,e.amount) for e in parse('2330 100',TODAY)]==[('100','2330.00'),('2330','100.00')]
    assert [(e.item,e.amount) for e in parse('iPhone 15 30000',TODAY)]==[('iPhone 30000','15.00'),('iPhone 15','30000.00')]
    assert [(e.item,e.amount) for e in parse('2330',TODAY)]==[('','2330.00')]
    for text in ('你好','iPhone15','0050','','2杯咖啡','1 2 3 4 5','午餐 0'):assert parse(text,TODAY)==[],text
    assert parse('ATM 3000',TODAY)[0].maybe_transfer and not parse('午餐 120',TODAY)[0].maybe_transfer
