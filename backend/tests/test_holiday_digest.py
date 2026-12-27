from datetime import date,datetime,timedelta
from zoneinfo import ZoneInfo
import json
import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from app.main import app
from app.core.auth import ensure_initial_admin
from app.core.models import User
from app.data import save_bar,upsert_instrument
from app.db import now
from app.holiday_digest import HOLIDAY_FLOW_ID
from app.models import Agent,AppSetting,Bar,Event,Outbox,Provider,Report,Schedule,Source,TradingDay,WatchItem,WorkflowEvent
from app.modules.compose import service as compose_service
from app.modules.compose.data import whole_market
from app.modules.prompts.models import PromptVersion
from app.modules.prompts.service import chosen
from app.research_runs import flows as flow_views
from app.run_notices import result_of
from app.scheduler import planned_times,signature
from app.seed import seed
from app.workflows import build_report,create_outbox,enqueue,handle_job

TPE=ZoneInfo('Asia/Taipei')
UTC=ZoneInfo('UTC')


def _send(db,report):
    box=create_outbox(db,report)
    box.status='sent'
    db.flush()
    return box


def _event(db,eid,title,at,source='cna_finance',tags=(),seen=None):
    row=Event(id=eid,source=source,external_key=eid,title=title,summary='摘要：'+title,url='https://example.com/'+eid,published_at=at,first_seen_at=seen or at,tags=list(tags))
    db.add(row);db.flush()
    return row


def _bar(db,iid,day,o,h,l,c,vol,source,at):
    save_bar(db,iid,day,o,h,l,c,vol,source)
    row=db.scalar(select(Bar).where(Bar.instrument_id==iid,Bar.date==day).order_by(Bar.id.desc()).limit(1))
    row.ingested_at=at;db.flush()


def test_non_trading_schedule_weekday_holiday_makeup_saturday_and_mutual_exclusion(db):
    # 2026-12-25 (Fri): national holiday; 2026-12-26 (Sat): make-up trading day; 2026-12-27 (Sun): weekend.
    db.add(TradingDay(date=date(2026,12,25),is_open=False,note='行憲紀念日 依規定放假1日。',source='twse_calendar'))
    db.add(TradingDay(date=date(2026,12,26),is_open=True,note='補行交易日',source='twse_calendar'))
    db.commit()
    s_trade=Schedule(name='交易日',event_id='event-preopen',time='08:00',timezone='Asia/Taipei',weekdays=[0,1,2,3,4,5,6],trading_days_only=True,action='event',source_ids=[],config={})
    s_hol=db.scalar(select(Schedule).where(Schedule.event_id==HOLIDAY_FLOW_ID))
    start=datetime(2026,12,24,0,0,tzinfo=TPE);end=datetime(2026,12,28,23,59,tzinfo=TPE)
    trade_days={t.astimezone(TPE).date() for t in planned_times(db,s_trade)(start,end)}
    hol_days={t.astimezone(TPE).date() for t in planned_times(db,s_hol)(start,end)}
    assert trade_days=={date(2026,12,24),date(2026,12,26),date(2026,12,28)}
    assert hol_days=={date(2026,12,25),date(2026,12,27)}
    assert trade_days.isdisjoint(hol_days)   # never both on the same day
    # Signature changes when toggling non_trading_days_only.
    sig1=signature(s_hol,'')
    s_hol.config={**s_hol.config,'non_trading_days_only':False}
    assert signature(s_hol,'')!=sig1


def test_consecutive_weekend_holidays_do_not_repeat_news_and_show_reason(db):
    db.add(TradingDay(date=date(2026,12,25),is_open=False,note='行憲紀念日 依規定放假1日。',source='twse_calendar'))
    taiex=upsert_instrument(db,'TAIEX','加權指數','TWSE','index')
    _bar(db,taiex,date(2026,12,23),23000,23100,22900,23000,100,'taiex',datetime(2026,12,23,14,0,tzinfo=TPE))
    _bar(db,taiex,date(2026,12,24),23100,23200,23050,23120,100,'taiex',datetime(2026,12,24,14,0,tzinfo=TPE))
    # Friday 12/25 holiday report sent at 08:05
    _event(db,'ev-fri','週五聖誕新聞：台積電海外設廠進度',datetime(2026,12,25,6,0,tzinfo=TPE))
    fri_cut=datetime(2026,12,25,8,5,tzinfo=TPE)
    r_fri=build_report(db,'hol-fri',cutoff=fri_cut,force_rules=True,label='休市日整理',payload={'event_id':HOLIDAY_FLOW_ID})
    assert r_fri.title=='休市日整理・12/25（五）'
    assert '今日休市（行憲紀念日），下一個交易日：12/28（一）。' in r_fri.content
    assert '週五聖誕新聞' in r_fri.content
    assert '23,120.00' in r_fri.content
    assert '產業籌碼與交易熱度' not in r_fri.content and r_fri.evidence['charts']=={}
    box_fri=_send(db,r_fri)
    assert all(isinstance(p,str) for p in box_fri.parts)   # no PNG photo on holiday report

    # Saturday 12/26: one new event after Fri 08:05
    _event(db,'ev-sat','週六新消息：AI伺服器出貨創高',datetime(2026,12,26,7,0,tzinfo=TPE))
    sat_cut=datetime(2026,12,26,8,5,tzinfo=TPE)
    r_sat=build_report(db,'hol-sat',cutoff=sat_cut,force_rules=True,label='休市日整理',payload={'event_id':HOLIDAY_FLOW_ID})
    assert r_sat.title=='休市日整理・12/26（六）'
    assert '今日休市（週六），下一個交易日：12/28（一）。' in r_sat.content
    assert '週六新消息' in r_sat.content and '週五聖誕新聞' not in r_sat.content
    _send(db,r_sat)

    # Sunday 12/27: only Sunday's news appears; Saturday's news is NOT repeated.
    _event(db,'ev-sun','週日快訊：先進封裝擴產動態',datetime(2026,12,27,7,15,tzinfo=TPE))
    sun_cut=datetime(2026,12,27,8,5,tzinfo=TPE)
    r_sun=build_report(db,'hol-sun',cutoff=sun_cut,force_rules=True,label='休市日整理',payload={'event_id':HOLIDAY_FLOW_ID})
    assert r_sun.title=='休市日整理・12/27（日）'
    assert '今日休市（週日），下一個交易日：12/28（一）。' in r_sun.content
    assert '週日快訊' in r_sun.content and '週六新消息' not in r_sun.content and '週五聖誕新聞' not in r_sun.content


def test_holiday_no_news_still_builds_and_sends(db):
    sun_cut=datetime(2026,12,27,8,5,tzinfo=TPE)
    r=build_report(db,'hol-empty',cutoff=sun_cut,force_rules=False,label='休市日整理',payload={'event_id':HOLIDAY_FLOW_ID})
    assert r.evidence['no_news'] is True
    assert '沒有新的重要消息。' in r.content
    box=create_outbox(db,r)
    assert box.report_id=='hol-empty' and all(isinstance(p,str) for p in box.parts)


def test_holiday_ai_failure_falls_back_to_headlines_and_still_sends(db,monkeypatch):
    db.add(AppSetting(key='llm',value={'enabled':True,'allow_paid_llm':False}))
    local=Provider(name='local-hol',kind='ollama',base_url='http://127.0.0.1:11434',model='fixture',enabled=True,is_free=True,max_input_tokens=12000,max_output_tokens=2048,daily_calls=10)
    db.add(local);db.flush()
    route={'llm_mode':'local_only','local_provider_id':local.id}
    _event(db,'ev-fail','週末重大新聞：晶片關稅最新進展',datetime(2026,12,27,7,0,tzinfo=TPE))
    def boom(*a,**kw):raise ValueError('模型連線失敗')
    monkeypatch.setattr('app.workflows.analyze_routed',boom)
    sun_cut=datetime(2026,12,27,8,5,tzinfo=TPE)
    r=build_report(db,'hol-ai-fail',cutoff=sun_cut,route=route,label='休市日整理',payload={'event_id':HOLIDAY_FLOW_ID})
    assert r.status=='rules_only'
    assert '週末重大新聞：晶片關稅最新進展' in r.content
    assert '改列新聞標題' in r.content
    box=create_outbox(db,r)
    assert box.report_id=='hol-ai-fail'


def test_holiday_us_market_closed_vs_missing_data(db,monkeypatch):
    # Case 1: Alpha Vantage key missing -> says data not fetched (key missing)
    monkeypatch.setattr('app.holiday_digest.api_key',lambda _: '')
    sun_cut=datetime(2026,12,27,8,5,tzinfo=TPE)
    r1=build_report(db,'hol-us-nokey',cutoff=sun_cut,force_rules=True,label='休市日整理',payload={'event_id':HOLIDAY_FLOW_ID})
    assert '尚未設定 Alpha Vantage 金鑰' in r1.content

    # Case 2: US bars up to Friday 12/24 (12/25 Christmas US market closed), previous report on Sat 12/26 -> Sun 12/27 says 美股休市
    monkeypatch.setattr('app.holiday_digest.api_key',lambda _: 'fake-key')
    av=db.get(Source,'alpha_vantage');av.status='ok';av.last_success_at=datetime(2026,12,27,7,50,tzinfo=TPE)
    spy=upsert_instrument(db,'SPY','SPDR S&P 500','US','etf')
    _bar(db,spy,date(2026,12,23),590,595,589,594,1000,'alpha_vantage',datetime(2026,12,24,6,0,tzinfo=TPE))
    _bar(db,spy,date(2026,12,24),595,600,594,599,1000,'alpha_vantage',datetime(2026,12,25,6,0,tzinfo=TPE))
    sat_cut=datetime(2026,12,26,8,5,tzinfo=TPE)
    r_sat=build_report(db,'hol-us-sat',cutoff=sat_cut,force_rules=True,label='休市日整理',payload={'event_id':HOLIDAY_FLOW_ID})
    assert 'SPY｜美股交易日 2026-12-24' in r_sat.content
    _send(db,r_sat)
    r_sun=build_report(db,'hol-us-sun',cutoff=sun_cut,force_rules=True,label='休市日整理',payload={'event_id':HOLIDAY_FLOW_ID})
    assert '美股休市' in r_sun.content and 'SPY｜美股交易日' not in r_sun.content


def test_holiday_multiple_users_each_receive_own_watchlist_news(db):
    u1=User(username='owner_hol',display_name='管理員',role='admin',password_hash='!',active=True)
    u2=User(username='member_hol',display_name='家人',role='member',password_hash='!',active=True)
    db.add_all([u1,u2]);db.flush()
    s2330=upsert_instrument(db,'2330','台積電','TWSE')
    s2317=upsert_instrument(db,'2317','鴻海','TWSE')
    db.add(WatchItem(user_id=u1.id,instrument_id=s2330,position=0))
    db.add(WatchItem(user_id=u2.id,instrument_id=s2317,position=0))
    at=datetime(2026,12,27,7,0,tzinfo=TPE)
    _event(db,'ev-2330','2330 台積電公告資本支出案',at,source='twse_announcements',tags=[s2330])
    _event(db,'ev-2317','2317 鴻海公告董事會決議',at,source='twse_announcements',tags=[s2317])
    sun_cut=datetime(2026,12,27,8,5,tzinfo=TPE)
    r1=build_report(db,'hol-u1',cutoff=sun_cut,force_rules=True,label='休市日整理',user_id=u1.id,payload={'event_id':HOLIDAY_FLOW_ID})
    r2=build_report(db,'hol-u2',cutoff=sun_cut,force_rules=True,label='休市日整理',user_id=u2.id,payload={'event_id':HOLIDAY_FLOW_ID})
    sec1=r1.content.split('【自選股新聞與公告】')[1].split('【美股與總經】')[0]
    sec2=r2.content.split('【自選股新聞與公告】')[1].split('【美股與總經】')[0]
    assert '2330 台積電' in sec1 and '2317 鴻海' not in sec1
    assert '2317 鴻海' in sec2 and '2330 台積電' not in sec2


def test_upgrade_does_not_readd_deleted_holiday_flow_and_inherits_preopen_routes(db):
    # Verify initial seed added event-holiday with its own A3/A6 prompts.
    flow=db.get(WorkflowEvent,HOLIDAY_FLOW_ID)
    assert flow is not None and flow.enabled is True
    assert '休市日' in chosen(db,'digest',HOLIDAY_FLOW_ID) and '休市日' in chosen(db,'report',HOLIDAY_FLOW_ID)
    # Disable and delete it.
    flow.enabled=False;db.flush()
    compose_service.remove(db,flow);db.commit()
    assert db.get(WorkflowEvent,HOLIDAY_FLOW_ID) is None
    # Re-running seed (as on upgrade) must NOT re-add it.
    seed(db);db.commit()
    assert db.get(WorkflowEvent,HOLIDAY_FLOW_ID) is None

    # Simulate an existing DB upgrading for the first time (no seed:holiday_flow marker yet, preopen has custom routes).
    db.delete(db.get(AppSetting,'seed:holiday_flow'))
    pre=db.get(WorkflowEvent,'event-preopen')
    pre.config={**pre.config,'agent_routes':{'A3':{'llm_mode':'local_only','local_provider_id':'p1'},'A6':{'llm_mode':'local_only','local_provider_id':'p2'}}}
    db.commit()
    seed(db);db.commit()
    reborn=db.get(WorkflowEvent,HOLIDAY_FLOW_ID)
    assert reborn is not None and reborn.config['agent_routes']=={'A3':{'llm_mode':'local_only','local_provider_id':'p1'},'A6':{'llm_mode':'local_only','local_provider_id':'p2'}}


def test_model_inputs_use_chinese_market_names_and_keep_evidence_ids():
    analysis={'sessions':{'TWSE':'2026-12-24','TPEX':'2026-12-24'},
        'market_institutional_amounts':[
            {'market':'TWSE','date':'2026-12-24','investor':'外資','net_twd':100},
            {'market':'TPEX','date':'2026-12-24','investor':'外資','net_twd':50},
        ]}
    items,_=whole_market(analysis,None)
    by_id={x['id']:x for x in items}
    assert by_id['institutions:TWSE:2026-12-24']['content']['market']=='上市'
    assert by_id['institutions:TPEX:2026-12-24']['content']['market']=='上櫃'


def test_api_flow_times_reject_both_trading_and_non_trading_and_accept_non_trading(db):
    with TestClient(app) as c:
        flow=next(x for x in c.get('/api/v1/research-flows').json()['flows'] if x['id']==HOLIDAY_FLOW_ID)
        assert flow['times'][0]['non_trading_days_only'] is True and flow['times'][0]['trading_days_only'] is False
        t=flow['times'][0]
        bad=c.put(f'/api/v1/research-flows/{HOLIDAY_FLOW_ID}',json={
            'name':flow['name'],'description':flow['description'],'enabled':True,**flow['minutes'],
            'times':[{'schedule_id':t['schedule_id'],'time':'08:00','weekdays':[0,1,2,3,4,5,6],'trading_days_only':True,'non_trading_days_only':True,'enabled':True,'timezone':'Asia/Taipei','after_us_close':False,'offset':15}],
        })
        assert bad.status_code==422
        ok=c.put(f'/api/v1/research-flows/{HOLIDAY_FLOW_ID}',json={
            'name':flow['name'],'description':flow['description'],'enabled':True,**flow['minutes'],
            'times':[{'schedule_id':t['schedule_id'],'time':'08:30','weekdays':[0,1,2,3,4,5,6],'trading_days_only':False,'non_trading_days_only':True,'enabled':True,'timezone':'Asia/Taipei','after_us_close':False,'offset':15}],
        })
        assert ok.status_code==200
        updated=next(x for x in c.get('/api/v1/research-flows').json()['flows'] if x['id']==HOLIDAY_FLOW_ID)
        assert updated['times'][0]['start']=='08:30' and updated['times'][0]['non_trading_days_only'] is True


def test_late_crawled_news_published_before_cutoff_is_caught_next_day(db):
    from app.modules.compose.data import news
    sat_cut=datetime(2026,12,26,8,5,tzinfo=TPE);sun_cut=datetime(2026,12,27,8,5,tzinfo=TPE)
    # Published at 07:58 before Saturday's 08:05 cutoff, but crawled after cutoff (Sunday 07:50).
    _event(db,'ev-sat-seen','週六準時新聞',datetime(2026,12,26,7,0,tzinfo=TPE))
    _event(db,'ev-late-news','延遲抓到的週六新聞',datetime(2026,12,26,7,58,tzinfo=TPE),seen=datetime(2026,12,27,7,50,tzinfo=TPE))
    r_sat=build_report(db,'hol-late-sat',cutoff=sat_cut,force_rules=True,label='休市日整理',payload={'event_id':HOLIDAY_FLOW_ID})
    assert '週六準時新聞' in r_sat.content and '延遲抓到的週六新聞' not in r_sat.content
    _send(db,r_sat)
    found=news(db,sun_cut,since=sat_cut)
    assert [x['id'] for x in found]==['ev-late-news']
    r_sun=build_report(db,'hol-late-sun',cutoff=sun_cut,force_rules=True,label='休市日整理',payload={'event_id':HOLIDAY_FLOW_ID})
    assert '延遲抓到的週六新聞' in r_sun.content and '週六準時新聞' not in r_sun.content


def test_late_crawled_watchlist_announcement_is_caught_next_day(db):
    u=User(username='late_watch',display_name='測試人',role='admin',password_hash='!',active=True)
    db.add(u);db.flush()
    s2330=upsert_instrument(db,'2330','台積電','TWSE')
    db.add(WatchItem(user_id=u.id,instrument_id=s2330,position=0))
    sat_cut=datetime(2026,12,26,8,5,tzinfo=TPE);sun_cut=datetime(2026,12,27,8,5,tzinfo=TPE)
    _event(db,'ev-w-sat','2330 台積電週六早盤前公告',datetime(2026,12,26,7,10,tzinfo=TPE),source='twse_announcements',tags=[s2330])
    _event(db,'ev-w-late','2330 台積電延遲入庫重訊',datetime(2026,12,26,7,58,tzinfo=TPE),source='twse_announcements',tags=[s2330],seen=datetime(2026,12,27,7,55,tzinfo=TPE))
    r_sat=build_report(db,'hol-wlate-sat',cutoff=sat_cut,force_rules=True,label='休市日整理',user_id=u.id,payload={'event_id':HOLIDAY_FLOW_ID})
    sec_sat=r_sat.content.split('【自選股新聞與公告】')[1].split('【美股與總經】')[0]
    assert '週六早盤前公告' in sec_sat and '延遲入庫重訊' not in sec_sat
    _send(db,r_sat)
    r_sun=build_report(db,'hol-wlate-sun',cutoff=sun_cut,force_rules=True,label='休市日整理',user_id=u.id,payload={'event_id':HOLIDAY_FLOW_ID})
    sec_sun=r_sun.content.split('【自選股新聞與公告】')[1].split('【美股與總經】')[0]
    assert '延遲入庫重訊' in sec_sun and '週六早盤前公告' not in sec_sun


def test_holiday_news_filters_lottery_and_trivia_and_prioritizes_finance(db):
    from app.modules.compose.data import news
    sun_cut=datetime(2026,12,27,8,5,tzinfo=TPE)
    at=datetime(2026,12,27,7,0,tzinfo=TPE)
    # Only lottery + irrelevant tech/world trivia -> returns empty (no padding)
    _event(db,'ev-lot','今彩539 頭獎槓龜 下期上看千萬',at,source='cna_finance')
    _event(db,'ev-nasa','NASA 耶誕樹星團新影像公開',at,source='cna_technology')
    _event(db,'ev-cangjie','倉頡輸入法發明人辭世 享壽高齡',at,source='cna_technology')
    assert news(db,sun_cut,since=datetime(2026,12,26,8,5,tzinfo=TPE),holiday=True)==[]
    r_empty=build_report(db,'hol-trivia-only',cutoff=sun_cut,force_rules=True,label='休市日整理',payload={'event_id':HOLIDAY_FLOW_ID})
    assert r_empty.evidence['no_news'] is True and '沒有新的重要消息。' in r_empty.content
    assert not any(w in r_empty.content for w in ('今彩539','NASA','倉頡'))
    # Add primary (announcements, cna_finance, fed_rss) + relevant secondary (cna_world)
    _event(db,'ev-ann','2330 台積電重大訊息公告',at-timedelta(minutes=5),source='twse_announcements')
    _event(db,'ev-fin','半導體供應鏈最新資本支出動向',at-timedelta(minutes=4),source='cna_finance')
    _event(db,'ev-fed','Fed releases policy statement',at-timedelta(minutes=3),source='fed_rss')
    _event(db,'ev-geo','伊拉克部隊因親伊朗民兵威脅進入最高戒備狀態',at-timedelta(minutes=1),source='cna_world')
    picked=news(db,sun_cut,since=datetime(2026,12,26,8,5,tzinfo=TPE),holiday=True)
    ids=[x['id'] for x in picked]
    assert set(ids)=={'ev-ann','ev-fin','ev-fed','ev-geo'}
    # Primary sources (announcements, cna_finance, fed_rss) must appear BEFORE secondary (cna_world)
    assert ids.index('ev-geo')==3


def test_holiday_news_reserves_world_tech_slots_and_uses_english_word_boundaries(db):
    from app.modules.compose.data import HOLIDAY_RELEVANT,news
    # English short tokens must respect word boundaries (no substring false positives like aid/federal/metal).
    for false_pos in ('humanitarian aid arrives','federal park opens','heavy metal concert','weather detail report','g70 highway'):
        assert not HOLIDAY_RELEVANT.search(false_pos),false_pos
    for true_pos in ('AI伺服器需求','Fed releases statement','Meta財報優於預期','台積電ETF買超','5G基地台建設','G7領袖會議'):
        assert HOLIDAY_RELEVANT.search(true_pos),true_pos

    sun_cut=datetime(2026,12,27,8,5,tzinfo=TPE)
    since=datetime(2026,12,26,8,5,tzinfo=TPE)
    at=datetime(2026,12,27,7,0,tzinfo=TPE)
    # 18 primary cna_finance + 8 relevant world/tech + 2 false-positive English world news
    for i in range(18):
        _event(db,f'fin-{i}',f'財經快訊第{i}則：台股企業動態',at-timedelta(minutes=i),source='cna_finance')
    for i in range(4):
        _event(db,f'world-{i}',f'國際焦點{i}：中東局勢升溫影響原油供應',at-timedelta(minutes=i),source='cna_world')
        _event(db,f'tech-{i}',f'科技焦點{i}：晶片出口管制衝擊半導體供應鏈',at-timedelta(minutes=i),source='cna_technology')
    _event(db,'fp-aid','Humanitarian aid group visits park',at,source='cna_world')
    _event(db,'fp-metal','Heavy metal band tours Europe',at,source='cna_world')

    # Model gets 20 items: 14 primary + 6 relevant world/tech (false positives excluded)
    picked=news(db,sun_cut,limit=20,since=since,holiday=True)
    assert len(picked)==20
    pri=[x for x in picked if x['source']=='cna_finance']
    sec=[x for x in picked if x['source'] in ('cna_world','cna_technology')]
    assert len(pri)==14 and len(sec)==6
    assert not any(x['id'] in ('fp-aid','fp-metal') for x in picked)

    # Rules report lists 8 headlines: 6 primary + 2 relevant world/tech
    r=build_report(db,'hol-ratio',cutoff=sun_cut,force_rules=True,label='休市日整理',payload={'event_id':HOLIDAY_FLOW_ID})
    section=r.content.split('【新聞重點】')[1].split('【自選股新聞與公告】')[0]
    headlines=[line for line in section.splitlines() if line.startswith('▸ ')]
    assert len(headlines)==8
    assert sum('財經快訊' in h for h in headlines)==6
    assert sum(('國際焦點' in h or '科技焦點' in h) for h in headlines)==2

    # When there are no relevant world/tech news, all 20 model slots and all 8 rule slots go to primary
    db.query(Event).filter(Event.source.in_(['cna_world','cna_technology'])).delete(synchronize_session=False);db.commit()
    picked_only_pri=news(db,sun_cut,limit=20,since=since,holiday=True)
    assert len(picked_only_pri)==18 and all(x['source']=='cna_finance' for x in picked_only_pri)
    r2=build_report(db,'hol-ratio-pri',cutoff=sun_cut,force_rules=True,label='休市日整理',payload={'event_id':HOLIDAY_FLOW_ID})
    headlines2=[line for line in r2.content.split('【新聞重點】')[1].split('【自選股新聞與公告】')[0].splitlines() if line.startswith('▸ ')]
    assert len(headlines2)==8 and all('財經快訊' in h for h in headlines2)


def test_manual_holiday_rerun_keeps_morning_news_and_next_day_dedupes(db):
    # Previous day (Fri 12/25) sent report
    _event(db,'ev-fri','週五舊聞：央行利率決議',datetime(2026,12,25,6,0,tzinfo=TPE))
    r_fri=build_report(db,'hol-r-fri',cutoff=datetime(2026,12,25,8,5,tzinfo=TPE),force_rules=True,label='休市日整理',payload={'event_id':HOLIDAY_FLOW_ID})
    _send(db,r_fri)
    # Sat 12/26 morning automatic report sent at 08:05
    _event(db,'ev-sat-am','週六早間財經：AI伺服器需求強勁',datetime(2026,12,26,7,0,tzinfo=TPE))
    r_sat_am=build_report(db,'hol-r-sat-am',cutoff=datetime(2026,12,26,8,5,tzinfo=TPE),force_rules=True,label='休市日整理',payload={'event_id':HOLIDAY_FLOW_ID})
    assert '週六早間財經' in r_sat_am.content and '（重新整理）' not in r_sat_am.title
    _send(db,r_sat_am)
    # Sat 12/26 afternoon manual re-run at 14:00: skips Sat morning report, includes both morning + afternoon news, title has （重新整理）
    _event(db,'ev-sat-pm','週六午後財經：美債殖利率動態',datetime(2026,12,26,12,30,tzinfo=TPE))
    r_sat_pm=build_report(db,'hol-r-sat-pm',cutoff=datetime(2026,12,26,14,0,tzinfo=TPE),force_rules=True,label='休市日整理',payload={'event_id':HOLIDAY_FLOW_ID,'run':{'trigger':'manual'}})
    assert r_sat_pm.title=='休市日整理・12/26（六）（重新整理）'
    assert '週六早間財經' in r_sat_pm.content and '週六午後財經' in r_sat_pm.content and '週五舊聞' not in r_sat_pm.content
    _send(db,r_sat_pm)
    # Sun 12/27 morning automatic report uses Sat 14:00 re-sent report as previous -> neither Sat morning nor Sat afternoon repeats
    _event(db,'ev-sun-am','週日早間財經：晶圓代工擴產消息',datetime(2026,12,27,7,0,tzinfo=TPE))
    r_sun=build_report(db,'hol-r-sun',cutoff=datetime(2026,12,27,8,5,tzinfo=TPE),force_rules=True,label='休市日整理',payload={'event_id':HOLIDAY_FLOW_ID})
    assert '週日早間財經' in r_sun.content and '週六早間財經' not in r_sun.content and '週六午後財經' not in r_sun.content and '（重新整理）' not in r_sun.title


@pytest.mark.real_auth
def test_manual_deliver_defaults_off_dedupes_double_click_and_requires_admin(db,monkeypatch):
    from cryptography.fernet import Fernet
    from app.config import settings
    from app.credentials import seal
    from app.models import Job
    from test_auth import H,make_user,signed_in as login
    monkeypatch.setattr(settings(),'credential_encryption_key',Fernet.generate_key().decode())
    db.add(AppSetting(key='telegram:owner',value={'enabled':True,'chat_id':'123','encrypted_token':seal('123456789:'+'a'*30),'reports':True}))
    make_user(db,'m_user',role='member');db.commit()
    admin=login('owner','owner-test-passphrase');member=login('m_user')
    # Non-admin refused
    assert member.post('/api/v1/research/refresh',json={'flow_id':HOLIDAY_FLOW_ID,'deliver':True},headers=H).status_code==403
    assert member.post(f'/api/v1/workflow-events/{HOLIDAY_FLOW_ID}/run?deliver=true',headers=H).status_code==403
    # Default refresh does NOT deliver
    r0=admin.post('/api/v1/research/refresh',json={'flow_id':HOLIDAY_FLOW_ID},headers=H)
    assert r0.status_code==202 and r0.json()['telegram_sent_automatically'] is False
    assert db.query(Job).filter_by(kind='send_report').count()==0
    # Clear active jobs, test deliver=True + double-click deduplication + immediate scheduled_at (no delivery_minutes wait)
    db.query(Job).delete();db.commit()
    before=now()
    r1=admin.post('/api/v1/research/refresh',json={'flow_id':HOLIDAY_FLOW_ID,'deliver':True},headers=H)
    r2=admin.post('/api/v1/research/refresh',json={'flow_id':HOLIDAY_FLOW_ID,'deliver':True},headers=H)
    assert r1.status_code==202 and r2.status_code==202 and r1.json()['telegram_sent_automatically'] is True
    assert r1.json()['run']['id']==r2.json()['run']['id']
    sends=list(db.scalars(select(Job).where(Job.kind=='send_report')))
    assert len(sends)==1 and sends[0].scheduled_at<=before+timedelta(seconds=30)
    # Same double-click protection on /workflow-events/{eid}/run?deliver=true
    r3=admin.post(f'/api/v1/workflow-events/{HOLIDAY_FLOW_ID}/run?deliver=true',headers=H)
    assert r3.status_code==202 and r3.json().get('already_running') is True
    assert db.query(Job).filter_by(kind='send_report').count()==1
