"""One line of text → one transaction, by rules only (no model, no database).

    午餐 120 · 昨天 計程車 250 現金 · 12/20 房租 15000 · +50000 薪水 · 拉麵 1200日圓

A line that can be read in more than one way comes back with every reading, so the caller asks
instead of guessing.
"""
import re
import unicodedata
from dataclasses import dataclass
from datetime import date,timedelta
from decimal import Decimal
from ..wealth.fx import CURRENCIES

CURRENCY_WORDS={'新台幣':'TWD','新臺幣':'TWD','台幣':'TWD','臺幣':'TWD','日圓':'JPY','日幣':'JPY','日元':'JPY','美金':'USD','美元':'USD','歐元':'EUR','港幣':'HKD','人民幣':'CNY','韓元':'KRW','韓幣':'KRW','泰銖':'THB','英鎊':'GBP'}
SYMBOLS={'NT$':'TWD','US$':'USD','HK$':'HKD','$':None,'¥':'JPY','€':'EUR','£':'GBP'}
UNITS={'萬':10000,'千':1000}
CODES='|'.join(CURRENCIES);WORDS='|'.join(CURRENCY_WORDS)
AMOUNT=re.compile(r'([+-]?)(NT\$|US\$|HK\$|\$|¥|€|£|'+CODES+r')?(\d{1,3}(?:,\d{3})+|\d{1,9})(\.\d{1,2})?(萬|千)?(元|塊|圓|'+CODES+r')?')
INCOME=re.compile(r'^(薪水|薪資|月薪|獎金|年終|股利|股息|配息|利息|退款|退費|退稅|中獎|發票中獎)')
# Money that only moves between one's own accounts is not spending.
TRANSFER=re.compile(r'(轉帳|提款|提領|領錢|領現|存款|atm|卡費|信用卡繳款)',re.I)
DAYS={'今天':0,'今日':0,'昨天':1,'昨日':1,'前天':2}
OLDEST_DAYS=92


@dataclass(frozen=True)
class Entry:
    item:str
    amount:str
    currency:str|None=None   # None: the account's own currency
    direction:str='expense'
    day:date|None=None       # None: the moment the message was sent
    card:str=''

    @property
    def maybe_transfer(self):return bool(TRANSFER.search(self.item))


def clean(text):
    text=unicodedata.normalize('NFKC',re.sub(r'[，、；。]',' ',str(text or '')))
    text=re.sub(r',(?!\d)|(?<!\d),|(?<!\d):','\u0020',text)
    text=re.sub(r'(\d)\s*('+WORDS+')',lambda m:m[1]+CURRENCY_WORDS[m[2]],text)
    text=re.sub(r'('+WORDS+r')\s*(\d)',lambda m:CURRENCY_WORDS[m[1]]+m[2],text)
    text=re.sub(r'(\d)\s+('+CODES+r')(?=\s|$)',lambda m:m[1]+m[2].upper(),text,flags=re.I)
    text=re.sub(r'(^|\s)('+CODES+r')\s+(\d)',lambda m:m[1]+m[2].upper()+m[3],text,flags=re.I)
    return re.sub(r'\s+',' ',text).strip()


def amount_of(token):
    """(amount, currency or None, sign) when the whole token is money."""
    m=AMOUNT.fullmatch(token.upper())
    if not m:return None
    sign,before,number,decimals,unit,after=m.groups()
    if number[0]=='0' and len(number)>1:return None   # 0050 is a code
    value=Decimal(number.replace(',','')+(decimals or ''))*UNITS.get(unit,1)
    if not value:return None
    currency=SYMBOLS.get(before,before) if before else None
    if after in CURRENCIES:currency=after
    elif after:currency=currency or 'TWD'
    return format(value.quantize(Decimal('0.01')),'f'),currency,sign


def day_of(token,today):
    if token in DAYS:return today-timedelta(days=DAYS[token])
    m=re.fullmatch(r'(\d{1,2})/(\d{1,2})|(\d{1,2})月(\d{1,2})[日號]',token)
    if not m:return None
    month,number=(int(x) for x in (m.groups()[:2] if m[1] else m.groups()[2:]))
    for year in (today.year,today.year-1):
        try:day=date(year,month,number)
        except ValueError:continue
        if day<=today:return day if (today-day).days<=OLDEST_DAYS else None
    return None


def take_card(words,labels):
    """The name of an account or card at the end or the start of the line, if an item is still left."""
    for label in sorted((x for x in labels if x.strip()),key=len,reverse=True):
        name=label.strip().lower().split();n=len(name)
        if len(words)<=n:continue
        if [w.lower() for w in words[-n:]]==name:return words[:-n],label.strip()
        if [w.lower() for w in words[:n]]==name:return words[n:],label.strip()
    return words,''


def parse(text,today,labels=()):
    """Every reading of the line as a list of Entry: [] no amount, one = clear, more = ask.

    An entry without an item ('120') has item ''."""
    words=clean(text).split(' ') if clean(text) else []
    day=None;rest=[]
    for w in words:
        found=day_of(w,today) if day is None else None
        if found:day=found
        else:rest.append(w)
    direction=None
    for word,meaning in (('收入','income'),('支出','expense')):
        if word in rest and len(rest)>2:rest.remove(word);direction=meaning
    found=[(i,a) for i,a in ((i,amount_of(w)) for i,w in enumerate(rest)) if a]
    if not found:
        # 午餐120: only after a Chinese character, so that names like iPhone15 stay names.
        for i,w in enumerate(rest):
            m=re.fullmatch(r'(.*[\u4e00-\u9fff])([+\-$\d].*)',w);a=amount_of(m[2]) if m else None
            if a:rest[i:i+1]=[m[1],m[2]];found=[(i+1,a)];break
    marked=[(i,a) for i,a in found if a[1] or a[2] or re.search(r'[$元塊圓]',rest[i])]
    if len(marked)==1:found=marked   # iPhone 15 30000元
    out=[]
    for i,(amount,currency,sign) in found:
        words,card=take_card([w for j,w in enumerate(rest) if j!=i],labels);item=' '.join(words)[:200]
        out.append(Entry(item,amount,currency,direction or ('income' if sign=='+' or INCOME.match(item) else 'expense'),day,card))
    return out if len(found)<=4 else []

