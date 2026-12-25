"""Credit-card / bank statement import and reconciliation: the rows of a CSV file, or those read from a PDF or a photo.

A statement line matches an existing transaction when the amount is identical, the
date is within ±N days, and the merchant names are similar enough. Wallet names and
statement descriptions often differ (7-ELEVEN vs 統一超商), so a lone exact-amount
candidate within one day is also accepted. Each transaction matches at most one line.

A purchase in a foreign currency is billed in TWD at the card's own rate. Such a line matches
a purchase whose value at that day's board rate is close to it, and what was billed replaces
the estimate, so spending, budgets and balances agree with the bank.

A payment line matches a transfer to this card that is already in the ledger (typed in, or recorded with
已繳 in a reminder): the same amount, a few days apart. Otherwise the card would be paid twice.

A line that was imported before is left out, also when it now comes from another kind of file: a PDF, a photo and a CSV of
one statement do not spell a shop in the same way.
"""
import csv
import hashlib
import io
import re
from datetime import date,datetime,time,timedelta
from decimal import Decimal
from difflib import SequenceMatcher
from zoneinfo import ZoneInfo
from sqlalchemy import select
from ...db import now
from .models import LedgerTransaction,LedgerAccount,StatementImport,StatementLine
from .normalize import parse_amount,normalize_merchant
from .dedupe import fingerprint
from ..wealth import fx

TZ=ZoneInfo('Asia/Taipei')
DATE_HEADERS=('消費日','交易日','交易日期','消費日期','日期','date','transaction date','posted date','入帳日','入帳日期')
DESC_HEADERS=('消費明細','交易說明','說明','摘要','商店名稱','特店名稱','消費地點','description','merchant','details','備註')
AMOUNT_HEADERS=('新臺幣金額','新台幣金額','台幣金額','臺幣金額','消費金額','交易金額','金額','amount','twd amount')
PAYMENT_WORDS=('繳款','扣繳','自動扣款','自扣','轉帳繳','繳納','payment','感謝您')
MAX_ROWS=2000
SPELLING=.6     # how alike two spellings of one shop are, on the same day with the same amount
PAYMENT_DAYS=5   # until a transfer appears on the statement, over a long weekend
BILLED=(Decimal('0.97'),Decimal('1.05'))  # against the board rate: the card's rate, the later day it takes, and a fee of about 1.5 %


def pick(headers,candidates,override=None):
    if override:
        if override not in headers:raise ValueError(f'找不到欄位：{override}')
        return override
    lowered={h.strip().lower():h for h in headers}
    for name in candidates:
        for key,original in lowered.items():
            if key==name.lower():return original
    for name in candidates:
        for key,original in lowered.items():
            if name.lower() in key:return original
    return None


def parse_date(value):
    text=str(value or '').strip()
    if not text:raise ValueError('日期為空')
    m=re.match(r'^(\d{2,4})[/\-.年](\d{1,2})[/\-.月](\d{1,2})',text)
    if not m:raise ValueError(f'日期格式無法辨識：{text[:20]}')
    y,mo,d=(int(x) for x in m.groups())
    if y<300:y+=1911  # ROC year, e.g. 115/12/03
    return date(y,mo,d)


def read_rows(csv_text,mapping=None,currency='TWD'):
    mapping=mapping or {}
    text=csv_text.lstrip('\ufeff')
    sample=text[:4096]
    try:dialect=csv.Sniffer().sniff(sample,delimiters=',;\t')
    except csv.Error:dialect=csv.excel
    reader=csv.reader(io.StringIO(text),dialect)
    rows=[r for r in reader if any(c.strip() for c in r)]
    # Bank exports often carry a title block; the header is the first row naming a date column.
    header_index=next((i for i,r in enumerate(rows[:15]) if pick(r,DATE_HEADERS,mapping.get('date')) and pick(r,AMOUNT_HEADERS,mapping.get('amount'))),None)
    if header_index is None:raise ValueError('找不到日期與金額欄位；請在欄位對應指定欄名')
    headers=[h.strip() for h in rows[header_index]]
    cols={'date':pick(headers,DATE_HEADERS,mapping.get('date')),'description':pick(headers,DESC_HEADERS,mapping.get('description')),'amount':pick(headers,AMOUNT_HEADERS,mapping.get('amount'))}
    body=rows[header_index+1:]
    if len(body)>MAX_ROWS:raise ValueError(f'單次最多匯入 {MAX_ROWS} 筆')
    index={k:headers.index(v) for k,v in cols.items() if v}
    out=[];errors=[]
    for n,row in enumerate(body,start=header_index+2):
        try:
            values=lambda key:row[index[key]].strip() if key in index and index[key]<len(row) else ''
            amount,row_currency,negative=parse_amount(values('amount'),currency)
            desc=values('description')
            out.append({'line':n,'date':parse_date(values('date')),'description':desc,'amount':amount,'currency':row_currency,'negative':negative})
        except ValueError as exc:errors.append({'line':n,'error':str(exc)})
    return out,errors,cols


def is_payment(description,negative):
    """Money that reached the card, not a purchase that was given back."""
    return bool(negative) and any(w in str(description).lower() for w in PAYMENT_WORDS)


def similarity(a,b):
    a,b=(normalize_merchant(x).replace('臺','台') for x in (a,b))
    if not a or not b:return 0.0
    if a in b or b in a:return max(.8,SequenceMatcher(None,a,b).ratio())
    return SequenceMatcher(None,a,b).ratio()


def line_fingerprint(account_id,row,occurrence):
    raw='|'.join([account_id,row['date'].isoformat(),f"{row['amount']:.2f}",str(row['negative']),normalize_merchant(row['description']),str(occurrence)])
    return hashlib.sha256(raw.encode()).hexdigest()


def best(candidates,row,value=lambda c:None):
    """(similarity, days apart, transaction) of the one this line is about, or None."""
    off=lambda c:abs(value(c)/row['amount']-1) if value(c) else 0
    scored=sorted(((similarity(c.merchant_raw,row['description']),abs((c.occurred_at.astimezone(TZ).date()-row['date']).days),off(c),c) for c in candidates),key=lambda x:(-x[0],x[1],x[2]))
    if scored and (scored[0][0]>=.45 or (len(scored)==1 and scored[0][1]<=1)):return scored[0][0],scored[0][1],scored[0][3]


def imported_before(db,account_id,batch_id,fp,row,direction,used):
    """The line of an earlier import this row repeats, or None. Every line answers for one row only."""
    L=StatementLine;same=[x for x in db.scalars(select(L).where(L.account_id==account_id,L.import_id!=batch_id,L.occurred_on==row['date'],L.amount==row['amount'],L.direction==direction,L.status!='already_imported').order_by(L.id)) if x.id not in used]
    return next((x for x in same if x.fingerprint==fp),None) or max((x for x in same if similarity(x.description,row['description'])>=SPELLING),key=lambda x:similarity(x.description,row['description']),default=None)


def import_statement(db,account_id,csv_text='',filename='',mapping=None,window_days=3,*,space_id,user_id,rows=None,detail=None):
    """`rows` instead of `csv_text`: [{line, date, description, amount, currency, negative}], already read."""
    account=db.get(LedgerAccount,account_id)
    if not account or account.space_id!=space_id:raise ValueError('帳戶不存在')
    rows,errors,cols=read_rows(csv_text,mapping,account.currency) if rows is None else (rows,[],{})
    batch=StatementImport(space_id=space_id,account_id=account_id,filename=filename[:200],rows=len(rows),detail={'columns':cols,'errors':errors[:50],**(detail or {})})
    db.add(batch);db.flush()
    seen={};consumed=set();repeated=set();created_ids=[];results=[]
    window=timedelta(days=window_days)
    for row in rows:
        key=(row['date'],row['amount'],row['negative'],normalize_merchant(row['description']))
        seen[key]=seen.get(key,0)+1
        fp=line_fingerprint(account_id,row,seen[key])
        status='created';tx_id=None;score=None;billed=None
        paying=is_payment(row['description'],row['negative'])
        direction='transfer' if paying else 'income' if row['negative'] else 'expense'
        before=imported_before(db,account_id,batch.id,fp,row,direction,repeated)
        if before:status='already_imported';repeated.add(before.id)
        else:
            start=datetime.combine(row['date']-window,time.min,TZ);end=datetime.combine(row['date']+window,time.max,TZ)
            T=LedgerTransaction;open_ones=select(T).where(T.space_id==space_id,T.is_reconciled.is_(False),T.direction==direction,T.occurred_at>=start,T.occurred_at<=end,(T.account_id==account_id)|(T.account_id.is_(None)),T.id.not_in(consumed))
            if paying:
                days=lambda t:abs((t.occurred_at.astimezone(TZ).date()-row['date']).days);wide=timedelta(days=max(PAYMENT_DAYS,window_days));arrived=(T.amount==row['amount'])&(T.currency==row['currency'])|(T.counter_amount==row['amount'])&(row['currency']==account.currency)
                paid=db.scalars(select(T).where(T.space_id==space_id,T.is_reconciled.is_(False),T.direction=='transfer',T.counter_account_id==account_id,arrived,T.occurred_at>=datetime.combine(row['date']-wide,time.min,TZ),T.occurred_at<=datetime.combine(row['date']+wide,time.max,TZ),T.id.not_in(consumed)))
                near=sorted(paid,key=lambda t:(days(t),t.created_at));match=(1.0,days(near[0]),near[0]) if near else None
            else:match=best(db.scalars(open_ones.where(T.amount==row['amount'],T.currency==row['currency'])),row)
            if not match and not paying and row['currency']==account.currency==fx.BASE:
                worth={};low,high=BILLED
                for c in db.scalars(open_ones.where(T.currency!=fx.BASE)):
                    value=c.amount_twd if c.amount_twd is not None else fx.convert(db,c.amount,c.currency,fx.BASE,fx.local_day(c.occurred_at))
                    if value and low<=row['amount']/value<=high:worth[c]=value
                match=best(worth,row,worth.get)
                if match:
                    tx=match[2];billed={'amount':str(tx.amount),'currency':tx.currency,'estimated':str(worth[tx])}
                    tx.raw_payload={**(tx.raw_payload or {}),'estimated_twd':str(worth[tx])};tx.amount_twd=row['amount']
            if match:
                score,_,tx=match;status='matched';tx_id=tx.id;consumed.add(tx.id)
                tx.is_reconciled=True;tx.updated_at=now()
                if not paying:tx.account_id=tx.account_id or account_id   # where a payment came from, the card does not know
            else:
                occurred=datetime.combine(row['date'],time(12,0),TZ)
                norm=normalize_merchant(row['description'])
                tx=LedgerTransaction(space_id=space_id,account_id=None if paying else account_id,counter_account_id=account_id if paying else None,
                    occurred_at=occurred,amount=row['amount'],direction=direction,currency=row['currency'],
                    amount_twd=None if row['currency']==fx.BASE else fx.convert(db,row['amount'],row['currency'],fx.BASE,row['date']),merchant_raw=row['description'][:500],merchant_norm=norm,
                    source='import',status='pending',is_reconciled=True,created_by=user_id,dedupe_hash=fingerprint(space_id,row['amount'],norm,'',direction),raw_payload={'import_id':batch.id,'line':row['line']})
                db.add(tx);db.flush();tx_id=tx.id
                status='payment' if paying else 'created'
                if not paying:created_ids.append(tx.id)
        line=StatementLine(import_id=batch.id,account_id=account_id,fingerprint=fp,occurred_on=row['date'],description=row['description'][:500],amount=row['amount'],direction=direction,status=status,transaction_id=tx_id,match_score=round(score,3) if score is not None else None)
        db.add(line);db.flush()
        if tx_id:
            tx=db.get(LedgerTransaction,tx_id)
            if tx and not tx.statement_line_id:tx.statement_line_id=line.id
        results.append({'line':row['line'],'date':row['date'].isoformat(),'description':row['description'],'amount':str(row['amount']),'direction':direction,'status':status,'transaction_id':tx_id,'score':round(score,3) if score is not None else None,'billed':billed,'known_as':db.get(LedgerTransaction,tx_id).merchant_raw if status=='matched' else None})
    batch.matched=sum(r['status']=='matched' for r in results)
    batch.created=sum(r['status'] in ('created','payment') for r in results)
    batch.skipped=sum(r['status']=='already_imported' for r in results)
    return batch,results,created_ids,errors
