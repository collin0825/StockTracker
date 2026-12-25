"""What a sentence says about a reminder: when, how often, how much and what. Rules only; no model, no database.

    提醒我 1/5 繳國泰卡費 12846 · 每個月 5 號提醒我繳房租 15000 · 下週五早上九點提醒我繳電話費

Every date is worked out here, also when a model has read the sentence: the model only hands over the words.
What a sentence leaves open is named in `missing`, so the caller asks instead of guessing.
"""
import re
import unicodedata
from calendar import monthrange
from dataclasses import dataclass,field
from datetime import date,datetime,time,timedelta
from ..ledger import quick_entry

DEFAULT_TIME='09:00'
DEFAULT_DAYS=(3,0)
MAX_DAYS=30
REPEATS=('none','weekly','monthly','bimonthly','yearly')


# ---------- the calendar ----------

STEP={'monthly':1,'bimonthly':2}   # months from one time to the next


def on_day(year,month,day):
    """That day of the month, or its last one: the 31st is 28 February, and the 31st again in March."""
    year,month=year+(month-1)//12,(month-1)%12+1;return date(year,month,min(day,monthrange(year,month)[1]))


def following(day,repeat,anchor):
    if repeat=='weekly':return day+timedelta(days=7)
    if repeat in STEP:return on_day(day.year,day.month+STEP[repeat],anchor)
    if repeat=='yearly':return on_day(day.year+1,day.month,anchor)
    return None


def first_from(today,repeat,anchor,month=None):
    """The first date of this rhythm that is not over. `month`: of a yearly one, or any month in which a two-monthly one falls."""
    if repeat in STEP:
        start=today.month+(today.month-month)%2 if repeat=='bimonthly' else today.month
        day=on_day(today.year,start,anchor);return day if day>=today else on_day(today.year,start+STEP[repeat],anchor)
    day=on_day(today.year,month,anchor);return day if day>=today else on_day(today.year+1,month,anchor)


def two_monthly(today,month,anchor):
    """The next time of something of every two months of which one month is known. Water of November, said in December,
    is water of January; April, said in December, is a first time that is still to come."""
    near=min((on_day(today.year+n,month,anchor) for n in (-1,0,1)),key=lambda d:abs((d-today).days))
    return near if near>=today else first_from(today,'bimonthly',anchor,month)


# ---------- numbers ----------

_DIGIT={c:i for i,c in enumerate('零一二三四五六七八九')}|{'〇':0,'兩':2}
_UNIT={'十':10,'百':100,'千':1000}
CN='[零〇一二兩三四五六七八九十廿卅]'
N=rf'(?:\d{{1,3}}|{CN}{{1,4}})'
W='(?:週|周|星期|禮拜)'
WEEKDAY='一二三四五六日'


def number(text):
    """十五 → 15, 廿一 → 21, 8 → 8; None when it is not a number."""
    if text.isdigit():return int(text)
    text=text.replace('廿','二十').replace('卅','三十')
    if '十' not in text:return _DIGIT.get(text)
    head,_,tail=text.partition('十')
    if len(head)>1 or len(tail)>1 or (head+tail) and any(c not in _DIGIT for c in head+tail):return None
    return (_DIGIT[head] if head else 1)*10+(_DIGIT[tail] if tail else 0)


def money_words(text):
    """一萬二 → 12000, 三千五百 → 3500, 兩百五 → 250; None when it is not an amount."""
    total=part=0;last=None;digit=None
    for c in text:
        if c in _DIGIT:
            if digit:return None
            digit=_DIGIT[c]
            if c in '零〇':last=None
        elif c in _UNIT:part+=(1 if digit is None else digit)*_UNIT[c];last=_UNIT[c];digit=None
        elif c=='萬':total+=(part+(digit or 0))*10000;part=0;last=10000;digit=None
        else:return None
    if digit:part+=digit*(last//10 if last and last>=100 else 1)   # the last digit counts the next smaller unit
    return total+part or None


# ---------- is it about a reminder? ----------

_VERB='[繳付還買帶去交寄拿領續訂打轉匯充加報回預約取消看吃辦換收送接開關倒洗準更檢查]'
_ASK=re.compile(r'提醒(?!事項|鈴|器)|叫我|通知我')
_ASK_NOT=re.compile(r'別忘|不要忘|勿忘')
_REMEMBER=re.compile(rf'記得\s*(?:我)?(?:要|得)?\s*({_VERB})?')
LIST=re.compile(r'(?:我的|所有|全部|目前的?|現在的?|有哪些|有什麼|看|查|列出|顯示)*提醒(?:清單|列表|一覽)?')
_POINTS=re.compile(r'(?:這|那|剛剛|剛才|剛|上面|前面|照片|圖片|傳|張|個|份|是|的|幫我|請|要|設定?|當|用|做)*(?:信用卡)?(?:帳單|繳費單|繳款單|繳款通知|卡費單?|電費單|水費單|電話費單)的?(?:提醒)?(?:我)?(?:喔|哦|啦|吧)?')
_RECEIPT=re.compile(r'(?:這|那|剛剛|剛才|剛|上面|前面|照片|圖片|傳|張|個|是|的|幫我|請|要|用|把|拿)*(?:電子)?(?:發票|收據|(?:購物|消費|交易)?明細|記帳|記一筆|入帳)(?:的?照片|幫我|請|記帳|記一筆|入帳|一下|喔|哦|啦|吧)*')
_STATEMENT=re.compile(r'(?:這|那|剛剛|剛才|剛|上面|前面|照片|圖片|傳|張|個|份|是|的|幫我|請|要|用|把|拿)*(?:匯入|對帳)*(?:信用卡|刷卡|卡費)?(?:的?帳單|的?明細)*(?:匯入|對帳)?(?:這張|這份)?(?:一下|喔|哦|啦|吧)?')
_CAPTION=re.compile(r'帳單|提醒|繳費|繳款|卡費|截止|費單')


def _bare(text):return re.sub(r'[\s,，.。!！?？:：、~～]+','',normal(text))
def is_list(text):return bool(LIST.fullmatch(_bare(text)))
def is_bill_photo(text):
    """'This is a reminder for a bill': about the picture sent just before."""
    return bool(_POINTS.fullmatch(_bare(text)))
def wants_bill(caption):return bool(_CAPTION.search(caption or ''))
def is_statement_photo(text):
    """'Import this statement': about the picture sent just before."""
    return wants_statement(text) and bool(_STATEMENT.fullmatch(_bare(text)))
def wants_statement(caption):return bool(re.search('匯入|對帳|(?:帳單|刷卡|信用卡|卡費)的?明細',caption or ''))
def is_receipt_photo(text):
    """'Record this receipt': about the picture sent just before."""
    return bool(_RECEIPT.fullmatch(_bare(text)))
def wants_receipt(caption):return bool(re.search('記帳|記一筆|發票|收據|明細|消費|花費',caption or ''))


def is_reminder(text):
    """Plain words only: whether something is an expense or a reminder is never left to a model."""
    text=normal(text)
    if _ASK.search(text) or _ASK_NOT.search(text):return True
    m=_REMEMBER.search(text)
    if not m:return False
    # 記得小館 250 is a dinner. Without a verb the sentence has to name a day, and what is to be paid.
    return bool(m[1]) or bool(_dates(_Rest(text),datetime(2000,1,1))) and bool(re.search('[繳付費稅租]',text) or not _amounts(text))


# ---------- the parts of a sentence ----------

def normal(text):
    text=unicodedata.normalize('NFKC',str(text or ''));text=re.sub(r'\s+',' ',text).strip()
    text=re.sub(r'(?<=\d) (?=[元塊圓])|(?<=[$¥€£]) (?=\d)','',text)   # 2,500 元
    return re.sub(r'(今|明|後)(早|晚)(?!餐|點|飯|宴)',lambda m:m[1]+'天'+('早上' if m[2]=='早' else '晚上'),text)


class _Rest:
    """The sentence. What was understood is taken out of it; what is left over is the name."""
    def __init__(self,text):self.text=text
    def take(self,pattern):
        m=re.search(pattern,self.text)
        if m:self.text=self.text[:m.start()]+' '+self.text[m.end():]
        return m
    def every(self,pattern):
        found=[]
        while m:=self.take(pattern):found.append(m)
        return found


@dataclass
class Reading:
    name:str=''
    amount:str|None=None
    currency:str='TWD'
    due:date|None=None
    repeat:str='none'
    anchor:int|None=None
    time:str|None=None        # None: not said
    days:tuple|None=None      # None: not said
    card:bool=False
    either:tuple=()           # 3 點 can be both of these
    missing:list=field(default_factory=list)   # date | month | time | name; `month`: the day (`anchor`) is known, but not of which month
    over:date|None=None       # the day that was named is in the past
    problem:str=''            # cannot be done at all; says why
    sure:bool=True            # False: something was left over that may matter


_PART='凌晨|清晨|早上|早晨|上午|中午|下午|傍晚|晚上|晚間|半夜'
_CLOCK=rf'(?:({_PART})\s*)?(?<!\d)(\d{{1,2}}):(\d{{2}})(?!\d)|(?:({_PART})\s*)?({N})\s*(?:點鐘|點|時(?!間|候))(半|整|[0-5]\d(?![\d元塊])分?|{CN}{{1,3}}(?=分|\D|$)(?![元塊萬千百])分?)?'
_ROUGH={'早上':'09:00','早晨':'09:00','上午':'09:00','中午':'12:00','下午':'15:00','傍晚':'18:00','晚上':'20:00','晚間':'20:00'}


def _clock(rest):
    """(HH:MM or None, the two it could be). A bare 3 點 is asked about; 8 點 and 15:00 are not."""
    m=rest.take(_CLOCK)
    if not m:
        m=rest.take(_PART);return (_ROUGH.get(m[0]),()) if m and m[0] in _ROUGH else (None,())
    part,written,after=(m[1],m[2],m[3]) if m[2] else (m[4],m[5],m[6] or '')
    hour=number(written);minute=30 if after=='半' else 0 if after in ('','整') else number(after.rstrip('分'))
    if hour is None or minute is None or hour>23 or minute>59:return None,()
    show=lambda h:f'{h:02d}:{minute:02d}'
    if part in ('下午','傍晚','晚上','晚間') and hour<12:return show(hour+12),()
    if part=='中午' and hour<3:return show(hour+12),()
    if part in ('凌晨','半夜') and hour==12:return show(0),()
    if part in ('晚上','晚間') and hour==12:return '23:59',()   # the end of that day
    if not part and 1<=hour<=6 and not written.startswith('0'):return None,(show(hour),show(hour+12))
    return show(hour),()


def _days(rest):
    found=set()
    for m in rest.every(rf'(?:[和跟與及]\s*)?(?:提前|提早|事前|前)\s*({N})\s*(天|日|個?{W})(?!{CN})'):found.add((number(m[1]) or 0)*(1 if m[2] in '天日' else 7))
    for m in rest.every(rf'({N})\s*(天|個?{W})\s*(?:以|之)?前'):found.add((number(m[1]) or 0)*(1 if m[2]=='天' else 7))
    if rest.take(r'(?:[和跟與及]\s*)?(?:當天|當日)\s*(?:也|都|再)?'):found.add(0)
    return tuple(sorted(found,reverse=True)) or None


_YEAR=r'(?:(今年|明年|後年)的?\s*)?'
_YEARS={'今年':0,'明年':1,'後年':2}
_MONTH=r'(這個?|本|下下個?|下個?)月的?\s*'
_TILL=r'\s*(?:(?:之前|以前|前)(?![往面後]))?'


def _month(word):return 2 if word.startswith('下下') else 1 if word.startswith('下') else 0


def _day(year,month,day):
    try:return date(year,month,day)
    except ValueError:return None


def _next(today,months,make):
    """The first real date of the coming months that `make(year,month)` gives and that is not over."""
    for n in range(months):
        y,m=today.year+(today.month-1+n)//12,(today.month-1+n)%12+1;day=make(y,m)
        if day and day>=today:return day


def _dates(rest,now):
    """[(date or None, day of the month to keep, whether the next one is meant when today is over, month)].
    The month is its number when no year was said (1/5), 0 when only a day was said (5 號, 月底), None when the date is complete."""
    today=now.date();out=[]
    def add(day,anchor=None,loose=False,month=None):out.append((day,anchor or (day.day if day else None),loose,month))
    for m in rest.every(rf'(?<!\d)(\d{{4}})\s*(?:年|/|-|\.)\s*(\d{{1,2}})\s*(?:月|/|-|\.)\s*(\d{{1,2}})(?!\d)\s*[日號]?{_TILL}'):add(_day(*(int(x) for x in m.groups())))
    for m in rest.every(rf'(?:民國\s*)?(?<!\d)(1\d{{2}})\s*(?:年|/|-|\.)\s*(\d{{1,2}})\s*(?:月|/|-|\.)\s*(\d{{1,2}})(?!\d)\s*[日號]?{_TILL}'):y,mo,d=(int(x) for x in m.groups());add(_day(y+1911,mo,d))
    def named(year,month,day):
        if not month or not day:return add(None)
        if year:return add(_day(today.year+_YEARS[year],month,day),day)
        add(next((x for y in range(today.year,today.year+5) if (x:=_day(y,month,day)) and x>=today),None),day,month=month)
    for m in rest.every(rf'{_YEAR}(?<![\d/])(\d{{1,2}})\s*/\s*(\d{{1,2}})(?![\d/]){_TILL}'):named(m[1],int(m[2]),int(m[3]))
    for m in rest.every(rf'{_MONTH}({N})\s*[號日]{_TILL}'):y,mo=today.year,today.month+_month(m[1]);add(_day(y+(mo-1)//12,(mo-1)%12+1,number(m[2]) or 0))
    for m in rest.every(rf'{_YEAR}({N})\s*月\s*({N})\s*[號日]{_TILL}'):named(m[1],number(m[2]),number(m[3]))
    for m in rest.every(rf'{_YEAR}(?<!\d)(\d{{1,2}})\s*月\s*(\d{{1,2}})(?![\d元塊]){_TILL}'):named(m[1],int(m[2]),int(m[3]))
    for m in rest.every(rf'{_YEAR}({N})\s*月\s*底{_TILL}'):
        month=number(m[2]);last=lambda y:on_day(y,month,31)
        add(None if not month or month>12 else last(today.year+_YEARS[m[1]]) if m[1] else last(today.year) if last(today.year)>=today else last(today.year+1),31,month=None if m[1] else month)
    for m in rest.every(rf'(?:(這個?|本|下下個?|下個?)?月)\s*底{_TILL}'):add(on_day(today.year,today.month+_month(m[1] or ''),31),31,month=None if m[1] else 0)
    for m in rest.every(rf'(今年|明年)?年?底{_TILL}(?<=[年底前])') if re.search(r'年\s*底',rest.text) else []:add(date(today.year+_YEARS.get(m[1],0),12,31),31)
    for m in rest.every(rf'({N}|半)\s*個月\s*(?:之後|以後|後)'):n=number(m[1]);add(on_day(today.year,today.month+n,today.day) if n else None)
    for m in rest.every(rf'({N})\s*個?{W}\s*(?:之後|以後|後)'):add(today+timedelta(days=7*(number(m[1]) or 0)))
    for m in rest.every(rf'({N})\s*(?:天|日)\s*(?:之後|以後|後)'):add(today+timedelta(days=number(m[1]) or 0))
    for m in rest.every(rf'(今天|今日|明天|明日|大後天|後天){_TILL}'):add(today+timedelta(days={'今':0,'明':1,'大':3,'後':2}[m[1][0]]))
    for m in rest.every(rf'(?:(下下|下|這|本)\s*個?\s*)?{W}\s*([{WEEKDAY}天]){_TILL}'):
        wanted=WEEKDAY.index(m[2].replace('天','日'))
        if m[1]:
            day=today-timedelta(days=today.weekday())+timedelta(days=wanted+7*(m[1].count('下')));add(day if day>=today else None)
        else:add(today+timedelta(days=(wanted-today.weekday())%7),loose=True)
    for m in rest.every(rf'(?<![\d/月年第])({N})\s*號(?!\s*[店樓線館倉車門機碼出])(?:\s*{_TILL})?|(?<![\d/月年第])(\d{{1,2}})\s*日(?!\s*[遊票圓元幣])(?:\s*{_TILL})?'):
        n=number(m[1] or m[2]);out.append((_next(today,14,lambda y,mo:_day(y,mo,n or 0)),n,True,0))
    return out


_AMOUNT=re.compile(r'(?<![\dA-Za-z./第-])(?:NT\$|US\$|HK\$|[$¥€£]|(?:'+quick_entry.CODES+r')\s?)?\d[\d,]*(?:\.\d{1,2})?(?:萬|千)?(?:元|塊錢?|圓|'+quick_entry.CODES+r')?(?![\dA-Za-z/-])(?!\s*[張盒個瓶份本次片包顆位人杯袋台支件期條罐天月年週點號日樓歲])')
_CN_AMOUNT=re.compile(r'[零〇一二兩三四五六七八九十百千萬]*[百千萬][零〇一二兩三四五六七八九十百千萬]*(?:元|塊錢?|圓)?|[一二兩三四五六七八九十]+(?:元|塊錢?|圓)')


def _amounts(text):
    """[(as written, amount, currency)]: the marked one (元, $) when there is one, else all that could be it."""
    text=quick_entry.clean(text);found=[]
    for m in _AMOUNT.finditer(text):
        money=quick_entry.amount_of(re.sub(r'\s|錢','',m[0]))
        if money:found.append((m[0],money[0],money[1] or 'TWD',bool(re.search(r'[元塊圓$¥€£]|'+quick_entry.CODES,m[0]))))
    for m in _CN_AMOUNT.finditer(text):
        value=money_words(re.sub(r'元|塊錢?|圓','',m[0]))
        if value:found.append((m[0],f'{value}.00','TWD',bool(re.search('[元塊圓]',m[0]))))
    marked=[x for x in found if x[3]];return marked if len(marked)==1 else found


_COMMAND=re.compile(r'^/\w+(?:@\w+)?\s*')
_TRIGGER=r'(?:請|麻煩)?(?:幫我|替我)?(?:設定?|加|新增|建立)?(?:一?[個則])?提醒(?!事項|鈴|器)\s*(?:一下|我們?|大家)?(?:一下)?|(?:請|到時候?)?(?:記得|別忘了?|不要忘(?:記|了)?|勿忘)|(?:請|到時候?)?(?:叫我|通知我)'
_FILLER=r'到期日?|截止日?|最後期限|期限|繳款日|之前|以前|(?:應繳)?(?:總金額|金額|總額|總共|共計)'
_LEFT=re.compile(rf'大概|大約|左右|應該|好像|可能|每|{W}|月底|月初|月中|年初|年中|年底|下個?月|過年|連假|[早晚]上|[上下]午|中午|{N}\s*(?:號|點|個月)|\d\s*天|之後|以後')
_CARD=re.compile(r'信用卡|卡費|卡款|卡(?=扣款|繳款|帳單|$)|刷卡')
_UNSUPPORTED=rf'每\s*(?:{N}\s*(?:個月|個?{W}|年|天)|季|半年|天|日|個?工作日|個?小時)|每隔|隔[週周]|天天|平日'
_END=r'(?:\s*的?\s*(?:(底|最後一?天)|((?:頭一?|第一)天)))?'
_TWO=r'(?:每\s*(?:(?:兩|二|2)\s*個|兩)\s*月|(?<!\d)(?:兩|二|2)\s*個月(?!\s*(?:之?後|以後|之?內|之?前|以前))(?=.{0,12}?[一1]\s*[次期])|每\s*隔\s*(?:一|1)\s*個月|每?\s*隔月)'+_END
_ODD=r'(?:每\s*個?\s*|逢\s*)*(?:(?<![簡訂帳費款保傳菜名])([單奇])|[雙偶])\s*數?\s*月(?![刊票卡曆])\s*份?'+_END   # not 帳單月底

ONE_DATE='這句話裡有不只一個日期。請一次設定一個，例如：1/5 繳國泰卡費，前 2 天提醒我'


def _name(text):
    text=re.sub(r'(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])','',re.sub(r'[,，;；。!！~～:：、()（）「」]+',' ',text)).strip()
    text=re.sub(r'\s+',' ',text)
    before=None
    while before!=text:
        before=text;text=re.sub(r'^(?:我們?|要|得|去|請|幫我|的|在|於|到|是|了|那個?|這個?|前|也|都|再|會)+(?=.)|(?:要|的|了|喔|哦|啦|吧|呢|啊|唷|謝謝|感謝|前|時候?|我|是|在)$','',text).strip()
    return text


def pay_for(name):
    """繳房租 → 房租, 房租要繳 → 房租; 繳 alone stays."""
    short=re.sub(r'^(?:繳交|繳納|繳|付|支付)(?:掉|清)?\s*|(?<![扣代補])要?繳$','',name);return short if len(short)>1 else name


def read(text,now):
    """Everything the sentence says. `now`: local time, with or without a time zone."""
    now=now.replace(tzinfo=None);today=now.date();text=_COMMAND.sub('',normal(text));r=Reading();rest=_Rest(text)
    if m:=rest.take(rf'({N}|半)\s*個?\s*(小時|鐘頭|分鐘)\s*(?:之後|以後|後)'):   # 半小時後提醒我關火
        n=.5 if m[1]=='半' else number(m[1]) or 0;when=now+timedelta(**{'minutes' if m[2]=='分鐘' else 'hours':n});r.due,r.anchor,r.time,r.days=when.date(),when.day,f'{when:%H:%M}',(0,)
        rest.every(_TRIGGER);r.name=pay_for(_name(rest.text));r.missing=[] if r.name else ['name'];return r
    r.days=_days(rest)
    if r.days and max(r.days)>MAX_DAYS:r.problem=f'最多提前 {MAX_DAYS} 天提醒。'
    m,odd=rest.take(_TWO),rest.take(_ODD);two=bool(m or odd);day=next((d for x,at in ((m,1),(odd,2)) if x for d,n in ((31,at),(1,at+1)) if x[n]),None)   # 每兩個月, 隔月; 單月 and 雙月 say which months as well
    if re.search(_UNSUPPORTED,rest.text):r.problem='重複的提醒目前可以設定每週、每月、每兩個月或每年。例如：每個月 5 號提醒我繳房租'
    if two:r.repeat='bimonthly'
    elif rest.take(r'每\s*個?\s*月\s*的?\s*(?:月底|底|最後一?天)'):r.repeat,r.anchor,r.due='monthly',31,first_from(today,'monthly',31)
    elif rest.take(r'每\s*個?\s*月\s*的?\s*(?:頭一?|第一)天'):r.repeat,r.anchor,r.due='monthly',1,first_from(today,'monthly',1)
    elif rest.take(rf'每\s*一?\s*個?\s*(?={W})'):r.repeat='weekly'
    elif rest.take(r'每\s*一?\s*個?\s*月\s*的?|按月|月月'):r.repeat='monthly'
    elif rest.take(r'每\s*一?\s*年\s*的?'):r.repeat='yearly'
    if r.repeat!='none':rest.take(r'(?<![第下\d])[一1]\s*[次期]')   # 兩個月一次, 每年一次
    r.time,r.either=_clock(rest);late=(r.time or DEFAULT_TIME)<=f'{now:%H:%M}'
    if two:_two(r,rest,now,day,odd and (1 if odd[1] else 2),late)
    found=_dates(rest,now) if not r.due and not two else []
    if r.repeat=='monthly':found=_one(found)
    if len(found)>1:r.problem=r.problem or ONE_DATE
    elif found:
        r.due,r.anchor,loose,_=found[0]
        if not r.due and r.repeat!='none' and r.anchor and r.anchor<=31 and r.repeat=='monthly':r.due=first_from(today,'monthly',r.anchor)
        if r.due and r.repeat=='monthly' and loose:r.due=first_from(today,'monthly',r.anchor)   # the 31st is also the 30th in a short month
        if r.due and r.due<today:r.over,r.due=r.due,None
        if r.due==today and late:   # today is over for this
            if r.repeat!='none':r.due=following(r.due,r.repeat,r.anchor)
            elif loose:r.due=r.due+timedelta(days=7) if re.search(W,text) else _next(today+timedelta(days=1),14,lambda y,m:_day(y,m,r.anchor))
            elif not [x for x in r.either if x>f'{now:%H:%M}']:r.missing.append('time');r.time=None;r.either=()
    elif not two and r.repeat=='none' and [x for x in (r.time,*r.either) if x and x>f'{now:%H:%M}']:r.due,r.anchor=today,today.day   # 下午五點: the next one is today's
    if r.due==today and r.either:r.time,r.either=next(x for x in r.either if x>f'{now:%H:%M}'),()   # 3 點, said at noon
    if r.repeat=='weekly' and r.due and not re.search(W,text):r.due=None
    if not r.due:r.missing.insert(0,'month' if two and r.anchor else 'date')
    if r.either and 'time' not in r.missing:r.missing.append('time')
    rest.every(_TRIGGER);rest.every(_FILLER)
    if r.repeat!='none':
        rest.take(r'(?:下|第)\s*一?\s*[次期]\s*(?:是|在)?');rest.every(r'(?:^|(?<=\s))(?:從|自|開始|起)(?=[\s,，、]|$)')
    money=_amounts(rest.text);left=quick_entry.clean(rest.text)
    if len(money)==1:left=left.replace(money[0][0],' ',1);r.amount,r.currency=money[0][1:3]
    name=_name(left);r.card=bool(_CARD.search(name));r.name=pay_for(name)[:100]
    if not r.name:r.missing.append('name')
    r.sure=not r.problem and len(money)<=1 and len(r.name)<=20 and r.name.count(' ')<=2 and not _LEFT.search(r.name)
    if r.days is None and r.repeat=='weekly':r.days=(0,)   # something of every week needs no early notice
    return r


def _one(found):
    """每兩個月15號 … 下次2/15: the day of the month and the next date are one date when they fit together."""
    bare=[x for x in found if x[3]==0];named=[x for x in found if x[3]!=0]
    if len(bare)==len(named)==1 and (d:=named[0][0]) and bare[0][1] and on_day(d.year,d.month,bare[0][1])==d:return [(d,bare[0][1],False,named[0][3])]
    return found


def _two(r,rest,now,day,month,late):
    """Every two months: which day, and whether of the odd or the even months. The second is asked for, never guessed."""
    today=now.date();found=_one(_dates(rest,now));r.anchor=day
    if day and len(found)==1 and found[0][0]==on_day(found[0][0].year,found[0][0].month,day):r.due=found[0][0];found=[]   # 每兩個月的月底，下次 1/31
    if len(found)>1 or found and day:r.problem=r.problem or ONE_DATE;return
    if found:
        due,r.anchor,loose,said=found[0]
        if said==0:r.due=None
        elif said and due:r.due=two_monthly(today,said,r.anchor)
        elif said or loose:r.anchor=None   # a day of the week is not a day of the month
        else:
            r.due=due
            while r.due and r.due<today:r.due=following(r.due,r.repeat,r.anchor)   # the last time was named: on from there
        if r.due and month and (r.due.month-month)%2:r.due=r.anchor=None   # 單月 8/5
        if r.anchor and not 1<=r.anchor<=31:r.anchor=None
    if month and r.anchor and not r.due:r.due=first_from(today,r.repeat,r.anchor,month)
    if r.due==today and late:r.due=following(r.due,r.repeat,r.anchor)


def parts(text,now,**given):
    """What a model picked out of a sentence, worked out by the same rules."""
    said=[given.get(k) or '' for k in ('repeat','date','time','days')]
    if not re.search(f'每|按月|月月|{_TWO}|{_ODD}',said[0]):said[0]=''
    said=[x for i,x in enumerate(said) if x and not any(x in y and (x!=y or j<i) for j,y in enumerate(said) if j!=i)]   # the same words twice are one date
    r=read(' '.join(said),now)
    r.name=(given.get('name') or '').strip()[:100];money=_amounts(given.get('amount') or '')
    r.amount,r.currency=(money[0][1],money[0][2]) if len(money)==1 else (None,'TWD')
    r.card=bool(_CARD.search(r.name));r.missing=[x for x in r.missing if x!='name']+([] if r.name else ['name']);return r


# ---------- answers to one question ----------

def answer_date(text,now,repeat='none'):
    """A date and nothing else, or None: anything more is a new message and not the answer. Of something of every two
    months the answer may be a day only: then `missing` says that the month is still open."""
    r=read(text,now)
    if repeat=='bimonthly' and r.repeat=='none' and not r.problem:r=read('每兩個月 '+text,now)
    return r if (r.due or 'month' in r.missing) and r.name=='' and not r.amount and not r.problem else None


def answer_month(text,now,anchor):
    """(date, day of the month) for 1 月, 一月份, 下個月, 單月 or a whole date; None when it is something else."""
    text=re.sub(r'\s','',normal(text));today=now.date();m=re.fullmatch(rf'(?:下一?[次期]是?)?(?:({N})(?:月份?)?|(這個?|本|下下個?|下個?)月|([單奇])數?月|([雙偶])數?月)',text)
    if not m:r=answer_date(text,now,'bimonthly');return (r.due,r.anchor) if r and r.due else None
    if m[2]:return on_day(today.year,today.month+_month(m[2]),anchor),anchor
    if m[3] or m[4]:return first_from(today,'bimonthly',anchor,1 if m[3] else 2),anchor
    month=number(m[1]);return (two_monthly(today,month,anchor),anchor) if month and month<=12 else None


def answer_time(text):
    rest=_Rest(normal(text));at,either=_clock(rest);return (at,either) if (at or either) and not _name(rest.text) else (None,())


def answer_amount(text):
    text=normal(text);found=_amounts(text)
    return found[0][1:3] if len(found)==1 and not _name(quick_entry.clean(text).replace(found[0][0],'',1)) else None


# ---------- what is printed on a bill ----------

def printed_date(text,today,back=timedelta(days=45),ahead=timedelta(days=90)):
    """115/01/05, 2027年1月5日, 民國115年1月5日 or 01/05, the one closest to today; None when none is near enough."""
    text=re.sub(r'\s+','',normal(text));m=re.search(r'(\d{2,4})(?:年|/|-|\.)(\d{1,2})(?:月|/|-|\.)(\d{1,2})',text)
    if m:y,mo,d=(int(x) for x in m.groups());found=[_day(y+1911 if y<1000 else y,mo,d)]
    elif m:=re.fullmatch(r'(\d{3})(\d{2})(\d{2})|(\d{4})(\d{2})(\d{2})',text):y,mo,d=(int(x) for x in m.groups() if x);found=[_day(y+1911 if y<1000 else y,mo,d)]
    elif m:=re.search(r'(\d{1,2})(?:月|/|-)(\d{1,2})',text):found=[_day(today.year+n,int(m[1]),int(m[2])) for n in (0,1,-1)]
    else:found=[]
    near=[d for d in found if d and today-back<=d<=today+ahead]
    return min(near,key=lambda d:abs((d-today).days)) if near else None


def printed_amount(text):
    """(amount, currency) or None. Nothing to pay is an amount as well."""
    from ..ledger.normalize import parse_amount
    text=re.sub(r'\s|新[臺台]幣|TWD','',normal(text),flags=re.I)
    if re.fullmatch(r'(?:NT)?\$?0(?:\.0+)?元?',text,re.I):return '0.00','TWD'
    try:amount,currency,negative=parse_amount(text)
    except ValueError:return None
    return None if negative else (f'{amount:.2f}',currency)
