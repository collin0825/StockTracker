"""Pure functions: amount cleaning and merchant-name normalisation."""
import re
import unicodedata
from decimal import Decimal,InvalidOperation

MAX_AMOUNT=Decimal('100000000')
CURRENCY_TOKENS=[('US$','USD'),('USD','USD'),('NT$','TWD'),('NTD','TWD'),('TWD','TWD'),('JPY','JPY'),('¥','JPY'),('€','EUR'),('EUR','EUR'),('£','GBP'),('HK$','HKD'),('元','TWD'),('$','TWD')]


def parse_amount(value,default_currency='TWD'):
    """'NT$1,234' / '$1,234.00' / '－１２０元' / 1234 → (Decimal('1234.00'), 'TWD', is_negative)."""
    if isinstance(value,bool) or value is None:raise ValueError('金額不可為空')
    if isinstance(value,(int,float,Decimal)):
        text=str(value)
    else:
        text=unicodedata.normalize('NFKC',str(value)).strip()
    if not text:raise ValueError('金額不可為空')
    if len(text)>40:raise ValueError('金額字串過長')
    negative=False
    if text.startswith('(') and text.endswith(')'):negative=True;text=text[1:-1]
    text=text.replace('−','-').replace('–','-')
    currency=None
    upper=text.upper()
    for token,code in CURRENCY_TOKENS:
        if token in upper:
            currency=currency or code
            upper=upper.replace(token,'')
    text=upper.replace(',','').replace(' ','').replace('\u00a0','')
    if text.startswith('-'):negative=not negative;text=text[1:]
    elif text.startswith('+'):text=text[1:]
    if text.endswith('-'):negative=not negative;text=text[:-1]
    if not re.fullmatch(r'\d+(\.\d{1,2})?|\.\d{1,2}',text):raise ValueError('金額格式無法辨識')
    try:amount=Decimal(text).quantize(Decimal('0.01'))
    except InvalidOperation:raise ValueError('金額格式無法辨識') from None
    if amount==0:raise ValueError('金額不可為 0')
    if amount>=MAX_AMOUNT:raise ValueError('金額超出上限')
    return amount,currency or default_currency,negative


PAYMENT_PREFIX=re.compile(r'^(?:line\s*pay|linepay|街口(?:支付)?|jkopay|jko|paypal|apple\s*pay|google\s*pay|全支付|悠遊付|一卡通money|sq|tst|sp|pp)\s*[\*＊:：\-]\s*',re.I)
BRACKETS=re.compile(r'[\(（\[【〔<＜][^\)）\]】〕>＞]{0,40}[\)）\]】〕>＞]')
BRANCH_TOKEN=re.compile(r'^.{0,12}(門市|分店|分公司|營業所|旗艦店|直營店|店|館|站)$')
UNAMBIGUOUS_SUFFIX=re.compile(r'([\u4e00-\u9fff]+)(門市|分店|分公司|營業所|旗艦店|直營店)$')
CITIES=('台北','臺北','新北','桃園','台中','臺中','台南','臺南','高雄','新竹','基隆','嘉義','宜蘭','花蓮','台東','臺東','屏東','苗栗','彰化','南投','雲林','澎湖','金門')
STORE_CODE=re.compile(r'(?:\s*[#＃№]\s*\d+|\s+\d{2,}|\s*\*\s*\d+)$')
SEPARATORS=re.compile(r'[\s/|・·,，、]+|(?<=[\u4e00-\u9fff])[\-_－]+(?=[\u4e00-\u9fff])')
GENERIC_STORE_WORDS=('便利商店','商店','書店','飯店','酒店','藥妝店','百貨店','專賣店','咖啡店','餐飲店','超商')


def strip_branch(text):
    """`麥當勞台北南京門市` → `麥當勞`, `星巴克忠孝分店` → `星巴克`; branch names are usually
    two characters, optionally preceded by a city."""
    m=UNAMBIGUOUS_SUFFIX.search(text)
    if not m:return text
    body=m.group(1);cut=4 if len(body)>=6 and body[-4:-2] in CITIES else 2
    if len(body)-cut<2:return text
    return text[:m.start()]+body[:-cut]


def normalize_merchant(name):
    """Stable key for exact matching and the text sent to the embedding model.

    `全家便利商店 南京店` → `全家便利商店`; `LINE Pay*星巴克(信義店)` → `星巴克`.
    """
    text=unicodedata.normalize('NFKC',str(name or '')).strip().lower()
    if not text:return ''
    text=PAYMENT_PREFIX.sub('',text)
    text=BRACKETS.sub(' ',text)
    text=STORE_CODE.sub('',text).strip()
    tokens=[x for x in SEPARATORS.split(text) if x]
    while len(tokens)>1 and BRANCH_TOKEN.match(tokens[-1]) and not tokens[-1].endswith(GENERIC_STORE_WORDS):tokens.pop()
    text=' '.join(tokens)
    text=strip_branch(text)
    text=text.strip(' .*-_')
    return re.sub(r'\s+',' ',text)[:200]
