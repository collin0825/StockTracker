"""Reads what the two exchanges publish after the close, for any day, and keeps it once.

TWSE T86 and the TPEx page of the same name both take a date. Every answer is checked before it is stored: it has to
be about the day that was asked for, and the three kinds of institutions have to add up to the published total.
"""
from datetime import timedelta
from zoneinfo import ZoneInfo
from sqlalchemy import or_
from sqlalchemy.dialects.postgresql import insert
from ... import connectors
from ...data import number,parse_date
from ...db import now
from ...sector_analysis import institutional_row
from .models import InstitutionalTrade as T

HISTORY={'twse_institutional_history':'TWSE','tpex_institutional_history':'TPEX'}   # adapter → market
FRESH=7                 # days in which "no data" still means "not published yet, or a holiday"
WRONG=0.01              # share of rows that may not add up before the whole day is refused
KEYS=('foreign_net','trust_net','dealer_net','total_net')
# The columns of the TPEx page repeat the same three names for each group, so the position decides.
TPEX=['代號','名稱']+['買進股數','賣出股數','買賣超股數']*7+['三大法人買賣超股數合計']
TPEX_AT={'foreign_net':10,'trust_net':13,'dealer_net':22,'total_net':23}


def _numbers(row):
    """The four numbers, or None when one is missing: unknown is not zero."""
    return None if any(row.get(k) is None for k in KEYS) else {k:int(row[k]) for k in KEYS}


def twse_rows(data):
    out={}
    for values in data.get('data',[]):
        row=dict(zip(data['fields'],values));net=institutional_row(row,'TWSE')
        out[str(row.get('證券代號','')).strip()]=_numbers({'foreign_net':net['foreign_net_shares'],'trust_net':net['trust_net_shares'],'dealer_net':net['dealer_net_shares'],'total_net':net['total_net_shares']})
    return out


def tpex_rows(table):
    fields=[str(x).replace(' ','') for x in table.get('fields',[])]
    if fields!=TPEX:raise ValueError('上櫃三大法人的欄位和預期不同，未寫入')
    return {str(v[0]).strip():_numbers({k:number(v[i]) for k,i in TPEX_AT.items()}) for v in table.get('data',[])}


def store(db,market,day,rows,source_id):
    """Upsert one day. Returns how many rows are new or were corrected by the exchange."""
    if day>now().astimezone(ZoneInfo('Asia/Taipei')).date():raise ValueError('拒絕未來日期的法人資料')
    rows={code:row for code,row in rows.items() if connectors.supported_code(code)}
    wrong=[code for code,x in rows.items() if x is None or x['foreign_net']+x['trust_net']+x['dealer_net']!=x['total_net']]
    if len(wrong)>max(1,len(rows)*WRONG):raise ValueError(f'三大法人的合計對不起來（{len(wrong)} 檔），這一天沒有寫入')
    stamp=now();lines=[{'instrument_id':f'{market}:{code}','date':day,**x,'source':source_id,'ingested_at':stamp} for code,x in rows.items() if x]
    count=0
    for i in range(0,len(lines),1000):
        new=insert(T).values(lines[i:i+1000]);new=new.on_conflict_do_update(index_elements=['instrument_id','date'],set_={k:new.excluded[k] for k in (*KEYS,'source','ingested_at')},
            where=or_(*(getattr(T,k)!=new.excluded[k] for k in KEYS)))
        count+=len(db.execute(new.returning(T.instrument_id)).all())
    return count


def sync_day(db,source,payload):
    """One day of one market. An empty answer is only accepted for the last days."""
    if not payload.get('date'):raise ValueError('法人歷史由歷史計畫指定日期')
    day=parse_date(payload['date']);market=HISTORY[connectors.config_adapter(source)];rows={}
    if market=='TWSE':
        data=connectors.fetch(source,{'response':'json','selectType':'ALLBUT0999','date':day.strftime('%Y%m%d')}).json()
        if data.get('stat')=='OK':
            if parse_date(data.get('date'))!=day:raise ValueError('上市法人資料的日期不符，未寫入')
            rows=twse_rows(data)
        elif '沒有符合' not in str(data.get('stat','')):raise ValueError('上市法人資料未正常回覆，請稍後重試')
    else:
        data=connectors.fetch(source,{'type':'Daily','sect':'EW','response':'json','date':day.strftime('%Y/%m/%d')}).json()
        if str(data.get('stat','')).lower()!='ok' or not data.get('tables'):raise ValueError('上櫃法人資料未正常回覆，請稍後重試')
        if parse_date(data.get('date'))!=day:raise ValueError('上櫃法人資料的日期不符，未寫入')
        rows=tpex_rows(data['tables'][0]) if data['tables'][0].get('data') else {}
    if not rows and day<now().astimezone(ZoneInfo('Asia/Taipei')).date()-timedelta(days=FRESH):raise ValueError(f'來源沒有 {day} 的三大法人資料')
    return store(db,market,day,rows,source.id) if rows else 0


def keep_daily(db,market,payloads,source_id):
    """The rows of the daily update (one day, as published) next to the versions that reports use."""
    days={}
    for p in payloads:
        row={str(k).strip():v for k,v in p.items()};code=str(row.get('證券代號') or row.get('SecuritiesCompanyCode') or '').strip()
        try:day=parse_date(row.get('date') or row.get('Date'))
        except (ValueError,TypeError):continue
        net=institutional_row(p,market);days.setdefault(day,{})[code]=_numbers({'foreign_net':net['foreign_net_shares'],'trust_net':net['trust_net_shares'],'dealer_net':net['dealer_net_shares'],'total_net':net['total_net_shares']})
    return sum(store(db,market,day,rows,source_id) for day,rows in days.items())
