import calendar
import json
import re
import ssl
import os
import socket
import ipaddress
import time
import logging
from datetime import datetime,timedelta,timezone
from urllib.parse import urljoin,urlparse
from zoneinfo import ZoneInfo
import httpx
import feedparser
import truststore
from bs4 import BeautifulSoup
from dotenv import dotenv_values
from pathlib import Path
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from .config import settings
from .db import transaction,now
from .models import Source,Fact,Event,TradingDay,Instrument,Bar
from .data import digest,number,parse_date,save_bar,upsert_instrument


def client():
    # Use OS trust roots on macOS too; never turn off certificate verification.
    logging.getLogger('httpx').setLevel(logging.WARNING)
    logging.getLogger('httpcore').setLevel(logging.WARNING)
    return httpx.Client(timeout=settings().request_timeout,follow_redirects=True,verify=truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT),headers={'User-Agent':'TaiwanStockResearch/0.1 personal-research'})


def api_key(ref):
    if not ref:return ''
    from .credentials import read_secret
    stored=read_secret(ref)
    if stored:return stored
    value=os.environ.get(ref,'') or getattr(settings(),ref.lower(),'')
    if value:return value
    for file in [Path('.env'),Path('../.env')]:
        if file.is_file():
            value=dotenv_values(file).get(ref,'')
            if value:return value
    return ''


# Filled day by day or month by month from the history plan; an ordinary update of all sources leaves them out.
HISTORY=('twse_history','tpex_history','twse_bulk_history','tpex_bulk_history','twse_institutional_history','tpex_institutional_history')
ADAPTERS=['finmind_night','twse_institutional_history','tpex_institutional_history','twse_bulk_history','tpex_bulk_history','twse_latest','tpex_latest','twse_institutional','twse_institutional_summary','tpex_institutional_summary','tpex_history','taiex','taiex_latest','taiex_stats','twse_profile','tpex_profile','twse','tpex','twse_history','twse_calendar','twse_revenue','tpex_revenue','twse_announcements','tpex_announcements','finmind','alpha_vantage','fred','sec','gdelt','rss','html','json_bars','json_events','json_facts']


def validate_source_url(url,resolve=False,extra=None,setting='DATA_EXTRA_HOSTS',what='資料來源'):
    """Public HTTP(S) hosts only; private ones must be named in `setting`. Also used for MCP servers."""
    p=urlparse(url);private=f'內網主機需先設定 {setting}'
    if p.scheme not in ('https','http') or not p.hostname or p.username or p.password or p.fragment:
        raise ValueError(what+'需使用沒有嵌入帳密的 HTTP(S) URL')
    if extra is None:extra={x.strip() for x in settings().data_extra_hosts.split(',') if x.strip()}
    if p.hostname in extra:return url
    if p.hostname in ('localhost','host.containers.internal','host.docker.internal'):raise ValueError(private)
    try:address=ipaddress.ip_address(p.hostname)
    except ValueError:address=None
    if address is not None and not address.is_global:raise ValueError(private)
    if resolve:
        try:addresses={x[4][0] for x in socket.getaddrinfo(p.hostname,p.port or (443 if p.scheme=='https' else 80))}
        except OSError:raise ValueError(what+' DNS 解析失敗') from None
        if any(not ipaddress.ip_address(x).is_global for x in addresses):raise ValueError(private)
    return url


def config_adapter(source):
    return source.config.get('adapter') or ('rss' if source.access=='rss' else 'html' if source.access=='html' else source.id)


class SourceRateLimited(ValueError):
    def __init__(self,retry_at):
        self.retry_at=retry_at
        super().__init__('已達保守來源額度，工作將自動延後，不升級付費')


def supported_code(code):return bool(re.fullmatch(r'\d{4}|00[0-9A-Z]{2,4}',str(code)))


def extract_path(value,path):
    for part in str(path or '').split('.'):
        if not part:continue
        if isinstance(value,list) and part.isdigit():value=value[int(part)]
        elif isinstance(value,dict):value=value.get(part)
        else:return None
    return value


def reserve_source_request(source_id):
    limits={'finmind_night':(20,3600),'alpha_vantage':(20,86400),'finmind':(300,3600),'fred':(60,3600),'sec':(30,3600),'gdelt':(8,3600)}
    with transaction() as db:
        source=db.scalar(select(Source).where(Source.id==source_id).with_for_update())
        if not source or not source.enabled:raise ValueError('資料來源已停用')
        maximum,window=limits.get(config_adapter(source),(min(int(source.config.get('hourly_limit',120)),600),3600))
        config=dict(source.config)
        usage=config.get('_quota',{})
        start=datetime.fromisoformat(usage['start']) if usage else now()
        calls=usage.get('calls',0)
        if now()-start>=timedelta(seconds=window):start,calls=now(),0
        if calls>=maximum:raise SourceRateLimited(start+timedelta(seconds=window+5))
        config['_quota']={'start':start.isoformat(),'calls':calls+1,'limit':maximum,'window_seconds':window}
        source.config=config


def fetch(source,params=None):
    reserve_source_request(source.id)
    headers={}
    adapter=config_adapter(source)
    config=source.config
    parameters=dict(config.get('params',{}))
    parameters.update(params or {})
    key=api_key(source.key_ref)
    if config.get('api_key_param') and key:parameters[config['api_key_param']]=key
    if config.get('auth_header') and key:headers[config['auth_header']]=(config.get('auth_scheme','')+' '+key).strip()
    if adapter=='sec':
        if not settings().sec_user_agent:raise ValueError('請設定 SEC_USER_AGENT，包含有效聯絡方式')
        headers['User-Agent']=settings().sec_user_agent
    url=source.url
    try:
        with client() as http:
            for attempt in range(6):
                validate_source_url(url,resolve=True)
                response=http.get(url,params=parameters if attempt==0 else None,headers=headers,follow_redirects=False)
                if response.is_redirect:
                    target=urljoin(url,response.headers.get('location',''))
                    if urlparse(target).hostname!=urlparse(url).hostname:headers={}
                    url=target
                    continue
                if response.is_error:raise ValueError(f'資料來源回應 HTTP {response.status_code}，網址參數已隱藏')
                if len(response.content)>20_000_000:raise ValueError('回應超過來源安全大小上限')
                return response
        raise ValueError('來源重新導向次數過多')
    except httpx.RequestError as exc:raise ValueError('資料來源連線失敗：'+type(exc).__name__) from None


def save_fact(db,source_id,dataset,payload,iid=None):
    return int(db.execute(insert(Fact).values(instrument_id=iid,dataset=dataset,source=source_id,digest=digest([source_id,dataset,iid,payload]),payload=payload).on_conflict_do_nothing().returning(Fact.id)).scalar_one_or_none() is not None)


def keep_flows(db,market,rows,source_id):
    """The same day also goes where 籌碼流向 reads. What is wrong with it must not stop the update of the reports."""
    from .modules.flows.sources import keep_daily
    try:
        with db.begin_nested():return keep_daily(db,market,rows,source_id)
    except ValueError as exc:logging.getLogger(__name__).warning('Institutional day not kept: %s',exc);return 0


def save_event(db,source,title,summary,url,published=None,tags=None):
    from .retention import policy
    if published and published<now()-timedelta(days=policy(db)['news_days']):return 0
    return int(db.execute(insert(Event).values(source=source,external_key=digest([source,url,title]),title=title[:1000],summary=summary[:5000],url=url,published_at=published,tags=tags or []).on_conflict_do_nothing().returning(Event.id)).scalar_one_or_none() is not None)


def sync_source(db,source_id,payload=None):
    payload=payload or {}
    source=db.get(Source,source_id)
    if not source or not source.enabled:raise ValueError('找不到或尚未啟用資料來源')
    if source.key_ref and not api_key(source.key_ref):raise ValueError(f'尚未設定 {source.key_ref}；沒有呼叫外部服務')
    count=0
    adapter=config_adapter(source)
    from .extended_sources import EXTENDED,sync_extended
    if adapter in EXTENDED:count=sync_extended(db,source,payload)
    elif adapter in ('twse','tpex'):
        rows=fetch(source).json()
        if not isinstance(rows,list):raise ValueError('行情來源回應不是預期的陣列')
        for row in rows:
            code=str(row.get('Code') or row.get('SecuritiesCompanyCode') or '').strip()
            if not supported_code(code):continue
            is_tw=adapter=='twse'
            market='TWSE' if is_tw else 'TPEX'
            fields=['OpeningPrice','HighestPrice','LowestPrice','ClosingPrice','TradeVolume'] if is_tw else ['Open','High','Low','Close','TradingShares']
            values=[number(row.get(k)) for k in fields]
            if any(v is None for v in values) or min(values[:4])<=0:continue
            iid=upsert_instrument(db,code,row.get('Name') or row.get('CompanyName') or code,market,'etf' if code.startswith('0') else 'stock')
            count+=save_bar(db,iid,parse_date(row['Date']),*values,source_id)
            turnover=number(row.get('TradeValue') if is_tw else row.get('TransactionAmount') or row.get('TradingAmount'))
            if turnover is not None:save_fact(db,source_id,'stock_trading',{'date':parse_date(row['Date']).isoformat(),'turnover_twd':turnover,'volume_shares':values[-1]},iid)
    elif adapter=='twse_history':
        codes=payload.get('codes') or source.config.get('codes') or [x.code for x in db.scalars(select(Instrument).where(Instrument.watched.is_(True),Instrument.market=='TWSE',Instrument.kind.in_(['stock','etf'])))]
        if not codes:raise ValueError('請先加入上市股票／ETF 自選清單，再同步免費歷史日線')
        today=now().astimezone(ZoneInfo('Asia/Taipei')).date()
        months=max(1,min(int(payload.get('months',source.config.get('months',18))),37))
        for code in codes[:10]:
            if not supported_code(str(code)):raise ValueError('不支援的上市股票／ETF 代號')
            inst=db.get(Instrument,'TWSE:'+str(code))
            if not inst or inst.kind not in ('stock','etf'):raise ValueError('請先同步上市股票／ETF 主檔')
            covered={x.payload.get('month') for x in db.scalars(select(Fact).where(Fact.instrument_id==inst.id,Fact.source==source_id,Fact.dataset=='history_month_coverage'))}
            offsets=list(reversed(range(months)))
            if payload.get('month'):
                target=parse_date(payload['month']);offsets=[(today.year-target.year)*12+today.month-target.month]
            for offset in offsets:
                n=today.year*12+today.month-1-offset
                month=f'{n//12:04d}{n%12+1:02d}01'
                if payload.get('month') and month!=payload['month']:continue
                if offset>=2 and month in covered:continue
                result=fetch(source,{'response':'json','date':month,'stockNo':str(code)}).json()
                if result.get('stat')!='OK':
                    if month[:6]==today.strftime('%Y%m'):continue
                    if '沒有符合' in str(result.get('stat','')):
                        save_fact(db,source_id,'history_month_coverage',{'month':month,'rows':0,'empty':True},inst.id)
                        continue
                    raise ValueError('證交所歷史資料未正常回覆，請稍後重試')
                for row in result.get('data',[]):
                    values=[number(row[i]) for i in [3,4,5,6,1]]
                    if any(v is None for v in values) or min(values[:4])<=0:continue
                    count+=save_bar(db,inst.id,parse_date(row[0]),*values,source_id)
                save_fact(db,source_id,'history_month_coverage',{'month':month,'rows':len(result.get('data',[]))},inst.id)
                time.sleep(1)
    elif adapter=='twse_calendar':
        rows=fetch(source).json()
        for row in rows:
            day=parse_date(row['Date'])
            text=(row.get('Name','')+' '+row.get('Description',''))
            is_open=('開始交易' in text or '最後交易' in text) and '無交易' not in text
            db.execute(insert(TradingDay).values(date=day,is_open=is_open,note=BeautifulSoup(text,'html.parser').get_text(' ',strip=True),source='twse_calendar').on_conflict_do_update(index_elements=['date'],set_={'is_open':is_open,'note':text,'source':'twse_calendar'}))
            count+=1
        save_fact(db,source_id,'calendar_coverage',{'years':sorted({parse_date(x['Date']).year for x in rows})})
    elif source.access=='rss':
        parsed=feedparser.parse(fetch(source).content)
        if not parsed.entries:raise ValueError('RSS 沒有可解析項目')
        for entry in parsed.entries[:60]:
            stamp=entry.get('published_parsed') or entry.get('updated_parsed')
            published=datetime.fromtimestamp(calendar.timegm(stamp),timezone.utc) if stamp else None
            title=BeautifulSoup(entry.get('title',''),'html.parser').get_text(' ',strip=True)
            summary=BeautifulSoup(entry.get('summary',''),'html.parser').get_text(' ',strip=True)
            count+=save_event(db,source_id,title,summary,entry.get('link',''),published)
    elif adapter.endswith('_revenue') or adapter.endswith('_announcements'):
        rows=fetch(source).json()
        market='TWSE' if adapter.startswith('twse') else 'TPEX'
        for row in rows:
            row={str(k).strip():v for k,v in row.items()}
            code=str(row.get('公司代號') or row.get('公司代碼') or row.get('SecuritiesCompanyCode') or '').strip()
            iid=f'{market}:{code}' if code else None
            if adapter.endswith('_announcements'):
                title=str(row.get('主旨') or row.get('Subject') or row.get('主旨內容') or '')
                if not title:continue
                published=None
                try:
                    day=parse_date(row.get('發言日期') or row.get('發言日期與時間') or row.get('Date'))
                    tm=str(row.get('發言時間') or '00:00:00').replace(':','')
                    if len(tm)==6:published=datetime(day.year,day.month,day.day,int(tm[:2]),int(tm[2:4]),int(tm[4:]),tzinfo=ZoneInfo('Asia/Taipei'))
                except (ValueError,TypeError):pass
                count+=save_event(db,source_id,f'{code} {title}',json.dumps(row,ensure_ascii=False),'https://mops.twse.com.tw/mops/',published,[iid] if iid else [])
            else:count+=save_fact(db,source_id,'monthly_revenue',row,iid)
    elif adapter=='finmind':
        codes=payload.get('codes') or [x.code for x in db.scalars(select(Instrument).where(Instrument.watched.is_(True),Instrument.market.in_(['TWSE','TPEX'])))]
        if not codes:raise ValueError('請先加入自選股，或指定 codes')
        dataset=source.config.get('dataset','TaiwanStockPrice')
        free_datasets={'TaiwanStockPrice','TaiwanStockMonthRevenue','TaiwanStockFinancialStatements','TaiwanStockBalanceSheet','TaiwanStockCashFlowsStatement','TaiwanStockDividendResult','TaiwanStockCapitalReductionReferencePrice','TaiwanStockSplitPrice','TaiwanStockParValueChange','TaiwanStockInstitutionalInvestorsBuySell','TaiwanStockMarginPurchaseShortSale'}
        if dataset not in free_datasets:raise ValueError('第一版僅允許已列入免費清單的 FinMind 資料集')
        for code in codes[:30]:
            params={'dataset':dataset,'data_id':code,'start_date':payload.get('start_date',source.config.get('start_date',(now()-timedelta(days=540)).date().isoformat())),'end_date':payload.get('end_date',now().date().isoformat()),'token':api_key(source.key_ref)}
            data=fetch(source,params).json()
            if data.get('status')!=200:raise ValueError('FinMind 拒絕查詢：請檢查額度及資料集權限')
            inst=db.scalar(select(Instrument).where(Instrument.code==code,Instrument.market.in_(['TWSE','TPEX'])))
            if not inst:raise ValueError(f'{code} 尚無市場主檔，請先同步官方行情')
            for row in data.get('data',[]):
                if dataset=='TaiwanStockPrice':
                    values=[number(row.get(k)) for k in ['open','max','min','close','Trading_Volume']]
                    if all(v is not None for v in values) and min(values[:4])>0:count+=save_bar(db,inst.id,parse_date(row['date']),*values,source_id)
                else:count+=save_fact(db,source_id,dataset,row,inst.id)
    elif adapter=='finmind_night':
        start=(now().astimezone(ZoneInfo('Asia/Taipei')).date()-timedelta(days=10)).isoformat()
        data=fetch(source,{'dataset':'TaiwanFuturesDaily','data_id':source.config.get('futures_id','TX'),'start_date':start,'token':api_key(source.key_ref)}).json()
        if data.get('status')!=200:raise ValueError('夜盤來源未授權或額度不足；未自動改用付費來源')
        rows=[r for r in data.get('data',[]) if r.get('trading_session')=='after_market' and str(r.get('contract_date','')).isdigit() and len(str(r.get('contract_date','')))==6]
        if not rows:raise ValueError('尚無已發布的夜盤資料；不推估開盤方向')
        latest=max(str(r['date']) for r in rows)
        eligible=[r for r in rows if str(r['date'])==latest and str(r['contract_date'])>=latest[:7].replace('-','')]
        if not eligible:raise ValueError('未取得有效近月夜盤合約')
        selected=min(eligible,key=lambda r:str(r['contract_date']))
        count+=save_fact(db,source_id,'night_session',{**selected,'date':latest,'attribution':'夜盤歸屬下一營業日；依來源實際發布時間，不保證05:30前可得'})
    elif adapter=='alpha_vantage':
        for symbol in payload.get('symbols',['SPY','QQQ','SMH','TSM','NVDA','AMD'])[:6]:
            if not re.fullmatch(r'[A-Z.]{1,12}',symbol):raise ValueError('不支援的美股代號')
            data=fetch(source,{'function':'TIME_SERIES_DAILY','symbol':symbol,'outputsize':'compact','apikey':api_key(source.key_ref)}).json()
            series=data.get('Time Series (Daily)')
            if not series:raise ValueError('美股來源尚未回傳免費日線，可能額度或權限不足')
            iid=upsert_instrument(db,symbol,symbol,'US','observation')
            for day,row in series.items():count+=save_bar(db,iid,parse_date(day),*[float(row[k]) for k in ['1. open','2. high','3. low','4. close','5. volume']],source_id)
    elif adapter=='fred':
        for series in ['DGS10','DGS2','DEXTAUS','DCOILWTICO']:
            data=fetch(source,{'series_id':series,'api_key':api_key(source.key_ref),'file_type':'json','sort_order':'desc','limit':120}).json()
            if 'observations' not in data:raise ValueError('FRED 回應缺少 observations')
            count+=save_fact(db,source_id,'macro:'+series,{'series_id':series,'observations':data['observations'],'vintage_start':data.get('realtime_start')})
    elif adapter=='gdelt':
        data=fetch(source,{'query':'(semiconductor OR tariff OR "export controls")','mode':'artlist','format':'json','timespan':'1d','maxrecords':40}).json()
        for row in data.get('articles',[]):count+=save_event(db,source_id,row['title'],'僅索引，需核對原始報導與授權',row['url'])
    elif adapter=='sec':
        data=fetch(source).json()
        count+=save_fact(db,source_id,'sec_submissions',{'name':data.get('name'),'cik':data.get('cik'),'recent':data.get('filings',{}).get('recent',{})})
    elif adapter.startswith('json_'):
        config=source.config
        rows=extract_path(fetch(source).json(),config.get('root_path',''))
        if isinstance(rows,dict):rows=[rows]
        if not isinstance(rows,list):raise ValueError('root_path 未指向 JSON 陣列或物件')
        mapping=config.get('mapping',{})
        if config.get('dataset')=='institutional_flows':keep_flows(db,config.get('market'),rows[:20000],source_id)
        for raw in rows[:20000]:
            row={name:extract_path(raw,path) for name,path in mapping.items()}
            market=config.get('market','CUSTOM')
            if adapter=='json_bars':
                required=['code','date','open','high','low','close','volume']
                if any(row.get(k) is None for k in required):raise ValueError('JSON 行情欄位對應不完整')
                code=str(row['code'])
                if not re.fullmatch(r'[A-Za-z0-9._-]{1,20}',code):raise ValueError('商品代碼格式不合法')
                iid=upsert_instrument(db,code,str(row.get('name') or code),market,config.get('instrument_kind','stock'))
                count+=save_bar(db,iid,parse_date(row['date']),*[float(str(row[k]).replace(',','')) for k in required[2:]],source_id)
            elif adapter=='json_events':
                if not row.get('title'):raise ValueError('事件需對應 title 欄位')
                published=None
                if row.get('published_at'):
                    try:
                        published=datetime.fromisoformat(str(row['published_at']).replace('Z','+00:00'))
                        if not published.tzinfo:published=published.replace(tzinfo=ZoneInfo(config.get('source_timezone','Asia/Taipei')))
                    except ValueError:raise ValueError('事件時間格式需為 ISO 8601') from None
                count+=save_event(db,source_id,str(row['title']),str(row.get('summary') or ''),str(row.get('url') or ''),published)
            else:count+=save_fact(db,source_id,config.get('dataset','custom'),raw,f'{market}:{row["code"]}' if row.get('code') else None)
    elif source.access=='html':
        soup=BeautifulSoup(fetch(source).text,'html.parser')
        main=soup.find('main') or soup.find('article') or soup
        links=[]
        base_host=urlparse(source.url).hostname
        selector=source.config.get('link_selector','a[href]')
        keywords=source.config.get('keywords',['2026','2027','gdp','price','employment','income','quarter','季度','財報'])
        for a in main.select(selector):
            if not a.get('href'):continue
            url=urljoin(source.url,a['href'])
            title=a.get_text(' ',strip=True)
            if 3<=len(title)<=300 and urlparse(url).hostname==base_host and (not keywords or any(x.lower() in title.lower() for x in keywords)):links.append({'title':title,'url':url})
        count+=save_fact(db,source_id,'page_index',{'links':links[:80],'note':'連結發現，事件時間與數據需人工核對；未自動產生交易訊號。'})
    else:raise ValueError('來源尚無對應 Connector')
    source.status='ok'
    source.rows=count
    source.last_success_at=now()
    source.last_error=''
    return {'source_id':source_id,'inserted':count,'message':'更新完成；重複資料不重複入庫'}
