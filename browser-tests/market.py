"""A small made-up market for the browser tests: 24 stocks in eight industries, 25 weekdays of what institutions did, a year of
prices for four stocks and a few months for the others, some news and what the night brought. The same on every run.
Runs inside the backend image (scripts/test-ui.sh); never against the running application."""
import math
from datetime import datetime,time,timedelta
from sqlalchemy import update
from zoneinfo import ZoneInfo
from app.connectors import save_event,save_fact
from app.data import save_bar,upsert_instrument
from app.db import now,transaction
from app.models import Fact,TradingDay
from app.modules.flows.sources import store

INDUSTRIES=['半導體業','電腦及週邊設備業','電子零組件業','金融保險業','航運業','鋼鐵工業','生技醫療業','觀光餐旅']
SOURCE='browser-test'
day=datetime.now(ZoneInfo('Asia/Taipei')).date();year=[]
while len(year)<260:
    day-=timedelta(days=1)
    if day.weekday()<5:year.append(day)
year.reverse();days=year[-25:]
with transaction() as db:
    lists={(m,d):{} for m in ('TWSE','TPEX') for d in days}
    for n in range(24):
        market='TPEX' if n%4==3 else 'TWSE';code=str(9101+n);iid=upsert_instrument(db,code,f'測試{n+1}',market);save_fact(db,SOURCE,'company_profile',{'industry_name':INDUSTRIES[n%8]},iid)
        known=year if n in (0,1,2,4) else year[-90:]   # the others are too short for the average of a year
        for i,d in enumerate(known,start=25-len(known)):
            close=round(40+n*7+3*math.sin(i/3+n)+i*(n%5-1)*.03,1);rise=1.1*math.sin(i/2+n);save_bar(db,iid,d,round(close-rise,1),round(max(close,close-rise)+.6,1),round(min(close,close-rise)-.6,1),close,int(1_000_000*(1+.6*math.sin(i*1.7+n))),SOURCE)
        for i,d in enumerate(days):
            f,t,o=(int(1000*(50+40*n)*math.sin(i/k+n%8)) for k in (6,9,4));lists[market,d][code]={'foreign_net':f,'trust_net':t,'dealer_net':o,'total_net':f+t+o}
        if n%3:save_fact(db,SOURCE,'monthly_revenue',{'date':days[-10].isoformat(),'營業收入-去年同月增減(%)':round(24*math.sin(n),1)},iid)
        save_fact(db,SOURCE,'stock_trading',{'date':days[-1].isoformat(),'turnover_twd':1e8*(n+1),'volume_shares':1_000_000},iid)
        f,t,o=(lists[market,days[-1]][code][k] for k in ('foreign_net','trust_net','dealer_net'))
        save_fact(db,SOURCE,'institutional_flows',{'date':days[-1].isoformat(),'外陸資買賣超股數(不含外資自營商)':f,'外資自營商買賣超股數':0,'投信買賣超股數':t,'自營商買賣超股數':o,'三大法人買賣超股數':f+t+o},iid)
    for (market,d),rows in lists.items():store(db,market,d,rows,SOURCE)
    index=upsert_instrument(db,'TAIEX','發行量加權股價指數','TWSE','index')
    for i,d in enumerate(year):close=round(20000+22*i+400*math.sin(i/4+1),2);save_bar(db,index,d,close-60,close+80,close-110,close,3_000_000_000,SOURCE)
    for n,code in enumerate(('SPY','QQQ','SMH')):
        iid=upsert_instrument(db,code,code,'US','etf')
        for i,d in enumerate(days[:-1]):close=round(400+n*60+9*math.sin(i/2+n),2);save_bar(db,iid,d,close,close+3,close-3,close,50_000_000,SOURCE)
    save_fact(db,'fred','macro:DGS10',{'series_id':'DGS10','observations':[{'date':days[-2].isoformat(),'value':'4.21'}]})
    for name,net in (('外資及陸資(不含外資自營商)',8.42e9),('投信',-1.27e9),('自營商(自行買賣)',3.1e8),('合計',7.46e9)):save_fact(db,'twse_flows','market_institutional_amounts',{'market':'TWSE','date':days[-1].isoformat(),'單位名稱':name,'買賣差額':str(int(net))})
    for hours,title,tags in ((3,'測試1（9101）公告十一月營收，月增 8.4%，為今年次高',[]),(7,'聯準會官員談話偏向觀望，美債殖利率小幅走高，一則標題特別長的消息用來確認手機上不會超出畫面',[]),(12,'測試2 董事會通過股利分派',['TWSE:9102']),(26,'航運運價指數連三週上漲',[]),(30,'測試1 法人說明會簡報',['TWSE:9101'])):save_event(db,'交易所公告' if tags else '財經新聞',title,'','https://example.com/news/'+str(hours),now()-timedelta(hours=hours),tags)
    db.execute(update(Fact).values(ingested_at=datetime.combine(days[-1],time(18),ZoneInfo('Asia/Taipei'))))   # known on the evening of that day, or a strategy would not count it
    # The day after the last prices is not a trading day, so that this evening is the evening of the last one.
    d=days[-1]
    while d<datetime.now(ZoneInfo('Asia/Taipei')).date():d+=timedelta(days=1);db.merge(TradingDay(date=d,is_open=False,note='browser tests',source=SOURCE))
print('market ready')
