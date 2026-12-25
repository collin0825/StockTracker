"""What a card statement with real text says, read by rules: where a word stands decides which column or label it belongs to.

Pure functions. A page is a list of lines, a line a list of [x0, x1, text] (pdf.py). Every bank prints this differently, so
nothing here is trusted by itself: check() compares the lines with the sum the bank printed, and reading.py asks a model
at home when they do not agree.
"""
import re
import unicodedata
from collections import namedtuple
from datetime import date,timedelta
from decimal import Decimal
from ..ledger.reconcile import AMOUNT_HEADERS,DATE_HEADERS,DESC_HEADERS,is_payment

Word=namedtuple('Word','x0 x1 text piece')
Columns=namedtuple('Columns','x0 x1 end others')   # of the amounts in New Taiwan dollars, where the names of the shops end, and the other heads
FACTS=('closing','due','total','minimum','new','previous','paid')
LABELS={   # as printed, without spaces; the longest one that fits a place counts
    'previous':('上期應繳總金額','上期應繳總額','上期應繳金額','上期應付帳款','上期帳單總額','上期帳單金額','上期結欠','上期餘額','前期應繳總金額','前期應繳總額','前期應繳金額','前期帳單總額','前期帳單金額','前期餘額','previousbalance'),
    'paid':('上期已繳款金額','前期已繳款金額','上期已繳金額','前期已繳金額','已繳款金額','已繳金額','已繳總額','已繳款項','已付金額','繳款及退款'),
    'new':('本期新增款項','本期新增金額','本期新增帳款','本期新增消費金額','本期新增消費','本期新增總額','本期新增','新增款項','新增金額','本期消費總額','本期消費金額','本期消費','本期交易金額','newcharges'),
    'total':('本期應繳總金額','本期應繳總額','本期應繳金額','本期應付總金額','本期應付總額','本期應付金額','本期應付帳款','本期帳單總額','本期帳單金額','應繳總金額','應繳總額','應付總額','應繳金額','應付金額','newbalance','totalamountdue'),
    'minimum':('本期最低應繳總金額','本期最低應繳總額','本期最低應繳金額','本期最低應繳','最低應繳總金額','最低應繳總額','最低應繳金額','最低應付金額','最低繳款金額','最低應繳','minimumpaymentdue','minimumpayment'),
    'due':('繳款截止日期','繳款截止日','繳費截止日','繳款期限','繳費期限','繳納期限','最後繳款日','paymentduedate'),
    'closing':('帳單結帳日','本期結帳日','結帳日期','結帳日','statementclosingdate','statementdate'),
    None:('信用額度','可用額度','預借現金額度','循環信用利率','循環利率','循環信用利息','循環利息','違約金','未到期金額','下期應繳金額','下期應繳總額','下期預計應繳')}
_NAMES=sorted(((name,kind) for kind,names in LABELS.items() for name in names),key=lambda x:-len(x[0]))
_FILLER=re.compile(r'(?:[:：=()\[\]+*]|新台幣|台幣|NT\$|NTD|TWD|\$|元|為|是)*',re.I)
_DATE=re.compile(r'(?:\d{2,4}[/.\-]\d{1,2}[/.\-]\d{1,2}|(?:民國)?\d{2,4}年\d{1,2}月\d{1,2}日?|\d{1,2}/\d{1,2}|\d{2}-\d{2}|\d{1,2}月\d{1,2}日)')
_AMOUNT=re.compile(r'(?P<open>\()?(?P<minus>-)?(?:NT\$|NTD|TWD|\$)?(?P<minus2>-)?(?P<value>\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)(?P<close>\))?(?P<credit>CR|-)?元?',re.I)
_CODE=re.compile(r'USD|JPY|EUR|GBP|HKD|CNY|KRW|SGD|AUD|CAD|CHF|THB|MYR|NZD|VND|PHP|IDR|US\$|HK\$|¥|€|£')
NOT_A_ROW=re.compile('應繳|截止|額度|利率|結帳日|本期新增|上期|前期')
FAR=40                     # points; further away a value does not stand under its heading
LATER=timedelta(days=5)    # after the closing day a line may still be dated


def normal(text):return unicodedata.normalize('NFKC',text).replace('臺','台').replace('−','-').replace('–','-')
def compact(text):return re.sub(r'\s+','',normal(text))


def words(line):
    """The words of a line, with the number of the piece (a column, usually) they stand in."""
    found=[]
    for n,(x0,x1,text) in enumerate(line):
        text=normal(text);at=[0]
        for c in text:at.append(at[-1]+(2 if c>='\u2e80' else 1))   # a Chinese character is as wide as two others
        found+=[Word(x0+at[m.start()]*(x1-x0)/at[-1],x0+at[m.end()]*(x1-x0)/at[-1],m[0],n) for m in re.finditer(r'\S+',text)]
    joined=[]
    for w in found:   # a sign that stands apart from its number
        if joined and joined[-1].text in ('-','-$','NT$','$') and _AMOUNT.fullmatch(w.text) and w.x0-joined[-1].x1<12:joined[-1]=Word(joined[-1].x0,w.x1,joined[-1].text+w.text,w.piece)
        else:joined.append(w)
    return joined


def value(text):
    """The amount a word is, or None. Less than nothing with a minus, brackets or CR."""
    m=_AMOUNT.fullmatch(text)
    if not m or bool(m['open'])!=bool(m['close']):return None
    number=Decimal(m['value'].replace(',',''));return -number if m['minus'] or m['minus2'] or m['open'] or m['credit'] else number


def day_of(text,near,back=timedelta(days=800),ahead=timedelta(days=150)):
    """A printed date. Without a year: the one closest to `near`."""
    numbers=[int(x) for x in re.findall(r'\d+',text)];real=[]
    if len(numbers)==3:y,m,d=numbers;years=[y+1911 if y<1000 and y>=100 else y+2000 if y<100 else y]
    elif len(numbers)==2:m,d=numbers;years=[near.year-1,near.year,near.year+1]
    else:return None
    for y in years:
        try:real.append(date(y,m,d))
        except ValueError:pass
    real=[x for x in real if near-back<=x<=near+ahead];return min(real,key=lambda x:abs((x-near).days)) if real else None


def row_day(text,end):
    """The day of a line: not later than the statement itself."""
    return day_of(text,end,ahead=LATER) if len(re.findall(r'\d+',text))==3 else max((d for d in (day_of(text,end-timedelta(days=n),ahead=timedelta(days=200)) for n in (0,365)) if d and d<=end+LATER),default=None)


# ---------- the figures of the whole statement ----------

def labels(found):
    """[(kind, x0, x1, the rest of its word, number of the next word)] in one line of words."""
    letters=[(c.lower(),n,k) for n,w in enumerate(found) for k,c in enumerate(w.text)];text=''.join(c for c,_,_ in letters);taken=set();out=[]
    if len(text)!=len(letters):return out   # a letter with two lower-case ones
    for name,kind in _NAMES:
        for m in re.finditer(re.escape(name),text):
            if taken&set(range(*m.span())):continue
            taken|=set(range(*m.span()));_,first,k0=letters[m.start()];_,last,k1=letters[m.end()-1];at=lambda n,k:found[n].x0+(found[n].x1-found[n].x0)*k/len(found[n].text)
            if kind:out.append((kind,at(first,k0),at(last,k1+1),found[last].text[k1+1:],last+1,not found[first].text[:k0].strip('=+-(*')))
    return out


def wanted(kind,text,today,whole=True):
    """The value in this text when it is of the right kind, else None."""
    text=text[_FILLER.match(text).end():] if text[:1]!='(' or not value(text) else text
    if kind in ('due','closing'):
        m=_DATE.match(text);return day_of(m[0],today) if m else None
    if _DATE.match(text):return None
    m=_AMOUNT.match(text);return value(m[0]) if m and (not whole or not text[m.end():].strip('*)元。,')) else None


def facts(pages,today):
    """{closing, due, total, minimum, new, previous, paid}: next to their label, or under it."""
    beside,under={},{}
    for page in pages:
        lines=[words(line) for line in page]
        for i,found in enumerate(lines):
            for kind,x0,x1,rest,after,begins in labels(found):
                if kind in beside:continue
                if _FILLER.fullmatch(rest):
                    following=next((w for w in found[after:] if not _FILLER.fullmatch(w.text)),None);seen=wanted(kind,following.text,today) if following else None
                else:seen=wanted(kind,rest,today,whole=False)
                if seen is not None:beside[kind]=seen;continue
                if kind in under or not begins or not _FILLER.fullmatch(rest):continue
                for line in lines[i+1:i+5]:
                    near=[(max(w.x0-x1,x0-w.x1,0),abs(w.x0+w.x1-x0-x1),n,v) for n,w in enumerate(line) if (v:=wanted(kind,w.text,today)) is not None]
                    if near and min(near)[0]<=FAR/4:under[kind]=min(near)[3];break
    return {**under,**beside}


# ---------- the lines ----------

def heading(line):
    """The columns when this line is the head of the table."""
    found=words(line);letters=[(c.lower(),w,k) for w in found for k,c in enumerate(w.text)];text=''.join(c for c,_,_ in letters)
    if len(text)!=len(letters) or not any(normal(h).lower().replace(' ','') in text for h in DATE_HEADERS):return None
    named=next((letters[text.index(h)][1] for h in (normal(x).lower().replace(' ','') for x in DESC_HEADERS) if h in text),None);end=min((w.x0 for w in found if named and w.x0>=named.x1),default=None)
    for name in AMOUNT_HEADERS:
        for m in re.finditer(re.escape(normal(name).lower().replace(' ','')),text):
            if re.search('(?:外幣|原幣|當地|國外)$',text[:m.start()]):continue
            at=lambda n,k:n.x0+(n.x1-n.x0)*k/len(n.text);_,a,k0=letters[m.start()];_,b,k1=letters[m.end()-1];return Columns(at(a,k0),at(b,k1+1),end,[(w.x0,w.x1) for w in found if w.x1<=at(a,k0) or w.x0>=at(b,k1+1)])


def row(line,column,end):
    """One purchase, payment or refund, or None: starts with its date, has a name and an amount."""
    found=[w for w in words(line) if w.text not in ('*','●','■','※')];n=0
    while n<len(found) and n<2 and _DATE.fullmatch(found[n].text):n+=1
    day=row_day(found[0].text,end) if n else None;rest=found[n:]
    if not day or not rest or rest[0].text[0] in '至到~' or NOT_A_ROW.search(''.join(w.text for w in rest)):return None
    foreign={w.piece for w in rest if _CODE.search(w.text)};after={i+1 for i,w in enumerate(rest) if _CODE.fullmatch(w.text)}
    amounts=[(i,w) for i,w in enumerate(rest) if value(w.text) is not None];chosen=None
    if column:
        far=lambda w,x0=column.x0,x1=column.x1:max(w.x0-x1,x0-w.x1,0);amounts=[(i,w) for i,w in amounts if not any(far(w,*other)<far(w) for other in column.others)]   # it stands under another head
        best=min(amounts,key=lambda x:(far(x[1]),abs(x[1].x1-column.x1)),default=None)
        if best and far(best[1])<=FAR:chosen=best[0]
    if not amounts:return None
    if chosen is None:
        home=[i for i,w in amounts if i not in after and (w.piece not in foreign or len(foreign)==1 and len(line)==1)] or [i for i,_ in amounts];chosen=home[-1]
    amount=value(rest[chosen].text);plain=lambda w:value(w.text) is not None or _DATE.fullmatch(w.text) or _CODE.fullmatch(w.text) or re.fullmatch('[A-Z]{2,3}|NT\\$',w.text)
    if column and column.end:rest=[w if i==chosen or w.x0<column.end-1 else w._replace(text='',piece=-1) for i,w in enumerate(rest)]   # another column begins there
    named={w.piece for w in rest if w.text and not plain(w)};said=[w.text for i,w in enumerate(rest) if i<chosen and w.piece in named] or [w.text for w in rest[chosen+1:] if w.piece in named]
    while len(said)>1 and _CODE.fullmatch(said[-1]) or said[-1:]==['TWD']:said.pop()
    name=' '.join(said).strip()
    if not amount or not re.search(r'[^\W\d_]',name):return None
    return {'date':day.isoformat(),'description':name[:200],'amount':f'{amount:.2f}'}


def rows(pages,end):
    found=[];column=None
    for page in pages:
        for line in page:
            head=heading(line)
            if head:column=head;continue
            seen=row(line,column,end)
            if seen:found.append(seen)
    return found


def cards(pages):
    """The last four digits printed as part of a card number."""
    found=[]
    for page in pages:
        for line in page:
            text=normal(' '.join(x[2] for x in line))
            for m in re.finditer(r'(?:\d{4}|[*xX]{4})[\s\-]*(?:[\d*xX]{4}[\s\-]*){2}(\d{4})(?!\d)|(?:末|後)(?:四|4)碼\D{0,6}(\d{4})(?!\d)|\*{3,}\s*(\d{4})(?!\d)',text):
                last=m[1] or m[2] or m[3]
                if last not in found:found.append(last)
    return found


def readable(page):
    """Whether this page has text to go by. A scanned page has none; some fonts give nothing but signs without meaning."""
    text=''.join(x[2] for line in page for x in line);known=sum(c.isascii() or '\u3000'<=c<='\u9fff' or '\uff00'<=c<='\uffef' for c in text);return len(text)>=40 and known>=.9*len(text)


def written(page):
    """The page as lines of text for a model: columns stay apart."""
    return '\n'.join(' | '.join(x[2] for x in line) for line in page)


# ---------- does it add up ----------

def signed(x):return Decimal(x['amount'])
def said(value):return f'{value:,.2f}'.removesuffix('.00')


def check(found,facts):
    """The lines against the sum the bank printed: {state: ok | differs | unknown, added, printed, text}."""
    counted=[signed(x) for x in found if not is_payment(x['description'],signed(x)<0)];added=sum(counted,Decimal(0));bought=sum((x for x in counted if x>0),Decimal(0))
    figure=lambda k:Decimal(facts[k]) if facts.get(k) is not None else None;new,total,previous,paid=(figure(k) for k in ('new','total','previous','paid'));name='本期新增金額'
    if new is None and None not in (total,previous,paid):new=total-previous+abs(paid);name='本期新增金額（由應繳總額推算）'
    if new is None:return {'state':'unknown','added':f'{added:.2f}','printed':None,'text':f'明細加起來是 {said(added)} 元。帳單上沒有讀到本期新增金額，沒辦法核對，請自己對一次。'}
    ok=min(abs(added-new),abs(bought-new))<1
    return {'state':'ok' if ok else 'differs','added':f'{added:.2f}','printed':f'{new:.2f}','text':f'明細加總 {said(bought if ok and abs(added-new)>=1 else added)} 元，和帳單的{name}相同。' if ok else
        f'明細加起來是 {said(added)} 元，帳單的{name}是 {said(new)} 元，差 {said(abs(added-new))} 元。可能有幾行沒有讀到或讀錯，也可能還有利息、費用或其他頁。'}
