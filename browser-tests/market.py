"""A small made-up market for the browser tests: 24 stocks in eight industries, 25 weekdays, the same on every run.
Runs inside the backend image (scripts/test-ui.sh); never against the running application."""
import math
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from app.connectors import save_fact
from app.data import save_bar,upsert_instrument
from app.db import transaction
from app.modules.flows.sources import store

INDUSTRIES=['半導體業','電腦及週邊設備業','電子零組件業','金融保險業','航運業','鋼鐵工業','生技醫療業','觀光餐旅']
day=datetime.now(ZoneInfo('Asia/Taipei')).date();days=[]
while len(days)<25:
    day-=timedelta(days=1)
    if day.weekday()<5:days.append(day)
days.reverse()
with transaction() as db:
    lists={(m,d):{} for m in ('TWSE','TPEX') for d in days}
    for n in range(24):
        market='TPEX' if n%4==3 else 'TWSE';code=str(9101+n);iid=upsert_instrument(db,code,f'測試{n+1}',market);save_fact(db,'browser-test','company_profile',{'industry_name':INDUSTRIES[n%8]},iid)
        for i,d in enumerate(days):
            close=round(40+n*7+3*math.sin(i/3+n),1);save_bar(db,iid,d,close,close+1,close-1,close,1_000_000,'browser-test')
            f,t,o=(int(1000*(50+40*n)*math.sin(i/k+n%8)) for k in (6,9,4));lists[market,d][code]={'foreign_net':f,'trust_net':t,'dealer_net':o,'total_net':f+t+o}
    for (market,d),rows in lists.items():store(db,market,d,rows,'browser-test')
    index=upsert_instrument(db,'TAIEX','發行量加權股價指數','TWSE','index')
    for i,d in enumerate(days):close=round(22000+90*i+400*math.sin(i/4),2);save_bar(db,index,d,close-60,close+80,close-110,close,3_000_000_000,'browser-test')
print('market ready')
