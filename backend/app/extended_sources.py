from datetime import datetime
from sqlalchemy import select
from .connectors import save_fact,supported_code
from . import connectors
from .data import parse_date,number,save_bar,upsert_instrument
from .models import Instrument,Fact

EXTENDED={'twse_institutional_history','tpex_institutional_history','twse_bulk_history','tpex_bulk_history','twse_latest','tpex_latest','twse_institutional','twse_institutional_summary','tpex_institutional_summary','tpex_history','taiex','taiex_latest','taiex_stats','twse_profile','tpex_profile'}


def sync_extended(db,source,payload):
    adapter=source.config.get('adapter')
    count=0
    if adapter in ('twse_institutional_history','tpex_institutional_history'):
        from .modules.flows.sources import sync_day
        count=sync_day(db,source,payload)
    elif adapter in ('twse_bulk_history','tpex_bulk_history','twse_latest','tpex_latest'):
        latest=adapter.endswith('_latest');tw=adapter.startswith('twse');market='TWSE' if tw else 'TPEX'
        day=parse_date(payload['date']) if not latest else None
        params={'response':'json','type':'ALLBUT0999' if tw else 'EW'}
        if day:params['date']=day.strftime('%Y%m%d') if tw else day.strftime('%Y/%m/%d')
        data=connectors.fetch(source,params).json()
        if latest:day=parse_date(data['date'])
        if data.get('date') and parse_date(data['date'])!=day:raise ValueError('歷史來源回傳日期不符，未寫入行情')
        tables=data.get('tables',[])
        for table in tables:
            fields=[str(x).replace(' ','') for x in table.get('fields',[])]
            if ('證券代號' if tw else '代號') not in fields:continue
            for values in table.get('data',[]):
                row=dict(zip(fields,values));code=str(row.get('證券代號' if tw else '代號','')).strip()
                if not supported_code(code):continue
                names=['開盤價','最高價','最低價','收盤價','成交股數'] if tw else ['開盤','最高','最低','收盤','成交股數']
                numbers=[number(row.get(k)) for k in names]
                if any(v is None for v in numbers) or min(numbers[:4])<=0:continue
                iid=upsert_instrument(db,code,str(row.get('證券名稱' if tw else '名稱',code)),market,'etf' if code.startswith('00') else 'stock')
                count+=save_bar(db,iid,day,*numbers,source.id)
                turnover=number(row.get('成交金額(元)') or row.get('成交金額') or row.get('成交值(元)') or row.get('成交值'))
                if turnover is not None:save_fact(db,source.id,'stock_trading',{'date':day.isoformat(),'turnover_twd':turnover,'volume_shares':numbers[-1]},iid)
        if not tables and not any(x in str(data.get('stat','')) for x in ['沒有','OK','ok']):raise ValueError('全市場來源回應異常')
        if not latest:save_fact(db,source.id,'history_day_coverage',{'date':day.isoformat(),'market':market},None)
    elif adapter=='twse_institutional':
        data=connectors.fetch(source,{'response':'json','selectType':'ALLBUT0999'}).json()
        if data.get('stat')!='OK' or not data.get('fields'):raise ValueError('上市三大法人來源未回傳完整資料')
        day=parse_date(data['date']);connectors.keep_flows(db,'TWSE',[dict(zip(data['fields'],x))|{'date':data['date']} for x in data.get('data',[])],source.id)
        for values in data.get('data',[]):
            row=dict(zip(data['fields'],values));code=str(row.get('證券代號','')).strip()
            if not supported_code(code):continue
            row['date']=day.isoformat()
            count+=save_fact(db,source.id,'institutional_flows',row,'TWSE:'+code)
    elif adapter in ('twse_institutional_summary','tpex_institutional_summary'):
        data=connectors.fetch(source,{'response':'json'} if adapter.startswith('twse') else None).json()
        if isinstance(data,dict):
            if data.get('stat')!='OK':raise ValueError('上市法人買賣金額彙總暫未公布')
            rows=[dict(zip(data['fields'],row))|{'date':parse_date(data['date']).isoformat()} for row in data.get('data',[])]
        else:rows=data
        for row in rows:count+=save_fact(db,source.id,'market_institutional_amounts',{**row,'market':'TWSE' if adapter.startswith('twse') else 'TPEX'})
    elif adapter=='tpex_history':
        codes=payload.get('codes') or source.config.get('codes') or [i.code for i in db.scalars(select(Instrument).where(Instrument.watched.is_(True),Instrument.market=='TPEX'))]
        if not codes:raise ValueError('目前沒有需要補抓的上櫃自選股')
        month=payload.get('month')
        if not month:raise ValueError('上櫃歷史補抓由歷史計畫指定月份，請使用個股補抓或手動整理')
        day=parse_date(month)
        for code in codes[:1]:
            inst=db.get(Instrument,'TPEX:'+code)
            if not inst:raise ValueError('找不到上櫃商品主檔')
            data=connectors.fetch(source,{'code':code,'date':day.strftime('%Y/%m/%d'),'response':'json'}).json()
            for table in data.get('tables',[])[:1]:
                fields=table.get('fields',[])
                if len(fields)<7:continue
                if '張' not in fields[1]:raise ValueError('上櫃成交量單位未確認，拒絕混用張與股')
                for row in table.get('data',[]):
                    values=[number(row[i]) for i in [3,4,5,6,1]]
                    if any(x is None for x in values) or min(values[:4])<=0:continue
                    values[-1]*=1000
                    count+=save_bar(db,inst.id,parse_date(row[0]),*values,source.id)
            save_fact(db,source.id,'history_month_coverage',{'month':month,'rows':count},inst.id)
    elif adapter=='taiex_latest':
        data=connectors.fetch(source,{'response':'json'}).json()
        if data.get('stat')!='OK':raise ValueError('加權指數最新月資料尚未公布')
        iid=upsert_instrument(db,'TAIEX','台股加權指數','TWSE','index')
        for row in data.get('data',[]):
            values=[number(x) for x in row[1:5]]
            if all(x is not None for x in values):count+=save_bar(db,iid,parse_date(row[0]),*values,0,source.id)
    elif adapter=='taiex':
        iid=upsert_instrument(db,'TAIEX','台股加權指數','TWSE','index')
        for row in connectors.fetch(source).json():
            values=[number(row.get(k)) for k in ['OpeningIndex','HighestIndex','LowestIndex','ClosingIndex']]
            if any(x is None for x in values):continue
            count+=save_bar(db,iid,parse_date(row['Date']),*values,0,source.id)
    elif adapter=='taiex_stats':
        for row in connectors.fetch(source).json():count+=save_fact(db,source.id,'market_session',row,'TWSE:TAIEX')
    elif adapter.endswith('_profile'):
        tw=adapter.startswith('twse');market='TWSE' if tw else 'TPEX'
        facts=db.scalars(select(Fact).where(Fact.dataset=='monthly_revenue').order_by(Fact.ingested_at,Fact.id)).all()
        names={x.instrument_id:x.payload.get('產業別') or x.payload.get('Industry') or x.payload.get('IndustryName') for x in facts}
        rows=connectors.fetch(source).json();by_code={}
        for row in rows:
            code=str(row.get('公司代號') or row.get('SecuritiesCompanyCode') or '').strip()
            industry=str(row.get('產業別') or row.get('SecuritiesIndustryCode') or '').strip()
            if names.get(market+':'+code):by_code[industry]=names[market+':'+code]
        for row in rows:
            code=str(row.get('公司代號') or row.get('SecuritiesCompanyCode') or '').strip()
            if not supported_code(code):continue
            iid=market+':'+code
            industry=str(row.get('產業別') or row.get('SecuritiesIndustryCode') or '').strip()
            info={'code':code,'name':row.get('公司簡稱') or row.get('CompanyAbbreviation'),'industry_code':industry,'industry_name':names.get(iid) or by_code.get(industry) or '產業代碼 '+industry,'listing_date':row.get('上市日期') or row.get('DateOfListing'),'source_url':source.url}
            count+=save_fact(db,source.id,'company_profile',info,iid)
    return count
