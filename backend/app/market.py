from datetime import timedelta
from sqlalchemy.dialects.postgresql import insert
from .models import MarketQuote,Instrument
from .db import now
from .data import json_value,public


def ingest_quote(db,data):
    if not db.get(Instrument,data.instrument_id):raise ValueError('請先建立商品主檔')
    if data.event_time>now()+timedelta(seconds=30):raise ValueError('報價時間超前系統時間')
    old=db.get(MarketQuote,data.instrument_id)
    if old and old.event_time>data.event_time:return {'accepted':False,'reason':'out_of_order'}
    payload=data.model_dump(mode='json')
    values={'instrument_id':data.instrument_id,'payload':payload,'event_time':data.event_time,'received_at':now()}
    statement=insert(MarketQuote).values(**values)
    db.execute(statement.on_conflict_do_update(index_elements=['instrument_id'],set_=values,where=MarketQuote.event_time<=data.event_time))
    return {'accepted':True,'mode':data.mode}


def quote_state(db,iid):
    quote=db.get(MarketQuote,iid)
    if not quote:return {'quote':None,'status':'行情轉接介面已就緒，等待來源接入'}
    payload=dict(quote.payload)
    payload['received_at']=quote.received_at.isoformat()
    payload['volume_unit']='股' if payload.get('volume_unit')=='shares' else '張'
    age=max(0,(now()-quote.event_time).total_seconds())
    status='示範／歷史重播' if payload.get('mode')=='replay' else '來源延遲報價' if payload.get('mode')=='delayed' else '報價已停更／休市，請核對時間' if age>30 else '已連接報價來源'
    return {'quote':payload,'status':status,'age_seconds':age}
