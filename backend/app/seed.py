import math
import random
from datetime import date,timedelta
from sqlalchemy import select
from .models import Agent,Source,Provider,Budget,Instrument,Fact,Schedule,WorkflowEvent,AppSetting
from .db import now
from .config import settings
from zoneinfo import ZoneInfo
from .data import upsert_instrument,save_bar,digest

AGENTS=[('A1','台股資料收集','行情、營收、財報、法人與交易日曆'),('A2','美股與總經','美股觀測、利率、匯率與原物料'),('A3','全球事件整理','RSS／公告去重及證據整理'),('A4','資料品質','價格、缺漏、延遲與來源完整度'),('A5','量化研究與風控','選股、回測與模擬帳務'),('A6','綜合研判','結合來源證據與反向觀察'),('A7','報告與通知','盤前規則報告與 Telegram Outbox'),('A8','盤中監控','條件觸發與去重；等待行情接入'),('A9','記帳分類','商家記憶、向量比對與模型分類；不確定者進待審核'),('A10','財務顧問','跨記帳與台股的唯讀查詢工具問答，附數據依據'),('A11','圖片與提醒解讀','讀帳單照片與口語的提醒；只用地端模型，照片不保存，結果要本人確認')]
AGENT_CALLS={'A9':300,'A10':40,'A11':100}

SOURCES=[
 ('finmind_night','FinMind・台指期夜盤','TW','https://api.finmindtrade.com/api/v4/data','api','FINMIND_TOKEN','https://finmind.github.io/tutor/TaiwanMarket/Derivative/',False),
 ('taiex_latest','台股加權指數・最新月日線','TW','https://www.twse.com.tw/indicesReport/MI_5MINS_HIST','api','','https://www.twse.com.tw/zh/trading/historical/mi-5min-hist.html',True),
 ('twse_latest','上市全市場・最新收盤與成交額','TW','https://www.twse.com.tw/exchangeReport/MI_INDEX','api','','https://www.twse.com.tw/zh/trading/historical/mi-index.html',True),
 ('tpex_latest','上櫃全市場・最新收盤與成交額','TW','https://www.tpex.org.tw/www/zh-tw/afterTrading/dailyQuotes','api','','https://www.tpex.org.tw/openapi/',True),
 ('twse_institutional','上市・三大法人個股籌碼','TW','https://www.twse.com.tw/fund/T86','api','','https://www.twse.com.tw/zh/trading/foreign/t86.html',True),
 ('twse_institutional_history','上市・三大法人個股籌碼・歷史補抓','TW','https://www.twse.com.tw/fund/T86','api','','https://www.twse.com.tw/zh/trading/foreign/t86.html',True),
 ('tpex_institutional_history','上櫃・三大法人個股籌碼・歷史補抓','TW','https://www.tpex.org.tw/www/zh-tw/insti/dailyTrade','api','','https://www.tpex.org.tw/zh-tw/mainboard/trading/major-institutional/detail/day.html',True),
 ('twse_institutional_summary','上市・三大法人買賣金額','TW','https://www.twse.com.tw/fund/BFI82U','api','','https://www.twse.com.tw/zh/trading/foreign/bfi82u.html',True),
 ('tpex_institutional_summary','上櫃・三大法人買賣金額','TW','https://www.tpex.org.tw/openapi/v1/tpex_3insti_summary','api','','https://www.tpex.org.tw/openapi/',True),
 ('taiex','台股加權指數・日線','TW','https://openapi.twse.com.tw/v1/indicesReport/MI_5MINS_HIST','api','','https://data.gov.tw/license',True),
 ('taiex_stats','台股大盤・成交統計','TW','https://openapi.twse.com.tw/v1/exchangeReport/FMTQIK','api','','https://data.gov.tw/license',True),
 ('twse_profile','上市公司・產業分類','TW','https://openapi.twse.com.tw/v1/opendata/t187ap03_L','api','','https://data.gov.tw/license',True),
 ('tpex_profile','上櫃公司・產業分類','TW','https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O','api','','https://www.tpex.org.tw/openapi/',True),
 ('twse_bulk_history','上市全市場・歷史補抓','TW','https://www.twse.com.tw/exchangeReport/MI_INDEX','api','','https://www.twse.com.tw/zh/trading/historical/mi-index.html',True),
 ('tpex_bulk_history','上櫃全市場・歷史補抓','TW','https://www.tpex.org.tw/www/zh-tw/afterTrading/dailyQuotes','api','','https://www.tpex.org.tw/openapi/',True),
 ('tpex_history','上櫃自選股・歷史日線','TW','https://www.tpex.org.tw/www/zh-tw/afterTrading/tradingStock','api','','https://www.tpex.org.tw/openapi/',True),
 ('twse_history','證交所・免費歷史日線','TW','https://www.twse.com.tw/exchangeReport/STOCK_DAY','api','','https://www.twse.com.tw/zh/trading/historical/stock-day.html',True),
 ('twse','證交所・上市日線','TW','https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL','api','','https://data.gov.tw/license',True),
 ('tpex','櫃買中心・上櫃日線','TW','https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes','api','','https://www.tpex.org.tw/openapi/',True),
 ('twse_calendar','台股開休市日曆','TW','https://openapi.twse.com.tw/v1/holidaySchedule/holidaySchedule','api','','https://data.gov.tw/license',True),
 ('twse_revenue','上市月營收','TW','https://openapi.twse.com.tw/v1/opendata/t187ap05_L','api','','https://data.gov.tw/license',True),
 ('tpex_revenue','上櫃月營收','TW','https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap05_O','api','','https://www.tpex.org.tw/openapi/',True),
 ('twse_announcements','上市重大訊息','TW','https://openapi.twse.com.tw/v1/opendata/t187ap04_L','api','','https://data.gov.tw/license',True),
 ('tpex_announcements','上櫃重大訊息','TW','https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap04_O','api','','https://www.tpex.org.tw/openapi/',True),
 ('finmind','FinMind・個股歷史','TW','https://api.finmindtrade.com/api/v4/data','api','FINMIND_TOKEN','https://finmind.github.io/Pricing/',True),
 ('alpha_vantage','美股觀測・Alpha Vantage','US','https://www.alphavantage.co/query','api','ALPHA_VANTAGE_API_KEY','https://www.alphavantage.co/support/',True),
 ('fred','FRED・總經序列','GLOBAL','https://api.stlouisfed.org/fred/series/observations','api','FRED_API_KEY','https://fred.stlouisfed.org/docs/api/terms_of_use.html',True),
 ('fed_rss','Fed・貨幣政策','GLOBAL','https://www.federalreserve.gov/feeds/press_monetary.xml','rss','','https://www.federalreserve.gov/feeds/feeds.htm',True),
 ('cna_finance','中央社・產經證券','NEWS','https://feeds.feedburner.com/rsscna/finance','rss','','https://www.cna.com.tw/about/rss.aspx',True),
 ('cna_technology','中央社・科技','NEWS','https://feeds.feedburner.com/rsscna/technology','rss','','https://www.cna.com.tw/about/rss.aspx',True),
 ('cna_world','中央社・國際','NEWS','https://feeds.feedburner.com/rsscna/intworld','rss','','https://www.cna.com.tw/about/rss.aspx',True),
 ('gdelt','GDELT・全球事件','GLOBAL','https://api.gdeltproject.org/api/v2/doc/doc','api','','https://www.gdeltproject.org/',False),
 ('sec','SEC・公司申報','US','https://data.sec.gov/submissions/CIK0001045810.json','api','SEC_USER_AGENT','https://www.sec.gov/search-filings/edgar-application-programming-interfaces',False),
 ('bls_calendar','BLS・經濟事件日曆','GLOBAL','https://www.bls.gov/schedule/','html','','https://www.bls.gov/developers/',False),
 ('bea_calendar','BEA・經濟事件日曆','GLOBAL','https://www.bea.gov/news/schedule','html','','https://www.bea.gov/news/schedule',False),
 ('tsmc_ir','台積電・季度結果','TW','https://investor.tsmc.com/english/quarterly-results','html','','https://investor.tsmc.com/',False),
 ('twse_income','上市一般業・損益表','TW','https://openapi.twse.com.tw/v1/opendata/t187ap06_L_ci','api','','https://data.gov.tw/license',True),
 ('twse_balance','上市一般業・資產負債表','TW','https://openapi.twse.com.tw/v1/opendata/t187ap07_L_ci','api','','https://data.gov.tw/license',True),
 ('tpex_income','上櫃一般業・損益表','TW','https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap06_O_ci','api','','https://www.tpex.org.tw/openapi/',True),
 ('tpex_balance','上櫃一般業・資產負債表','TW','https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap07_O_ci','api','','https://www.tpex.org.tw/openapi/',True),
 ('tpex_institutional','上櫃・三大法人','TW','https://www.tpex.org.tw/openapi/v1/tpex_3insti_daily_trading','api','','https://www.tpex.org.tw/openapi/',True),
]


def seed(db):
    from .core.spaces import ensure_personal
    from .strategy_service import seed_strategies
    ensure_personal(db);seed_strategies(db)
    for aid,name,desc in AGENTS:
        if not db.get(Agent,aid):
            db.add(Agent(id=aid,name=name,description=desc,llm_enabled=False,config={'max_calls':AGENT_CALLS.get(aid,4),'schedule':'依系統工作流','daily_budget':0}));db.flush()
            if aid=='A11':seed_reader(db)
    from .core.auth import ensure_initial_admin
    ensure_initial_admin(db)
    for sid,name,group,url,access,key,license_url,enabled in SOURCES:
        config={'adapter':'rss' if access=='rss' else 'html' if access=='html' else sid}
        if sid=='twse_history':config={'adapter':'twse_history','months':18,'hourly_limit':80,'codes':[]}
        if sid in ('tpex_history','twse_bulk_history','tpex_bulk_history','twse_institutional_history','tpex_institutional_history'):config={'adapter':sid,'hourly_limit':80}
        if sid in ('twse_income','twse_balance','tpex_income','tpex_balance','tpex_institutional'):
            config={'adapter':'json_facts','market':'TWSE' if sid.startswith('twse') else 'TPEX','dataset':'income_statement' if sid.endswith('income') else 'balance_sheet' if sid.endswith('balance') else 'institutional_flows','mapping':{'code':'公司代號' if sid.startswith('twse') else 'SecuritiesCompanyCode'}}
        if not db.get(Source,sid):db.add(Source(id=sid,name=name,group=group,url=url,access=access,key_ref=key,license_url=license_url,enabled=enabled,config=config))
    if not db.get(Budget,'global'):db.add(Budget(id='global',daily_limit=0,monthly_limit=0))
    if not db.scalar(select(Provider.id).limit(1)):
        for kind,url,key in [('ollama',settings().ollama_base_url.strip() or 'http://127.0.0.1:11434',''),('gemini','https://generativelanguage.googleapis.com','GEMINI_API_KEY'),('openai','https://api.openai.com','OPENAI_API_KEY'),('claude','https://api.anthropic.com','ANTHROPIC_API_KEY')]:
            db.add(Provider(name=kind.title(),kind=kind,base_url=url,key_ref=key,enabled=False,model='',is_free=kind=='ollama'))
    if not db.scalar(select(WorkflowEvent.id).limit(1)):
        all_sources=[x[0] for x in SOURCES if x[-1]]
        for eid,name,desc,agents,ids in [
            ('event-preopen','盤前研究','美股收盤後補齊資料，結合台股與隔夜事件。',['A1','A2','A3','A4','A5','A6','A7'],all_sources),
            ('event-postclose','盤後研究','收盤、產業交易熱度、法人籌碼與消息。',['A1','A3','A4','A5','A6','A7'],all_sources),
            ('event-usclose','美股資料更新','美股一般收盤後更新美股及總經，不發送通知。',['A2'],['alpha_vantage','fred','sec'])]:
            db.add(WorkflowEvent(id=eid,name=name,description=desc,agent_ids=agents,source_ids=ids,config={'collection_minutes':5 if eid=='event-preopen' else 10,'delivery_minutes':25 if eid=='event-preopen' else 40,'deadline_minutes':35 if eid=='event-preopen' else 50,'agent_routes':{}}))
        db.flush()
    if not db.scalar(select(Schedule.id).limit(1)):
        for eid,name,time,weekdays,trade,config in [
            ('event-preopen','盤前研究','05:05',[0,1,2,3,4],True,{}),
            ('event-postclose','盤後研究','17:50',[0,1,2,3,4],True,{}),
        ]:
            if db.get(WorkflowEvent,eid):db.add(Schedule(name=name,event_id=eid,time=time,weekdays=weekdays,trading_days_only=trade,action='event',source_ids=[],config=config))
    seed_holiday_flow(db)


def seed_holiday_flow(db):
    """Once: add the non-trading-day digest flow. Never re-added if an admin later disables or deletes it."""
    from .holiday_digest import HOLIDAY_FLOW_ID,HOLIDAY_SOURCES
    if db.get(AppSetting,'seed:holiday_flow'):return
    db.add(AppSetting(key='seed:holiday_flow',value={'added':True}))
    preopen=db.get(WorkflowEvent,'event-preopen')
    routes={k:v for k,v in ((preopen.config or {}).get('agent_routes') or {}).items() if k in ('A3','A6')} if preopen else {}
    if not db.get(WorkflowEvent,HOLIDAY_FLOW_ID):
        db.add(WorkflowEvent(id=HOLIDAY_FLOW_ID,name='休市日整理',description='休市日整理上一份報告以來的新聞、自選股公告與美股總經變化，不重貼台股收盤表。',
            enabled=True,agent_ids=['A1','A2','A3','A6','A7'],source_ids=list(HOLIDAY_SOURCES),
            config={'kind':'holiday','collection_minutes':5,'delivery_minutes':25,'deadline_minutes':35,'agent_routes':routes}))
        db.flush()
    if not db.scalar(select(Schedule.id).where(Schedule.event_id==HOLIDAY_FLOW_ID).limit(1)):
        db.add(Schedule(name='休市日整理',event_id=HOLIDAY_FLOW_ID,time='08:00',weekdays=[0,1,2,3,4,5,6],trading_days_only=False,enabled=True,action='event',source_ids=[],config={'non_trading_days_only':True}))
    db.flush()


def seed_reader(db):
    """Once: the reader of pictures gets settings of its own on the model that already runs at home, so that it
    does not use up the few calls of the research reports. The same context size, or the model would be loaded again."""
    base=db.scalar(select(Provider).where(Provider.kind=='ollama',Provider.enabled.is_(True),Provider.is_free.is_(True),Provider.model!='').order_by(Provider.name).limit(1))
    if not base:return
    own=Provider(name='看圖與提醒（地端）',kind='ollama',base_url=base.base_url,model=base.model,enabled=True,thinking=False,context_tokens=base.context_tokens,is_free=True,max_input_tokens=12000,max_output_tokens=800,daily_calls=100,timeout_seconds=180);db.add(own);db.flush()
    agent=db.get(Agent,'A11');agent.provider_id=own.id;agent.llm_enabled=True


def seed_demo(db):
    from .schemas import MarketQuoteInput
    from .market import ingest_quote
    today=now().astimezone(ZoneInfo('Asia/Taipei')).date()
    days=[]
    d=today-timedelta(days=540)
    while d<today:
        if d.weekday()<5:days.append(d)
        d+=timedelta(days=1)
    count=0
    for n,(code,name,start) in enumerate([('2330','台積電・示範',580),('2317','鴻海・示範',140),('2454','聯發科・示範',900),('2308','台達電・示範',300)]):
        iid=upsert_instrument(db,code,name,'DEMO',watched=True)
        rng=random.Random(42+n)
        last=start
        for i,day in enumerate(days):
            op=max(5,last*(1+rng.gauss(0,.004)))
            cl=max(5,op*(1+.001+math.sin(i/18+n)*.008+rng.gauss(0,.008)))
            hi=max(op,cl)*(1+rng.random()*.015)
            lo=min(op,cl)*(1-rng.random()*.015)
            count+=save_bar(db,iid,day,round(op,2),round(hi,2),round(lo,2),round(cl,2),rng.randint(5_000_000,60_000_000),'demo')
            last=cl
        fact={'verified':True,'scope':'synthetic data only, no real corporate events'}
        db.execute(__import__('sqlalchemy').dialects.postgresql.insert(Fact).values(instrument_id=iid,dataset='corporate_event_coverage',source='demo',digest=digest([iid,fact]),payload=fact).on_conflict_do_nothing())
        ingest_quote(db,MarketQuoteInput(instrument_id=iid,source='synthetic-demo',mode='replay',last_price=round(last,2),event_time=now(),price_time=now(),bids=[{'price':round(last-(i+1)*.5,2),'volume':rng.randint(100,1500)} for i in range(5)],asks=[{'price':round(last+(i+1)*.5,2),'volume':rng.randint(100,1500)} for i in range(5)],volume_unit='lots'))
    return count
