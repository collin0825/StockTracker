"""Non-trading-day digest: news since the last sent report, watchlist announcements, and any newer US/macro data."""
import re
from datetime import datetime,time,timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo
from sqlalchemy import func,or_,select
from .connectors import api_key
from .core.auth import system_owner
from .data import digest,json_value,latest_bars,number
from .db import now
from .models import Event,Fact,Instrument,Outbox,Report,Source,TradingDay,WorkflowEvent
from .modules.compose.data import HOLIDAY_RULE_LIMIT,HOLIDAY_RULE_SECONDARY_MAX,NEWS_DAYS,TAIPEI,brief,is_primary_holiday_source,last_close,news,occasion
from .research_context import ordered_watchlist

HOLIDAY_FLOW_ID='event-holiday'
HOLIDAY_SOURCES=['twse_announcements','tpex_announcements','alpha_vantage','fred','fed_rss','cna_finance','cna_technology','cna_world']
WEEKDAY='一二三四五六日'
NY=ZoneInfo('America/New_York')
# Fixed US market holidays (month, day); weekend observation is handled in expected_us_session.
US_FIXED_HOLIDAYS={(1,1),(6,19),(7,4),(12,25)}

HOLIDAY_DIGEST_PROMPT=(
    '你是繁體中文財經新聞編輯，正在整理台股休市日的新消息。只看上一份報告之後的新聞與公告，選出兩到三件最值得留意的重點，'
    '同一件事的多篇報導合併成一項，說明發生了什麼以及可能影響哪些產業。只有標題的新聞不要延伸推測；不要預測未來走勢，'
    '也不要憑空列出沒有資料依據的行事曆或數據日程。沒有重要新消息時直接說明。'
)
HOLIDAY_REPORT_PROMPT=(
    '你是繁體中文市場研究助理，正在撰寫台股休市日整理。只根據上一份報告以來的新聞重點、自選股公告與已更新的美股總經資料，'
    '整理兩到三個最值得留意的重點；沒有新進展的主題不要硬湊。台股今日休市，不要重複分析台股前一日收盤或產業排行；'
    '不要預測開盤走勢，也不要寫出資料裡沒有的下週行事曆或事件日程。每個重點附上反向觀察與失效條件，資料不足的地方直接說明。'
)


def is_holiday_flow(db,flow_id=None,payload=None):
    fid=flow_id or (payload or {}).get('event_id')
    if not fid:return False
    if fid==HOLIDAY_FLOW_ID:return True
    flow=db.get(WorkflowEvent,fid)
    return bool(flow and (flow.config or {}).get('kind')=='holiday')


def holiday_name(note):
    text=' '.join((note or '').split())
    if not text:return ''
    head=text.split()[0]
    if '補假' in text and '補假' not in head:return f'{head}（補假）'
    return head


def closure_reason(db,day):
    td=db.get(TradingDay,day)
    if td and not td.is_open and td.note:
        name=holiday_name(td.note)
        if name:return name
    if day.weekday()==5:return '週六'
    if day.weekday()==6:return '週日'
    return '休市日'


def next_trading_day(db,day):
    from .workflows import is_trading_day
    d=day+timedelta(days=1)
    for _ in range(31):
        if is_trading_day(db,d):return d
        d+=timedelta(days=1)
    return d


def holiday_title(label,cutoff,rerun=False):
    local=cutoff.astimezone(TAIPEI)
    base=f'{label or "休市日整理"}・{local:%m/%d}（{WEEKDAY[local.weekday()]}）'
    return base+'（重新整理）' if rerun else base


def _same_flow(report,flow_id):
    ev=report.evidence if isinstance(report.evidence,dict) else {}
    return ev.get('event_id')==flow_id or (flow_id==HOLIDAY_FLOW_ID and bool(ev.get('holiday')))


def previous_sent_report(db,user_id,cutoff,skip_same_day_flow=None):
    """The newest sent report of this person strictly before `cutoff`.
    When `skip_same_day_flow` is set (manual re-run), returns (prev, skipped_today) skipping reports of the same flow on the
    same Taipei day so a same-day re-run covers the morning window plus newer events."""
    from .workflows import owned_by
    owner=user_id or (system_owner(db).id if system_owner(db) else None)
    if not owner:return (None,False) if skip_same_day_flow else None
    rows=list(db.scalars(
        select(Report)
        .join(Outbox,Outbox.report_id==Report.id)
        .where(owned_by(db,Report,owner),Outbox.status=='sent',Report.cutoff<cutoff)
        .order_by(Report.cutoff.desc(),Report.created_at.desc())
        .limit(20)
    ))
    if not skip_same_day_flow:return rows[0] if rows else None
    day=cutoff.astimezone(TAIPEI).date();skipped=False
    for r in rows:
        if r.cutoff.astimezone(TAIPEI).date()==day and _same_flow(r,skip_same_day_flow):
            skipped=True;continue
        return r,skipped
    return None,skipped


def reported_event_ids(report):
    if not report or not isinstance(report.evidence,dict):return set()
    ids={x['id'] for x in report.evidence.get('items',[]) if isinstance(x,dict) and x.get('type') in ('news','watchlist_news') and x.get('id')}
    ids.update(x for x in report.evidence.get('reported_event_ids',[]) if isinstance(x,str))
    return ids


def news_window(db,user_id,cutoff,skip_same_day_flow=None):
    """(since, exclude_ids, prev_report, rerun): strictly after the previous sent report (or last close when none was sent yet)."""
    if skip_same_day_flow:prev,rerun=previous_sent_report(db,user_id,cutoff,skip_same_day_flow)
    else:prev,rerun=previous_sent_report(db,user_id,cutoff),False
    if prev:return prev.cutoff,reported_event_ids(prev),prev,rerun
    return last_close(db,cutoff),set(),None,rerun


def _is_us_fixed_holiday(day):
    if (day.month,day.day) in US_FIXED_HOLIDAYS:return True
    # Observed Friday for Saturday holiday, observed Monday for Sunday holiday.
    if day.weekday()==4 and ((day+timedelta(days=1)).month,(day+timedelta(days=1)).day) in US_FIXED_HOLIDAYS:return True
    if day.weekday()==0 and ((day-timedelta(days=1)).month,(day-timedelta(days=1)).day) in US_FIXED_HOLIDAYS:return True
    return False


def expected_us_session(cutoff):
    """Latest completed US regular session date before `cutoff` (weekend and major fixed US holidays skipped)."""
    ny=cutoff.astimezone(NY)
    d=ny.date()-timedelta(days=1) if ny.hour<16 else ny.date()
    for _ in range(14):
        if d.weekday()<5 and not _is_us_fixed_holiday(d):return d
        d-=timedelta(days=1)
    return d


def _watchlist_news(db,watched,cutoff,since,exclude):
    at=func.coalesce(Event.published_at,Event.first_seen_at)
    found=[]
    for inst in watched:
        about=[Event.tags.contains([inst.id]),Event.title.regexp_match('(^|[^0-9])'+re.escape(inst.code)+'([^0-9]|$)')]
        if len(inst.name)>1:about.append(Event.title.contains(inst.name,autoescape=True))
        cond=[Event.first_seen_at<=cutoff,Event.first_seen_at>since,at<=cutoff,at>=cutoff-timedelta(days=NEWS_DAYS),or_(*about)]
        if exclude:cond.append(Event.id.notin_(list(exclude)))
        rows=list(db.scalars(select(Event).where(*cond).order_by(at.desc(),Event.id).limit(5)))
        if rows:found.append((inst,rows))
    return found


def _us_and_macro(db,cutoff,prev_cutoff):
    lines=[];items=[];us_updated=0;macro_updated=0;latest_us_date=None
    us_insts=list(db.scalars(select(Instrument).where(Instrument.market=='US').order_by(Instrument.code)))
    floor_date=(cutoff.astimezone(TAIPEI).date()-timedelta(days=NEWS_DAYS)).isoformat()
    for inst in us_insts:
        bars=latest_bars(db,inst.id,cutoff)
        if not bars:continue
        last=bars[-1]
        if latest_us_date is None or last['date']>latest_us_date:latest_us_date=last['date']
        prev_bars=latest_bars(db,inst.id,prev_cutoff) if prev_cutoff else []
        prev_date=prev_bars[-1]['date'] if prev_bars else None
        is_new=(last['date']>prev_date) if prev_date else (last['date']>=floor_date)
        if not is_new:continue
        change=last['close']/bars[-2]['close']-1 if len(bars)>1 else None
        lines.append(inst.code+'｜美股交易日 '+last['date']+f' 收 {last["close"]:,.2f}'+(f'（{change:+.2%}）' if change is not None else ''))
        items.append({'id':'us:'+inst.code+':'+last['digest'][:10],'type':'us_market','content':last})
        us_updated+=1
    macro_now={};macro_prev={}
    for fact in db.scalars(select(Fact).where(Fact.dataset.like('macro:%'),Fact.ingested_at<=cutoff).order_by(Fact.ingested_at,Fact.id)):
        macro_now[fact.dataset]=fact
        if prev_cutoff and fact.ingested_at<=prev_cutoff:macro_prev[fact.dataset]=fact
    def latest_obs(fact,limit_date):
        if not fact:return None
        return next((x for x in fact.payload.get('observations',[]) if number(x.get('value')) is not None and x.get('date','')<=limit_date),None)
    cut_iso=cutoff.date().isoformat();prev_iso=prev_cutoff.date().isoformat() if prev_cutoff else None
    for name,fact in macro_now.items():
        val=latest_obs(fact,cut_iso)
        if not val:continue
        old_val=latest_obs(macro_prev.get(name),prev_iso) if prev_iso else None
        if old_val and val.get('date','')<=old_val.get('date',''):continue
        if not prev_iso and val.get('date','')<floor_date:continue
        lines.append(name.removeprefix('macro:')+'｜'+val['date']+'｜'+str(val['value']))
        items.append({'id':'macro:'+name,'type':'macro','source':fact.source,'content':val})
        macro_updated+=1
    us_status=macro_status=None
    if not us_updated:
        us_source=db.get(Source,'alpha_vantage')
        if us_source and us_source.key_ref and not api_key(us_source.key_ref):us_status='美股資料未抓到（尚未設定 Alpha Vantage 金鑰）'
        elif us_source and us_source.status=='error':us_status='美股資料抓取失敗，尚未取得最新收盤'
        elif not latest_us_date:us_status='美股資料尚未抓到'
        else:
            expected=expected_us_session(cutoff)
            synced_after=bool(us_source and us_source.status=='ok' and us_source.last_success_at and us_source.last_success_at>=datetime.combine(expected,time(17,0),NY))
            if latest_us_date>=expected.isoformat() or synced_after:us_status='美股休市，自上一份報告以來沒有新的收盤資料'
            else:us_status='美股資料尚未更新（未抓到最新收盤）'
    if not macro_updated:
        fred_source=db.get(Source,'fred')
        if fred_source and fred_source.key_ref and not api_key(fred_source.key_ref):macro_status='總經資料未抓到（尚未設定 FRED 金鑰）'
        elif fred_source and fred_source.status=='error':macro_status='總經資料抓取失敗'
        elif not macro_now:macro_status='總經序列尚未抓到'
        else:macro_status='總經序列沒有新發布'
    if not us_updated and not macro_updated:
        lines.append(f'{us_status}；{macro_status}。')
    elif not us_updated:
        lines.append(f'{us_status}。')
    elif not macro_updated:
        lines.append(f'{macro_status}。')
    return lines,items,{'us_updated':us_updated,'macro_updated':macro_updated,'us_status':us_status,'macro_status':macro_status}


def gather_holiday(db,cutoff,user_id,handed=(),manual=False,flow_id=None):
    """Compact non-trading-day evidence and rule sections: no repeated TW tables, sectors, strategies or charts."""
    from .flow_steps import BY_ID
    from .workflows import findings
    local=cutoff.astimezone(TAIPEI);day=local.date()
    reason=closure_reason(db,day);nxt=next_trading_day(db,day)
    since,exclude,prev,rerun=news_window(db,user_id,cutoff,skip_same_day_flow=(flow_id or HOLIDAY_FLOW_ID) if manual else None)
    fresh_news=news(db,cutoff,limit=20,length=250,since=since,exclude=exclude,holiday=True)
    watched=ordered_watchlist(db,user_id) if user_id else []
    watch_hits=_watchlist_news(db,watched,cutoff,since,exclude)
    us_lines,us_items,us_meta=_us_and_macro(db,cutoff,prev.cutoff if prev else None)
    items=list(fresh_news)+list(us_items)
    seen_ids={x['id'] for x in fresh_news}
    for inst,rows in watch_hits:
        for ev in rows:
            if ev.id in seen_ids:continue
            seen_ids.add(ev.id)
            items.append({'id':ev.id,'type':'watchlist_news','stock':f'{inst.code} {inst.name}','title':ev.title,'summary':brief(ev,200),'source':ev.source,'url':ev.url})
    lines=[f'今日休市（{reason}），下一個交易日：{nxt:%m/%d}（{WEEKDAY[nxt.weekday()]}）。']
    index=latest_bars(db,'TWSE:TAIEX',cutoff)
    if index:
        bar=index[-1];delta=bar['close']/index[-2]['close']-1 if len(index)>1 else None
        lines.append(f'台股最後交易日（{bar["date"]}）加權指數收 {bar["close"]:,.2f} 點'+(f'（{delta:+.2%}）' if delta is not None else '')+'。')
    digest_row=next((r for r in handed if r.step=='digest' and r.status=='ok' and r.model),None)
    if digest_row and fresh_news:
        lines+=findings(db,digest_row)
    else:
        lines+=['','【新聞重點】']
        if fresh_news:
            sec=[ev for ev in fresh_news if not is_primary_holiday_source(ev.get('source'))][:HOLIDAY_RULE_SECONDARY_MAX]
            pri=[ev for ev in fresh_news if is_primary_holiday_source(ev.get('source'))][:max(0,HOLIDAY_RULE_LIMIT-len(sec))]
            for ev in pri+sec:lines+=['▸ '+ev['title'],ev['url']]
        else:lines.append('沒有新的重要消息。')
    lines+=['','【自選股新聞與公告】']
    if not watched:lines.append('尚未加入自選股。')
    elif not watch_hits:lines.append('自選股自上一份報告以來沒有新的新聞或公告。')
    else:
        for inst,rows in watch_hits:
            lines.append(f'▸ {inst.code} {inst.name}')
            for ev in rows[:3]:lines+=['  • '+ev.title,ev.url]
    lines+=['','【美股與總經】']+us_lines
    sources=list(db.scalars(select(Source).where(Source.id.in_(HOLIDAY_SOURCES),Source.enabled.is_(True))))
    return SimpleNamespace(
        lines=lines,items=items,old={},occasion={**occasion(db,cutoff),'holiday':reason,'next_trading_day':nxt.isoformat()},
        has_updates=bool(fresh_news or watch_hits or us_items),
        fresh_news=fresh_news,watch_hits=watch_hits,us_meta=us_meta,since=since,rerun=rerun,
        reported_event_ids=sorted(seen_ids),sources=sources,
    )
