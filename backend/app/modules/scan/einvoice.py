"""The two QR codes of a Taiwanese electronic invoice (電子發票證明聯一維及二維條碼規格說明 1.9). Pure.

Left: 77 fixed characters, then fields between colons; what does not fit goes on in the right one after `**`.
    AB12345678 1151224 9999 00000144 00000154 00000000 01234567 <24 characters> :own use:listed:all:encoding:name:quantity:price…
Amounts are hexadecimal. An invoice of a foreign seller has zeros there and its amounts, with cents, after the
encoding (3). There is no name of the shop, only the number of the seller, and no time of day.
"""
import base64
import binascii
import re
from datetime import date
from decimal import Decimal,InvalidOperation
from typing import NamedTuple

HEAD=re.compile(rb'([A-Z]{2}\d{8})(\d{3})(\d{2})(\d{2})\d{4}([0-9A-Fa-f]{8})([0-9A-Fa-f]{8})(\d{8})(\d{8})[\x21-\x7e]{24}(?=:|$)')
ENCODINGS={b'0':'cp950',b'1':'utf-8',b'2':'base64',b'3':'utf-8'}
MAX_ITEMS=200


class Item(NamedTuple):
    name:str
    quantity:Decimal
    price:Decimal

    @property
    def amount(self):return self.quantity*self.price


class Invoice(NamedTuple):
    number:str
    date:date
    total:Decimal          # with tax
    sales:Decimal|None     # without tax, when the shop tells them apart
    seller:str
    company:bool           # for a buyer with a tax number: prices are often without tax
    foreign:bool           # a foreign seller: may be in another currency
    items:tuple[Item,...]
    count:int              # lines on the invoice; more than `items` when they did not fit into the codes


def left(codes):return [c for c in codes if HEAD.match(c)]


def decoded(data,encoding):
    for name in (encoding,'utf-8','cp950'):   # some shops state another one than they use
        try:return data.decode(name)
        except (UnicodeDecodeError,LookupError):pass
    return data.decode('utf-8','replace')


def unpacked(first,second):
    """Base64: each code on its own, as in the examples, or cut in the middle."""
    def plain(x):return base64.b64decode(x,validate=True)
    try:return plain(first)+plain(second)
    except binascii.Error:
        try:return plain(first+second)
        except binascii.Error:return b''


def number(text):
    try:value=Decimal(text.strip().replace(',',''))
    except InvalidOperation:return None
    return value if value.is_finite() and abs(value)<Decimal('1e9') else None


def cents(text):return Decimal(int(text[:8],16))+Decimal(int(text[8:],16))/100 if re.fullmatch(rb'[0-9A-Fa-f]{10}',text) else None


def parse(codes):
    """The invoice in these codes, or None. Two invoices in one picture are refused."""
    starts={HEAD.match(c)[1]:c for c in left(codes)}
    if not starts:return None
    if len(starts)>1:raise ValueError('照片裡有不只一張發票，請一次拍一張。')
    code,=starts.values();m=HEAD.match(code)
    try:day=date(int(m[2])+1911,int(m[3]),int(m[4]))
    except ValueError:return None
    sales,total=int(m[5],16),int(m[6],16);head=code[m.end():].split(b':',5);rest=next((c[2:] for c in codes if c.startswith(b'**')),b'')
    # head: '', own use, listed, all, encoding, the rest
    listed,count=(int(x) if x.isdigit() else 0 for x in (head+[b'']*6)[2:4]);kind=head[4][:1] if len(head)>4 else b'';body=head[5] if len(head)>5 else b'';foreign=False
    if kind==b'3':
        first,second,body=(body.split(b':',2)+[b'']*3)[:3];foreign=True
        sales,total=cents(first) or sales,cents(second) or total
    text=decoded(unpacked(body,rest),'utf-8') if kind==b'2' else decoded(body+rest,ENCODINGS.get(kind,'utf-8'))
    fields=text.split(':');items=[]
    for i in range(0,min(len(fields)-2,3*min(listed,MAX_ITEMS)),3):   # after the listed ones: whatever the shop wants to say
        quantity,price=number(fields[i+1]),number(fields[i+2])
        if quantity is None or price is None:break
        items.append(Item(re.sub(r'\s+',' ',fields[i]).strip()[:100],quantity,price))
    return Invoice(m[1].decode(),day,Decimal(total),Decimal(sales) if sales else None,m[8].decode(),m[7]!=b'00000000',foreign,tuple(items),max(count,len(items)))
