from datetime import timedelta,date
import json
import httpx
import pytest
from sqlalchemy import select,func
from app.db import now
from app.models import Event,Fact,Report,Outbox,Usage,Provider,Agent,AppSetting,Bar,WorkflowEvent,Schedule,Job
from app.data import upsert_instrument,save_bar
from app.connectors import save_fact
from app.sector_analysis import market_industries
from app.retention import cleanup,state
from app.workflows import build_report,create_outbox
from app.llm_routing import analyze_routed,RouteFailed
from app.market_clock import post_us_close_time
from app.agent_schedule import dispatch_event


def market_fixture(db,stale_chip=False):
 day=now().date();iid=upsert_instrument(db,'2330','台積電','TWSE');upsert_instrument(db,'0050','ETF','TWSE','etf')
 for offset,price in [(1,100),(0,110)]:save_bar(db,iid,day-timedelta(days=offset),price,price+1,price-1,price,10000,'fixture')
 save_bar(db,'TWSE:0050',day,100,101,99,100,99999999,'fixture')
 save_fact(db,'fixture','company_profile',{'industry_name':'半導體業'},iid)
 save_fact(db,'fixture','stock_trading',{'date':str(day),'turnover_twd':1_000_000},iid)
 save_fact(db,'fixture','institutional_flows',{'date':str(day-timedelta(days=1) if stale_chip else day),'外陸資買賣超股數(不含外資自營商)':'100','外資自營商買賣超股數':'0','投信買賣超股數':'-20','自營商買賣超股數':'10','三大法人買賣超股數':'90'},iid)
 db.add(Event(source='fixture',external_key='industry-event',title='台積電半導體動向',summary='測試消息',url='https://example.com/news',tags=[]));db.commit()
 return iid


def test_whole_industry_runs_without_watchlist_uses_actual_turnover(db):
 market_fixture(db);r=market_industries(db);row=r['industries'][0]
 assert r['coverage']['priced']==1 and row['stocks']==1
 assert row['change']==pytest.approx(.1) and row['turnover_twd']==1_000_000
 assert row['institutional_net_estimate_twd']==9900 and row['foreign_net_estimate_twd']==11000 and row['news_count']==1
 report=build_report(db,'full-market',force_rules=True);db.commit()
 assert report.evidence['watchlist_snapshot']==[] and '整體市場・產業籌碼' in report.content


def test_stale_chip_is_unknown_not_multiplied_by_today_price(db):
 market_fixture(db,True);r=market_industries(db)
 assert r['industries'][0]['institutional_net_estimate_twd'] is None and r['coverage']['institutional']==0
 assert r['chip_sessions']['TWSE']!=r['sessions']['TWSE']


def test_retention_removes_news_copies_but_keeps_prices_and_financials(db):
 old=now()-timedelta(days=181)
 db.add(Event(source='fixture',external_key='old',title='old',summary='old',url='',first_seen_at=old))
 db.add(Event(source='fixture',external_key='recent',title='recent',summary='',url=''))
 save_fact(db,'fixture','global_event_digest',{'items':[]})
 db.scalar(select(Fact).where(Fact.dataset=='global_event_digest')).ingested_at=now()-timedelta(days=31)
 iid=upsert_instrument(db,'2330','台積電','TWSE');save_bar(db,iid,old.date(),100,101,99,100,1000,'fixture')
 save_fact(db,'fixture','monthly_revenue',{'year':2024},iid)
 db.add(Report(id='old-report',title='old',content='news copy',evidence={},created_at=now()-timedelta(days=366)))
 db.add(Outbox(report_id='old-report',parts=['news copy'],status='sent'));db.commit()
 assert state(db)['expired']=={'news':1,'digests':1,'reports':1}
 assert cleanup(db)['removed']=={'news':1,'digests':1,'reports':1,'delivery_copies':1};db.commit()
 assert db.scalar(select(func.count()).select_from(Bar))==1
 assert db.scalar(select(func.count()).select_from(Fact).where(Fact.dataset=='monthly_revenue'))==1
 assert db.scalar(select(func.count()).select_from(Event))==1 and cleanup(db)['removed']['news']==0


def test_local_png_and_outbox_chart_dedup(db):
 market_fixture(db);report=build_report(db,'chart-report',force_rules=True)
 from app.report_charts import render_chart
 png=render_chart(report)
 # The website asks for the look of the page it is on, and for one column on a phone.
 size=lambda x:(int.from_bytes(x[16:20]),int.from_bytes(x[20:24]))
 phone=render_chart(report,'dark',narrow=True);assert render_chart(report,'dark')!=png and size(png)[0]>1700 and size(phone)[0]<1000<size(phone)[1]
 assert png.startswith(b'\x89PNG\r\n\x1a\n') and len(png)>10000
 box=create_outbox(db,report)
 assert box.parts[0]['type']=='photo' and isinstance(box.parts[1],str)
 assert create_outbox(db,report).id==box.id


def test_us_close_sync_uses_dst():
 assert post_us_close_time(date(2026,7,7))=='04:15'
 assert post_us_close_time(date(2026,11,3))=='05:15'


def routing_fixture(db,monkeypatch):
 db.add(AppSetting(key='llm',value={'enabled':True,'allow_paid_llm':False}))
 local=Provider(name='local',kind='ollama',base_url='http://127.0.0.1:11434',model='fixture',enabled=True,is_free=True,max_input_tokens=12000,max_output_tokens=2048,daily_calls=10)
 cloud=Provider(name='cloud',kind='gemini',base_url='https://generativelanguage.googleapis.com',model='fixture',key_ref='GEMINI_API_KEY',enabled=True,is_free=True,max_input_tokens=12000,max_output_tokens=2048,daily_calls=10)
 db.add_all([local,cloud]);db.flush();db.get(Agent,'A6').llm_enabled=True;db.commit()
 monkeypatch.setattr('app.llm.api_key',lambda _: 'fixture-key')
 return {'llm_mode':'local_then_cloud','local_provider_id':local.id,'cloud_provider_id':cloud.id}


def test_truncation_reason_and_selected_cloud_fallback(db,monkeypatch):
 route=routing_fixture(db,monkeypatch);seen=[];expected={'summary':'測試摘要','observations':[],'missing_data':[]}
 def reply(request):
  seen.append(request.url.host)
  if request.url.host=='127.0.0.1':return httpx.Response(200,json={'message':{'content':'{'},'prompt_eval_count':100,'eval_count':2048,'done_reason':'length'})
  return httpx.Response(200,json={'candidates':[{'content':{'parts':[{'text':json.dumps(expected)}]},'finishReason':'STOP'}],'usageMetadata':{'promptTokenCount':100,'candidatesTokenCount':50}})
 with httpx.Client(transport=httpx.MockTransport(reply)) as client:output,attempts=analyze_routed('A6',{'items':[]},route=route,http=client)
 assert output==expected and seen==['127.0.0.1','generativelanguage.googleapis.com']
 assert [x['status'] for x in attempts]==['failed','ok']
 records=list(db.scalars(select(Usage).order_by(Usage.created_at)))
 assert records[0].status=='truncated' and records[0].detail['finish_reason']=='length' and records[1].status=='ok'


def test_local_only_failure_never_calls_cloud(db,monkeypatch):
 route=routing_fixture(db,monkeypatch);route['llm_mode']='local_only';seen=[]
 def reply(request):seen.append(request.url.host);raise httpx.ConnectError('fixture',request=request)
 with httpx.Client(transport=httpx.MockTransport(reply)) as client:
  with pytest.raises(RouteFailed):analyze_routed('A6',{'items':[]},route=route,http=client)
 assert seen==['127.0.0.1']


def test_photo_uses_multipart_not_external_chart_host(monkeypatch):
 from app.telegram import call
 def reply(request):
  assert 'multipart/form-data' in request.headers['content-type'] and b'report.png' in request.content
  return httpx.Response(200,json={'ok':True,'result':{'message_id':123}})
 monkeypatch.setattr('app.connectors.client',lambda:httpx.Client(transport=httpx.MockTransport(reply)))
 assert call('fixture-token','sendPhoto',{'chat_id':'123'},photo=b'PNG-fixture')['message_id']==123


def test_event_sources_are_independent_from_trigger_time_and_manual_never_sends(db):
 event=WorkflowEvent(name='news only',agent_ids=['A3','A6','A7'],source_ids=['cna_finance'],config={'collection_minutes':10,'delivery_minutes':40,'deadline_minutes':50})
 db.add(event);db.flush();schedule=Schedule(name='time only',event_id=event.id,time='08:00',action='event',source_ids=[],config={});db.add(schedule);db.flush()
 ids=dispatch_event(db,schedule,now(),manual=True)
 jobs=[db.get(Job,x) for x in ids]
 assert [x.payload['source_id'] for x in jobs if x.kind=='source_sync']==['cna_finance']
 assert not any(x.kind=='send_report' for x in jobs)
 assert any(x.kind=='report' for x in jobs)
 event.source_ids=[];db.flush()
 ids=dispatch_event(db,schedule,now(),manual=True)
 assert not any(db.get(Job,x).kind=='source_sync' for x in ids)


def test_event_edit_api_validates_route_and_schedule_references(db):
 from fastapi.testclient import TestClient
 from app.main import app
 with TestClient(app) as client:
  event=client.post('/api/v1/workflow-events',json={'name':'fixture event','agent_ids':['A1'],'source_ids':['twse']}).json()
  result=client.post('/api/v1/schedules',json={'name':'fixture time','event_id':event['id'],'time':'08:00','action':'event'})
  assert result.status_code==200
  assert client.post('/api/v1/schedules',json={'name':'bad','event_id':'missing','time':'08:00','action':'event'}).status_code==422
  assert client.post('/api/v1/workflow-events',json={'name':'bad route','agent_ids':['A6'],'config':{'agent_routes':{'A6':{'llm_mode':'local_then_cloud'}}}}).status_code==422


def test_macro_evidence_is_included_in_report_when_available(db):
 market_fixture(db)
 save_fact(db,'fred','macro:DGS10',{'observations':[{'date':now().date().isoformat(),'value':'4.2'}]})
 db.commit();report=build_report(db,'macro-report',force_rules=True)
 assert 'DGS10' in report.content and any(x.get('type')=='macro' for x in report.evidence['items'])


def test_model_narrative_cannot_replace_program_numeric_tables(db,monkeypatch):
 from app.llm import analyze
 route=routing_fixture(db,monkeypatch)
 value={'summary':'半導體漲幅最高1%','observations':[],'missing_data':[]}
 reply=lambda request:httpx.Response(200,json={'message':{'content':json.dumps(value)},'prompt_eval_count':100,'eval_count':40,'done_reason':'stop'})
 with httpx.Client(transport=httpx.MockTransport(reply)) as client:
  with pytest.raises(ValueError):analyze('A6',{'items':[]},http=client,provider_id=route['local_provider_id'],local_only=True)
 assert db.scalar(select(Usage.status))=='invalid_claims'


def test_delivery_requires_explicit_manual_flag(db,monkeypatch):
 from cryptography.fernet import Fernet
 from app.config import settings
 from app.credentials import seal
 event=WorkflowEvent(name='delivery',agent_ids=['A6','A7'],source_ids=[],config={});db.add(event);db.flush()
 monkeypatch.setattr(settings(),'credential_encryption_key',Fernet.generate_key().decode())
 db.add(AppSetting(key='telegram:owner',value={'enabled':True,'chat_id':'123','encrypted_token':seal('123456789:'+'a'*30)}));db.flush()
 schedule=Schedule(name='delivery time',event_id=event.id,time='08:00',action='event',source_ids=[],config={});db.add(schedule);db.flush()
 quiet=dispatch_event(db,schedule,now(),manual=True)
 assert not any(db.get(Job,x).kind=='send_report' for x in quiet)
 explicit=dispatch_event(db,schedule,now(),manual=True,deliver=True)
 assert any(db.get(Job,x).kind=='send_report' for x in explicit)


def test_ollama_thinking_and_context_are_profile_controls():
 from types import SimpleNamespace
 from app.llm import build_request
 p=SimpleNamespace(kind='ollama',model='gemma4:26b',base_url='http://127.0.0.1:11434',max_output_tokens=4096,thinking=True,context_tokens=16384)
 _,_,body=build_request(p,'system','user')
 assert body['think'] is True and body['options']['num_ctx']==16384 and body['options']['num_predict']==4096


def test_unlimited_output_is_local_only():
 from app.schemas import ProviderInput
 from pydantic import ValidationError
 local=ProviderInput(name='local',kind='ollama',base_url='http://127.0.0.1:11434',is_free=True,max_output_tokens=-1)
 assert local.max_output_tokens==-1
 with pytest.raises(ValidationError):ProviderInput(name='cloud',kind='gemini',base_url='https://generativelanguage.googleapis.com',is_free=True,max_output_tokens=-1)


def test_default_two_daily_event_delivery_targets(db):
 rows=list(db.scalars(select(Schedule).where(Schedule.action=='event')))
 assert len(rows)==3
 times={x.event_id:x.time for x in rows}
 assert times=={'event-preopen':'05:05','event-postclose':'17:50','event-holiday':'08:00'}
 assert db.get(WorkflowEvent,'event-preopen').config['delivery_minutes']==25
 assert db.get(WorkflowEvent,'event-postclose').config['delivery_minutes']==40
 assert db.get(WorkflowEvent,'event-holiday').config['delivery_minutes']==25


def test_market_industries_filters_trading_to_session_handles_roc_chips_and_latest_industry(db):
 from app.research_context import industry_map
 day=now().date();older=day-timedelta(days=5);iid=upsert_instrument(db,'2330','台積電','TWSE')
 for offset,price in [(1,100),(0,110)]:save_bar(db,iid,day-timedelta(days=offset),price,price+1,price-1,price,10000,'fixture')
 save_fact(db,'fixture','company_profile',{'industry_name':'半導體業'},iid)
 save_fact(db,'fixture','monthly_revenue',{'industry_name':''},iid)   # blank must not erase known industry
 save_fact(db,'fixture','stock_trading',{'date':str(older),'turnover_twd':99_000_000},iid)
 save_fact(db,'fixture','stock_trading',{'date':str(day),'turnover_twd':2_000_000},iid)
 roc=f'{day.year-1911}{day:%m%d}'
 save_fact(db,'fixture','institutional_flows',{'date':roc,'外陸資買賣超股數(不含外資自營商)':'50','外資自營商買賣超股數':'0','投信買賣超股數':'10','自營商買賣超股數':'0','三大法人買賣超股數':'60'},iid)
 db.commit()
 assert industry_map(db)=={iid:'半導體業'}
 r=market_industries(db);row=r['industries'][0]
 assert row['industry']=='半導體業' and row['turnover_twd']==2_000_000
 assert row['institutional_net_estimate_twd']==6600 and r['chip_sessions']['TWSE']==str(day)
