import math
from datetime import datetime,timedelta,timezone
from decimal import Decimal
from time import monotonic
from types import SimpleNamespace
from zoneinfo import ZoneInfo
from sqlalchemy import select,func
from sqlalchemy.dialects.postgresql import insert
from .config import settings
from .db import transaction,now
from .models import Job,Agent,Provider,Source,Bar,Fact,Instrument,Report,Outbox,Backtest,TradingDay,PaperAccount,PaperOrder,Position,CashEntry,AlertRule,Alert,Event
from .data import public,json_value,latest_bars,research,screener,digest,number
from .connectors import sync_source,client,save_fact,api_key,config_adapter
from .schemas import BacktestRequest
from .engine import run_backtest,execution_price,commission
from .llm import analyze
from .llm_routing import analyze_routed,shareable
from .runtime import llm_flags
from .telegram import configuration as telegram_configuration,ready as telegram_ready
from .core.auth import system_owner
from .modules.prompts.service import at_start
from .flow_steps import AI_OFF,BY_ID,Handed,handed_over,keep,quality_result,screen_result,thinking,tokens


def enqueue(db,kind,payload=None,queue=None,dedup_key=None,priority=50,deadline=None):
    if dedup_key:
        existing=db.scalar(select(Job).where(Job.dedup_key==dedup_key))
        if existing:return existing
    queue=queue or ('backtest' if kind=='backtest' else 'data' if kind=='source_sync' else 'monitor' if kind=='monitor_quote' else 'research')
    job=Job(kind=kind,queue=queue,payload=json_value(payload or {}),dedup_key=dedup_key,priority=priority,deadline_at=deadline)
    db.add(job)
    db.flush()
    return job


def is_trading_day(db,day):
    override=db.get(TradingDay,day)
    return override.is_open if override else day.weekday()<5


def quality(db,cutoff=None):
    cutoff=cutoff or now()
    local=cutoff.astimezone(ZoneInfo('Asia/Taipei'))
    expected=local.date()
    if local.hour<14:expected-=timedelta(days=1)
    while not is_trading_day(db,expected):expected-=timedelta(days=1)
    rows=db.execute(select(Bar.source,func.max(Bar.date),func.count()).where(Bar.ingested_at<=cutoff).group_by(Bar.source)).all()
    sources=[{'source':s,'latest_date':d.isoformat(),'rows':n,'stale':d<expected} for s,d,n in rows]
    issues=[]
    for key in ['twse','tpex']:
        candidates=[x for x in sources if x['source'] in (key,key+'_latest')]
        item=max(candidates,key=lambda x:x['latest_date']) if candidates else None
        if not item:issues.append(f'{key} 尚無行情')
        elif item['stale']:issues.append(f'{key} 行情尚未到 {expected}')
    years=db.scalars(select(Fact).where(Fact.dataset=='calendar_coverage').order_by(Fact.ingested_at.desc()).limit(1)).first()
    if not years or local.year not in years.payload.get('years',[]):issues.append('交易日曆未覆蓋本年度，暫以星期與手動例外判斷')
    return {'as_of':cutoff.isoformat(),'expected_tw_session':expected.isoformat(),'sources':sources,'issues':issues,'status':'partial' if issues else 'ok'}


def report_owner(db,row):
    """Whose report or delivery this is; rows from before ownership existed belong to the system owner."""
    if row.user_id:return row.user_id
    owner=system_owner(db)
    return owner.id if owner else None


def owned_by(db,model,user_id):
    """SQL condition: rows of this person, plus unowned rows for the system owner."""
    owner=system_owner(db)
    return model.user_id==user_id if not owner or owner.id!=user_id else (model.user_id==user_id)|model.user_id.is_(None)


def findings(db,row):
    """What an earlier step found, as a section of a report."""
    step=BY_ID.get(row.step);lines=['','【'+(step.heading if step and step.heading else row.name)+'】',*([step.intro] if step and step.intro and row.model else []),row.output['summary']]
    quoted=[i for x in row.output['findings'] for i in x['evidence_ids']];titles=dict(db.execute(select(Event.id,Event.title).where(Event.id.in_(quoted))).all()) if quoted else {}
    for x in row.output['findings']:lines+=['▸ '+x['topic']+'：'+x['text']]+['  • 依據：'+titles[i] for i in x['evidence_ids'] if i in titles]
    return lines


def why_not(attempts):return next((x['why'] for x in reversed(attempts) if x.get('why')),'')


def used_model(db,aid,attempts,provider_id=None):
    pid=(attempts[-1].get('provider_id') if attempts else None) or provider_id or db.get(Agent,aid).provider_id;row=db.get(Provider,pid) if pid else None
    return {'provider_id':pid or '','model':row.model if row else ''}


def gather(db,cutoff,user_id,handed=()):
    """Everything a report says without a model, and the evidence a model may use for the rest. `handed`: results of the
    steps before it, of which some have a place of their own in a report."""
    from .research_context import ordered_watchlist,industry_map,industry
    from .sector_analysis import market_industries
    from .modules.compose.data import MARKET,NO_NEWS,news,occasion,whole_market
    from .evidence import in_turn
    health=quality(db,cutoff);items=[]
    watched=ordered_watchlist(db,user_id) if user_id else [];industries=industry_map(db,cutoff);groups={};snapshots=[];watch_series=[]
    analysis=market_industries(db,cutoff)
    lines=['','【整體市場・大盤】']
    index=latest_bars(db,'TWSE:TAIEX',cutoff);whole,old=whole_market(analysis,{'id':'market:'+index[-1]['digest'][:16],'type':'market','source':index[-1]['source'],'content':index[-1]} if index else None);items+=whole
    if index:
        bar=index[-1];delta=bar['close']/index[-2]['close']-1 if len(index)>1 else None
        lines.append(f'加權指數｜{bar["date"]} 收 {bar["close"]:,.2f} 點'+(f'｜{delta:+.2%}' if delta is not None else ''))
    else:lines.append('加權指數尚無資料，不以個股或示範價格代替。')
    coverage=analysis['coverage']
    for amount in analysis.get('market_institutional_amounts',[]):
        if amount['investor'] in ('合計','三大法人合計'):lines.append(amount['market']+' 三大法人｜'+amount['date']+f' 官方淨買賣 {amount["net_twd"]/1e8:+,.2f} 億元')
    lines+=['全市場普通股有效樣本 '+str(coverage['priced'])+' 檔；法人同日資料 '+str(coverage['institutional'])+' 檔。',
            '行情日期：'+'、'.join(k+' '+v for k,v in analysis['sessions'].items()),
            '籌碼日期：'+('、'.join(k+' '+v for k,v in analysis['chip_sessions'].items()) or '尚未取得'),
            '','【整體市場・產業籌碼與交易熱度】']
    sectors=analysis['industries']
    for row in sectors[:12]:
        line='▸ '+row['industry']+f'｜{row["stocks"]} 檔'
        if row['change'] is not None:line+=f'｜等權漲跌 {row["change"]:+.2%}'
        if row['turnover_twd'] is not None:line+=f'｜成交 {row["turnover_twd"]/1e8:,.1f} 億元（{row["turnover_share"]:.1%}）'
        if row['institutional_net_estimate_twd'] is not None:line+=f'｜法人淨額估算 {row["institutional_net_estimate_twd"]/1e8:+,.1f} 億元'
        else:line+='｜法人同日數據待補'
        lines.append(line)
    if not sectors:lines.append('全市場行情尚未到齊；分析不依賴自選股，來源補齊後即可顯示。')
    lines+=['產業漲跌為普通股等權樣本平均；成交額是交易熱度。法人淨額以淨買賣股數乘同日收盤價估算，非實際成交金額。']
    lines+=['','【美股與總經】'];us_count=0;macro_count=0
    for inst in db.scalars(select(Instrument).where(Instrument.market=='US').order_by(Instrument.code)):
        bars=latest_bars(db,inst.id,cutoff)
        if not bars:continue
        last=bars[-1];change=last['close']/bars[-2]['close']-1 if len(bars)>1 else None
        lines.append(inst.code+'｜美股交易日 '+last['date']+f' 收 {last["close"]:,.2f}'+(f'（{change:+.2%}）' if change is not None else ''))
        items.append({'id':'us:'+inst.code+':'+last['digest'][:10],'type':'us_market','content':last});us_count+=1
    if not us_count:lines.append('美股日線尚未取得；可提供免費 Alpha Vantage Key 補上，不以模型猜測昨夜收盤。')
    macro={}
    for fact in db.scalars(select(Fact).where(Fact.dataset.like('macro:%'),Fact.ingested_at<=cutoff).order_by(Fact.ingested_at,Fact.id)):macro[fact.dataset]=fact
    for name,fact in macro.items():
        value=next((x for x in fact.payload.get('observations',[]) if number(x.get('value')) is not None and x.get('date','')<=cutoff.date().isoformat()),None)
        if value:
            lines.append(name.removeprefix('macro:')+'｜'+value['date']+'｜'+str(value['value']))
            items.append({'id':'macro:'+name,'type':'macro','source':fact.source,'content':value});macro_count+=1
    if not macro_count:lines.append('FRED 總經序列尚未取得，免費 API Key 可在資料來源管理保存。')
    selected_sectors=[]
    for row in sectors[:4]+sorted([x for x in sectors if x['change'] is not None],key=lambda x:x['change'])[:2]+sorted([x for x in sectors if x['change'] is not None],key=lambda x:x['change'],reverse=True)[:2]:
        if row['industry'] not in selected_sectors:
            selected_sectors.append(row['industry']);items.append({'id':'sector:'+digest(row['industry'])[:12],'type':'industry','content':{k:v for k,v in row.items() if k not in ('news',)}})
    lines+=['','【我的自選股】']
    for inst in watched:
        bars=latest_bars(db,inst.id,cutoff);sector=industry(inst,industries)
        data={'instrument':public(inst),'industry':sector,'bars_available':len(bars),'date':bars[-1]['date'] if bars else None,'close':bars[-1]['close'] if bars else None,'change':bars[-1]['close']/bars[-2]['close']-1 if len(bars)>1 else None}
        snapshots.append(data);groups.setdefault(sector,[]).append(data)
        if bars:
            items.append({'id':'watch:'+inst.code+':'+bars[-1]['digest'][:12],'type':'watch','content':{**data,'instrument':{**data['instrument'],'market':MARKET.get(inst.market,inst.market)}}})
            if len(watch_series)<4:watch_series.append({'name':inst.code+' '+inst.name,'bars':bars[-60:]})
    for sector,rows in groups.items():
        lines.append('▸ '+sector+f'｜自選 {len(rows)} 檔')
        for x in rows:lines.append('  • '+x['instrument']['code']+' '+x['instrument']['name']+(f'｜{x["date"]} 收 {x["close"]:,.2f}'+(f'（{x["change"]:+.2%}）' if x['change'] is not None else '') if x['close'] is not None else '｜等待歷史資料'))
    if not watched:lines.append('尚未加入自選股；上方整體產業分析仍照常產生。加入後自動安排三年歷史。')
    for row in handed:
        if row.step in BY_ID and BY_ID[row.step].heading and row.status=='ok':lines+=findings(db,row)
    latest=news(db,cutoff,12,200);items+=latest;old|={} if latest else {'news':[NO_NEWS]}
    lines+=['','【產業與全球消息】'];event_groups={}
    for event in analysis['events']:
        category=event['industries'][0];event_groups.setdefault(category,[]).append(event)
    for category,entries in event_groups.items():
        lines.append('▸ '+category)
        for event in entries[:3]:lines+=['  • '+event['title'],event['url']]
    if not analysis['events']:lines.append('尚無已收集事件，不能視為沒有新消息。')
    lines+=['','【資料來源與完整性】']
    lines+=['• '+x for x in health['issues']] or ['• 台股日線與交易日曆已更新。']
    sources=list(db.scalars(select(Source).where(Source.enabled.is_(True))))
    missing=[s.name for s in sources if s.key_ref and not api_key(s.key_ref)]
    if missing:lines.append('• 選配來源尚未提供金鑰：'+'、'.join(missing))
    lines+=['• '+x for x in analysis['methodology']]
    lines.append('• 原始價格未還原權息；股價為已入庫收盤／歷史資料，非即時盤勢。')
    from .strategy_reports import report_section
    strategy_lines,strategy_analysis,strategy_chart=report_section(db,cutoff,user_id)
    lines+=strategy_lines
    # The best of every strategy before the second best of any, as not all of them may fit into a model.
    for group,candidate in in_turn([[(group,x) for x in group['rows']] for group in strategy_analysis['strategies']]):
        inst_info=candidate['instrument'];items.append({'id':'candidate:'+group['strategy_id']+':'+inst_info['id'],'type':'strategy_candidate','content':{'strategy':group['name'],'instrument':{**inst_info,'market':MARKET.get(inst_info.get('market'),inst_info.get('market'))},'industry':candidate['industry'],'score':candidate['score'],'reasons':candidate['reasons'],'missing':candidate['missing']}})
    return SimpleNamespace(lines=lines,items=items,old=old,occasion=occasion(db,cutoff),health=health,index=index,sectors=sectors,analysis=analysis,sources=sources,snapshots=snapshots,groups=groups,watch_series=watch_series,strategy_analysis=strategy_analysis,strategy_chart=strategy_chart)


def opinions(handed):
    """One line on what each role thinks, one on where they differ, and one on who is missing."""
    from .step_output import NONE
    asked=[x for x in handed.results if x.step not in BY_ID];views={}
    for x in asked:
        if x.output['stance'] not in (NONE,'中立'):views.setdefault(x.output['stance'],[]).append(x.name)
    out=['各角色看法：'+'｜'.join(x.name+(' '+x.output['stance'] if x.output['stance']!=NONE else ' 已完成' if x.model else ' '+x.output['summary'].rstrip('。')) for x in asked)] if asked else []
    if len(views)>1:out.append('意見不同：'+'；'.join(k+'—'+'、'.join(v) for k,v in views.items()))
    return out+(['缺少的結果：'+'；'.join(x['role']+'（'+x['why']+'）' for x in handed.absent)] if handed.absent else [])


def conclusion(answer,objections):
    """What the last step of a flow with layers wrote, at the top of the report."""
    lines=['','【AI 彙整結論】','整體看法：'+answer['stance'],answer['summary']]
    for x in answer['observations']:lines+=['▸ '+x['topic']+'：'+x['summary'],'反向觀察：'+'；'.join(x['counterpoints']),'失效條件：'+x['invalidation']]
    if objections:lines+=['','對反方意見的回應：']+['• 對「'+x['about']+'」：'+x['text']+' → '+answer['replies'][k]['decision']+'，'+answer['replies'][k]['reason'] for k,x in objections.items()]
    return lines+(['待補資料：'+'；'.join(answer['missing_data'])] if answer['missing_data'] else [])


def _build_holiday_report(db,job_id,cutoff,user_id,payload,force_rules,provider_id,local_only,label,route,layered,handed):
    from .holiday_digest import HOLIDAY_FLOW_ID,gather_holiday,holiday_title
    from .modules.compose.questions import about_summary
    from .step_output import shell
    manual=(payload.get('run') or {}).get('trigger')=='manual' or bool(payload.get('manual_run'))
    flow_id=payload.get('event_id') or HOLIDAY_FLOW_ID
    found=gather_holiday(db,cutoff,user_id,handed.results,manual=manual,flow_id=flow_id);items=found.items
    title=holiday_title(label,cutoff,rerun=found.rerun)
    head=[title,f'報告 {job_id[:8]}｜資料截止 '+cutoff.astimezone(ZoneInfo('Asia/Taipei')).strftime('%Y-%m-%d %H:%M'),'模式：來源摘要'];lines=[]
    llm_result=None;route_attempts=[];prompt=question=None;started=monotonic();ask=(llm_flags(db)['enabled'] or local_only or route) and not force_rules
    no_news=not found.has_updates
    if ask and not no_news:
        prompt=at_start(db,'report',payload);think=thinking(route,BY_ID['report']);question=about_summary(found,user_id,handed,prompt,layered);items=question.evidence['items']
        try:
            llm_result,route_attempts=analyze_routed('A6',question.evidence,route=route,provider_id=provider_id,local_only=local_only,output_model=question.output,system_prompt=question.prompt,until=payload.get('finish_by'),think=think,tokens=tokens(think),said=True);llm_result=question.whole(llm_result)
            used_local=route_attempts[-1]['location']=='local' if route_attempts else local_only
            head[2]='模式：'+('地端模型整理' if used_local else '雲端模型整理')
            if layered:lines=conclusion(llm_result,question.objections)
            else:
                lines=['','【AI 整理重點】',llm_result['summary']]
                for finding in llm_result['observations']:lines+=['▸ '+finding['topic']+'：'+finding['summary'],'反向觀察：'+'；'.join(finding['counterpoints']),'失效條件：'+finding['invalidation']]
                if llm_result['missing_data']:lines.append('待補資料：'+'；'.join(llm_result['missing_data']))
        except ValueError as exc:
            route_attempts=getattr(exc,'attempts',None) or [{'status':'failed','reason':str(exc),'why':getattr(exc,'why',str(exc)),**{k:v for k,v in x.items() if k in ('think','check','said','words','seconds')}} for x in getattr(exc,'done',None) or [{}]]
            head[2]='模式：來源摘要（AI 未完成，改列新聞標題）'
            lines=['','AI 未完成或輸出驗證失敗，改列來源新聞標題。']
    elif ask and no_news:
        head[2]='模式：休市日無新消息'
        keep(db,payload,'ok',shell('綜合研判','ok',summary='沒有新的重要消息。'),seconds=monotonic()-started,job_id=job_id,user_id=user_id)
    if layered and (handed.results or handed.absent):
        lines+=['']+opinions(handed)
    body=[*head,*found.lines[:1],*lines,*found.lines[1:]] if (llm_result or layered) else [*head,*found.lines,*lines]
    source_snapshot=[{'id':s.id,'name':s.name,'url':s.url,'status':s.status,'last_success_at':s.last_success_at,'key_required':bool(s.key_ref)} for s in found.sources]
    report=Report(id=job_id,user_id=user_id,title=title,cutoff=cutoff,status='ai_reviewed' if llm_result else 'rules_only',content='\n'.join(body),
        evidence=json_value({'holiday':True,'event_id':flow_id,'rerun':found.rerun,'no_news':no_news,'since':found.since,'reported_event_ids':found.reported_event_ids,'us_meta':found.us_meta,'items':items,'watchlist_snapshot':[],'charts':{},
        **({'prompt':prompt.ref} if prompt else {}),**({'layered':True,'absent':handed.absent,'objections':question.objections if question else {}} if layered else {}),
        'steps':[{'step':x.step,'name':x.name,'output':x.output,'prompt':x.prompt,'model':x.model} for x in handed.results],
        'source_snapshot':source_snapshot,'route':route,'route_attempts':shareable(route_attempts),'local_only':local_only,'provider_override':provider_id}),llm_result=llm_result)
    db.add(report);db.flush()
    if prompt:
        result=question.result(llm_result) if llm_result else None
        keep(db,payload,'ok' if result else 'fallback',result,'' if result else why_not(route_attempts),monotonic()-started,**used_model(db,'A6',route_attempts,provider_id),prompt=prompt.ref,job_id=job_id,user_id=user_id,evidence=question.behind(result) if result else (),attempts=route_attempts)
    return report


def build_report(db,job_id,cutoff=None,force_rules=False,provider_id=None,local_only=False,label=None,route=None,user_id=None,payload=None):
    """`payload`: of the job, when it is a step of a flow."""
    from .holiday_digest import is_holiday_flow
    from .modules.compose.questions import about_summary
    existing=db.get(Report,job_id)
    if existing:return existing
    cutoff=cutoff or now()
    # A report contains one person's watchlist and strategies. Scheduled AI reports are the system owner's.
    if not user_id:
        owner=system_owner(db);user_id=owner.id if owner else None
    payload=payload or {};layered='version' in (payload.get('run') or {});handed=handed_over(db,payload,user_id)
    if is_holiday_flow(db,payload=payload):
        return _build_holiday_report(db,job_id,cutoff,user_id,payload,force_rules,provider_id,local_only,label,route,layered,handed)
    found=gather(db,cutoff,user_id,handed.results);items=found.items
    title=(label or '台股研究')+'・'+cutoff.astimezone(ZoneInfo('Asia/Taipei')).strftime('%m/%d')
    head=[title,f'報告 {job_id[:8]}｜資料截止 '+cutoff.astimezone(ZoneInfo('Asia/Taipei')).strftime('%Y-%m-%d %H:%M'),'模式：來源與規則摘要'];lines=[]
    llm_result=None;route_attempts=[];prompt=question=None;started=monotonic();ask=(llm_flags(db)['enabled'] or local_only or route) and not force_rules
    if ask:
        prompt=at_start(db,'report',payload);think=thinking(route,BY_ID['report']);question=about_summary(found,user_id,handed,prompt,layered);items=question.evidence['items']
        try:
            llm_result,route_attempts=analyze_routed('A6',question.evidence,route=route,provider_id=provider_id,local_only=local_only,output_model=question.output,system_prompt=question.prompt,until=payload.get('finish_by'),think=think,tokens=tokens(think),said=True);llm_result=question.whole(llm_result)
            used_local=route_attempts[-1]['location']=='local' if route_attempts else local_only
            head[2]='模式：'+('地端模型研判' if used_local else '雲端模型研判')
            if layered:lines=conclusion(llm_result,question.objections)
            else:
                lines=['','【AI 綜合研判】',llm_result['summary']]
                for finding in llm_result['observations']:lines+=['▸ '+finding['topic']+'：'+finding['summary'],'反向觀察：'+'；'.join(finding['counterpoints']),'失效條件：'+finding['invalidation']]
                if llm_result['missing_data']:lines.append('待補資料：'+'；'.join(llm_result['missing_data']))
        except ValueError as exc:
            route_attempts=getattr(exc,'attempts',None) or [{'status':'failed','reason':str(exc),'why':getattr(exc,'why',str(exc)),**{k:v for k,v in x.items() if k in ('think','check','said','words','seconds')}} for x in getattr(exc,'done',None) or [{}]]
            head[2]='模式：來源與規則摘要（AI 未通過驗證）'
            lines=([''] if layered else [])+['AI 未完成或輸出驗證失敗，已使用規則報告；詳細原因見模型用量。']
    if layered:
        # The conclusion comes first, then one line about everybody; each result in full is on the website (evidence.steps).
        lines+=['']+opinions(handed) if handed.results or handed.absent else []
        if not llm_result:lines+=['▸ '+x.name+'：'+x.output['summary'] for x in handed.results if x.model and x.step not in BY_ID]
        lines=[*head,*lines,*found.lines]
    else:lines=[*head,*found.lines,*lines]
    market_snapshot={k:v for k,v in found.analysis.items() if k!='stocks'}
    chart_sectors=[{k:v for k,v in row.items() if k!='news'} for row in found.sectors]
    source_snapshot=[{'id':s.id,'name':s.name,'url':s.url,'status':s.status,'last_success_at':s.last_success_at,'key_required':bool(s.key_ref)} for s in found.sources]
    report=Report(id=job_id,user_id=user_id,title=title,cutoff=cutoff,status='ai_reviewed' if llm_result else 'rules_only',content='\n'.join(lines),
        evidence=json_value({'quality':found.health,'items':items,'watchlist_snapshot':found.snapshots,'industries':found.groups,'market_analysis':market_snapshot,
        **({'prompt':prompt.ref} if prompt else {}),**({'layered':True,'absent':handed.absent,'objections':question.objections if question else {}} if layered else {}),
        'steps':[{'step':x.step,'name':x.name,'output':x.output,'prompt':x.prompt,'model':x.model} for x in handed.results],
        'strategy_analysis':found.strategy_analysis,'charts':{'strategy_candidates':found.strategy_chart,'index':found.index[-60:],'sectors':chart_sectors,'watchlist':found.watch_series},'source_snapshot':source_snapshot,'route':route,'route_attempts':shareable(route_attempts),'local_only':local_only,'provider_override':provider_id}),llm_result=llm_result)
    db.add(report);db.flush()
    if prompt:
        result=question.result(llm_result) if llm_result else None
        keep(db,payload,'ok' if result else 'fallback',result,'' if result else why_not(route_attempts),monotonic()-started,**used_model(db,'A6',route_attempts,provider_id),prompt=prompt.ref,job_id=job_id,user_id=user_id,evidence=question.behind(result) if result else (),attempts=route_attempts)
    return report


def create_outbox(db,report):
    existing=db.scalar(select(Outbox).where(Outbox.report_id==report.id))
    if existing:return existing
    owner_id=report_owner(db,report)
    from .telegram import split_text
    parts=split_text(report.content)
    if telegram_configuration(db,owner_id).get('include_charts',True) and report.evidence.get('charts'):
        parts.insert(0,{'type':'photo','report_id':report.id,'caption':report.title+'｜大盤、產業強弱、交易熱度及法人方向；方法與資料日期見報告。'})
    box=Outbox(report_id=report.id,user_id=owner_id,parts=parts)
    db.add(box)
    db.flush()
    return box


class NotSent(ValueError):
    """Telegram was out of reach and has certainly received nothing."""


def send_outbox(box_id):
    from .telegram import configuration,call
    with transaction() as db:
        box=db.scalar(select(Outbox).where(Outbox.id==box_id).with_for_update())
        config=configuration(db,report_owner(db,box))  # always the owner's own bot
        if not config['enabled']:raise ValueError('Telegram 發送已關閉，尚未發送訊息')
        if not config['token'] or not config['chat_id']:raise ValueError('尚未設定 Telegram 金鑰或 chat ID')
        if box.status=='sent':return {'status':'sent','duplicate_skipped':True}
        if box.status=='sending':raise ValueError('先前交付狀態未知，需人工核對，避免重複通知')
        if now()-box.created_at>timedelta(minutes=30):raise ValueError('報告已過期，不再自動重送')
        box.status='sending'
        box.attempts+=1
        parts=list(box.parts)
        delivered=list(box.message_ids)
    try:
        for i,part in enumerate(parts):
            if i<len(delivered):continue
            if isinstance(part,dict) and part.get('type')=='photo':
                from .report_charts import render_chart
                with transaction() as db:
                    report=db.get(Report,part['report_id'])
                    if not report:raise ValueError('報告已依保存期限清理，無法寄出舊圖表')
                    png=render_chart(report)
                result=call(config['token'],'sendPhoto',{'chat_id':config['chat_id'],'caption':part['caption']},photo=png)
            else:
                part=part if isinstance(part,dict) else {'text':part}
                result=call(config['token'],'sendMessage',{'chat_id':config['chat_id'],'text':part['text'],'link_preview_options':{'is_disabled':True},**({'reply_markup':{'inline_keyboard':part['keyboard']}} if part.get('keyboard') else {})})
            delivered.append(result['message_id'])
            with transaction() as db:db.get(Outbox,box_id).message_ids=list(delivered)
        with transaction() as db:db.get(Outbox,box_id).status='sent'
        return {'status':'sent','parts':len(delivered)}
    except Exception as exc:
        again=getattr(exc,'unsent',False) and not delivered and box.report_id.startswith('reminder:')   # a computer that just woke up has no network yet
        with transaction() as db:
            box=db.get(Outbox,box_id)
            if again:box.status='pending'
        if again:raise NotSent('暫時連不上 Telegram，稍後再試') from None
        with transaction() as db:
            box=db.get(Outbox,box_id)
            box.status='unknown'
            box.error='外部交付未確認，請核對 Telegram，避免盲目重送。'
        raise ValueError('Telegram 交付未確認；保留狀態待核對') from None


def process_paper(db,account_id):
    account=db.scalar(select(PaperAccount).where(PaperAccount.id==account_id).with_for_update())
    if not account:raise ValueError('找不到模擬帳戶')
    orders=db.scalars(select(PaperOrder).where(PaperOrder.account_id==account_id,PaperOrder.status=='pending').order_by(PaperOrder.submitted_at)).all()
    filled=0
    for order in orders:
        inst=db.get(Instrument,order.instrument_id)
        if inst.market not in ('TWSE','TPEX'):continue  # Demo never fills real forward accounts.
        day=order.submitted_at.astimezone(ZoneInfo('Asia/Taipei')).date()
        bar=next((b for b in latest_bars(db,order.instrument_id) if b['date']>day.isoformat()),None)
        if not bar:continue
        # Filled only after the next completed session's bar is ingested, never backfilled into the past.
        price=Decimal(str(execution_price(bar['open'],order.side,10)))
        if bar['high']==bar['low'] or not Decimal(str(bar['low']))<=price<=Decimal(str(bar['high'])):continue
        if order.quantity>int(bar['volume']*.01):continue
        notional=price*order.quantity
        fee=Decimal(commission(float(notional),14.25))
        tax=Decimal(math.ceil(float(notional)*.003)) if order.side=='sell' else Decimal(0)
        position=db.scalar(select(Position).where(Position.account_id==account_id,Position.instrument_id==order.instrument_id).with_for_update())
        if not position:
            position=Position(account_id=account_id,instrument_id=order.instrument_id,quantity=0,cost=0)
            db.add(position)
        if order.side=='buy':
            if account.cash<notional+fee:order.status='rejected';continue
            amount=-notional-fee
            position.quantity+=order.quantity
            position.cost+=notional+fee
        else:
            if position.quantity<order.quantity:order.status='rejected';continue
            position.cost-=position.cost*order.quantity/position.quantity
            position.quantity-=order.quantity
            amount=notional-fee-tax
        account.cash+=amount
        order.status='filled'
        order.fill_price=price
        order.fees=fee+tax
        order.filled_at=datetime.fromisoformat(bar['date']).replace(hour=9,tzinfo=ZoneInfo('Asia/Taipei'))
        db.add(CashEntry(account_id=account_id,order_id=order.id,amount=amount,kind=order.side))
        filled+=1
    return {'filled':filled,'waiting':sum(x.status=='pending' for x in orders)}


def monitor_quote(db,payload):
    stamp=datetime.fromisoformat(payload['event_time'])
    if stamp.tzinfo is None:raise ValueError('行情時間必須帶時區')
    if payload.get('mode')=='live':raise ValueError('正式行情 Connector 尚未接入；此版僅接受明示的重播輸入')
    rules=select(AlertRule).where(AlertRule.instrument_id==payload['instrument_id'],AlertRule.enabled.is_(True))
    # A replayed price is someone's hypothetical input: it only fires that user's own rules.
    if payload.get('user_id'):rules=rules.where(AlertRule.user_id==payload['user_id'])
    rules=db.scalars(rules.with_for_update()).all()
    triggered=[]
    for rule in rules:
        condition=Decimal(str(payload['price']))>=rule.price if rule.direction=='above' else Decimal(str(payload['price']))<=rule.price
        cooldown=rule.last_trigger_at is None or now()-rule.last_trigger_at>=timedelta(minutes=rule.cooldown_minutes)
        if condition and not rule.last_condition and cooldown:
            alert=Alert(rule_id=rule.id,instrument_id=rule.instrument_id,payload={**payload,'label':'歷史／手動重播，不是真實即時盯盤'})
            db.add(alert)
            triggered.append(rule.id)
            rule.last_trigger_at=now()
        rule.last_condition=condition
    return {'triggered':triggered,'mode':'replay','telegram_sent':False}


def handle_job(db,job):
    p=job.payload
    if job.kind=='strategy_screen':
        from .strategy_service import persist_screen
        return persist_screen(db,job)
    if job.kind=='strategy_backtest':
        from .strategy_performance import strategy_backtest
        return strategy_backtest(db,job)
    if job.kind=='signal_outcomes':
        from .strategy_performance import update_outcomes
        return update_outcomes(db)
    if job.kind=='strategy_draft':
        from .strategy_api import create_draft
        from .strategy_schema import DraftRequest
        return create_draft(db,DraftRequest.model_validate({k:v for k,v in p.items() if k!='user_id'}),p.get('user_id'))
    if job.kind=='role_run':
        from .modules.compose.run import run
        return run(db,job)
    if job.kind=='flow_trial':
        from .modules.compose.trial import run
        return run(db,job)
    if job.kind=='prompt_trial':
        from .modules.prompts.trial import run
        return run(db,job)
    if job.kind=='source_sync':return sync_source(db,p['source_id'],p)
    if job.kind=='history_plan':
        from .history import plan_history
        return plan_history(db)
    if job.kind=='retention_cleanup':
        from .retention import cleanup
        return cleanup(db)
    if job.kind=='history_complete':
        failures=[j.id for j in db.scalars(select(Job).where(Job.id.in_(p.get('dependencies',[])),Job.status!='succeeded'))]
        return {'instrument_id':p['instrument_id'],'months':p['months'],'incomplete_jobs':failures,'message':'歷史補抓完成' if not failures else '部分歷史來源缺漏，請查看工作紀錄'}
    if job.kind=='backtest':
        existing=db.scalar(select(Backtest).where(Backtest.job_id==job.id))
        if existing:return {'backtest_id':existing.id}
        request=BacktestRequest.model_validate({k:v for k,v in p.items() if k!='user_id'})
        inst=db.get(Instrument,request.instrument_id)
        if not inst or inst.kind!='stock' or inst.market not in ('TWSE','TPEX','DEMO'):raise ValueError('此版回測僅支援台股普通股及示範普通股')
        coverage=db.scalar(select(Fact).where(Fact.instrument_id==inst.id,Fact.dataset=='corporate_event_coverage').order_by(Fact.ingested_at.desc()).limit(1))
        result=run_backtest(latest_bars(db,inst.id),request.model_dump(mode='json'),event_coverage=bool(coverage and coverage.payload.get('verified')))
        snapshot=result.pop('snapshot')
        snapshot['source_configs']={sid:{'url':source.url,'config':{k:v for k,v in source.config.items() if not k.startswith('_')}} for sid in {b.get('source') for b in snapshot['bars']} if (source:=db.get(Source,sid))}
        test=Backtest(user_id=p.get('user_id'),job_id=job.id,instrument_id=inst.id,params=request.model_dump(mode='json'),result=result,data_snapshot=snapshot)
        db.add(test)
        db.flush()
        return {'backtest_id':test.id}
    if job.kind=='report':
        report=build_report(db,job.id,datetime.fromisoformat(p['cutoff']) if p.get('cutoff') else None,p.get('force_rules',False),p.get('provider_id'),p.get('local_only',False),label=p.get('report_label'),route=p.get('route'),user_id=p.get('user_id'),payload=p)
        if p.get('send_after') and telegram_ready(telegram_configuration(db,report_owner(db,report))):enqueue(db,'send_report',{'report_id':report.id,**{k:p[k] for k in ('user_id','run_id','run','step','event_id','scheduled_agent') if p.get(k)}},queue='monitor',priority=0,deadline=job.deadline_at)
        why=why_not(report.evidence.get('route_attempts') or []) if report.status=='rules_only' else ''
        return {'report_id':report.id,'status':report.status,**({'no_news':True} if report.evidence.get('no_news') else {}),**({'why':why} if why else {})}
    if job.kind=='send_report':
        rid=p.get('report_id')
        if p.get('from_job'):
            dependency=db.get(Job,p['from_job']);rid=dependency.result.get('report_id') if dependency else None
        report=db.get(Report,rid) if rid else None
        if not report and p.get('from_job'):
            from .holiday_digest import is_holiday_flow
            report=build_report(db,job.id,force_rules=True,label='休市日整理' if is_holiday_flow(db,payload=p) else '盤前／盤後備援研究',payload=p)
        if not report and p.get('latest_report_date'):
            start=datetime.fromisoformat(p['latest_report_date']).replace(tzinfo=ZoneInfo('Asia/Taipei'))
            owner=system_owner(db)
            report=owner and db.scalar(select(Report).where(owned_by(db,Report,owner.id),Report.cutoff>=start,Report.cutoff<start+timedelta(days=1)).order_by(Report.created_at.desc()).limit(1))
        if not report:raise ValueError('找不到報告')
        box=create_outbox(db,report)
        return {'outbox_id':box.id,'delivery_pending':True}
    if job.kind=='monitor_quote':return monitor_quote(db,p)
    if job.kind=='event_digest':
        cutoff=datetime.fromisoformat(p['cutoff']) if p.get('cutoff') else now()
        from .holiday_digest import HOLIDAY_FLOW_ID,is_holiday_flow,news_window
        from .modules.compose.data import news
        from .modules.compose.questions import NothingNew,about_digest
        owner=system_owner(db)
        holiday=is_holiday_flow(db,payload=p)
        manual=(p.get('run') or {}).get('trigger')=='manual'
        since,exclude,_,_=news_window(db,owner.id if owner else None,cutoff,skip_same_day_flow=(p.get('event_id') or HOLIDAY_FLOW_ID) if manual else None) if holiday else (None,(),None,False)
        items=news(db,cutoff,since=since,exclude=exclude,holiday=holiday);why=AI_OFF;attempts=[];result=prompt=None;started=monotonic();name=BY_ID['digest'].name
        summary={'mode':'rules','input_cutoff':cutoff.isoformat(),'items':items,'note':'來源摘要；未執行 LLM'}
        agent=db.get(Agent,'A3')
        if not items:
            none=NothingNew(name);keep(db,p,'ok',none.output,seconds=monotonic()-started,job_id=job.id);save_fact(db,'A3','global_event_digest',{**summary,'note':str(none)});return {'mode':'none','events':0,'note':str(none)}
        if (llm_flags(db)['enabled'] or p.get('local_only') or p.get('route')) and agent and agent.llm_enabled:
            prompt=at_start(db,'digest',p);think=thinking(p.get('route'),BY_ID['digest']);question=about_digest(db,cutoff,name,prompt,since=since,exclude=exclude,holiday=holiday)
            try:
                result,attempts=analyze_routed('A3',question.evidence,route=p.get('route'),provider_id=p.get('provider_id'),local_only=p.get('local_only',False),system_prompt=prompt,until=p.get('finish_by'),think=think,tokens=tokens(think),said=True)
                summary={'mode':'llm','input_cutoff':cutoff.isoformat(),'items':items,'analysis':result,'route_attempts':shareable(attempts)};why=''
            except ValueError as exc:
                summary['note']='模型未配置或驗證失敗，保留來源摘要';why=getattr(exc,'why','') or str(exc)
                attempts=getattr(exc,'attempts',None) or getattr(exc,'done',None) or []
                if attempts:summary['route_attempts']=shareable(attempts)
            summary['prompt']=prompt.ref
        save_fact(db,'A3','global_event_digest',summary)
        found=question.result(result) if result else None
        keep(db,p,'ok' if found else 'fallback',found,why,monotonic()-started,**used_model(db,'A3',attempts,p.get('provider_id')),prompt=prompt.ref if prompt else None,job_id=job.id,evidence=question.behind(found) if found else (),attempts=attempts)
        return {'mode':summary['mode'],'events':len(items),**({'why':why} if why else {}),'dependencies':[x.id for x in db.scalars(select(Job).where(Job.id.in_(p.get('dependencies',[])))) if x.status!='succeeded']}
    if job.kind=='paper_process':return process_paper(db,p['account_id'])
    if job.kind=='agent_run':
        agent=db.get(Agent,p['agent_id'])
        if not agent or not agent.enabled:raise ValueError('Agent 已停用')
        aid=agent.id
        if 'collected_jobs' in p:
            rows=list(db.scalars(select(Job).where(Job.id.in_(p['collected_jobs'])))) if p['collected_jobs'] else []
            result={'jobs':p['collected_jobs'],'succeeded':sum(x.status=='succeeded' for x in rows),'partial':any(x.status!='succeeded' for x in rows)}
        elif aid in ('A1','A2','A3'):
            ids=[x.id for x in db.scalars(select(Source).where(Source.enabled.is_(True))) if config_adapter(x) not in ('twse_history','tpex_history','twse_bulk_history','tpex_bulk_history') and (not x.key_ref or api_key(x.key_ref)) and ((aid=='A1' and x.group=='TW') or (aid=='A2' and x.id in ('alpha_vantage','fred','sec')) or (aid=='A3' and x.access=='rss'))]
            result={'jobs':[enqueue(db,'source_sync',{'source_id':sid}).id for sid in ids]}
            if aid=='A1':result['history_plan_job']=enqueue(db,'history_plan',{},priority=30).id
            if aid=='A3':result['digest_job']=enqueue(db,'event_digest',{'dependencies':result['jobs']}).id
        elif aid=='A4':
            result=quality(db);found=quality_result(BY_ID['quality'].name,result);keep(db,p,found['status'],found,job_id=job.id)
        elif aid=='A5':
            from .strategy_service import persist_screen
            from .strategy_performance import update_outcomes
            from .models import Strategy
            from types import SimpleNamespace
            from uuid import uuid5,NAMESPACE_URL
            runs=[persist_screen(db,SimpleNamespace(id=str(uuid5(NAMESPACE_URL,job.id+':'+s.id+':'+str(s.version))),payload={'strategy_snapshot':json_value(public(s)),'cutoff':p.get('cutoff')})) for s in db.scalars(select(Strategy).where(Strategy.enabled.is_(True)))]
            result={'strategy_runs':runs,'outcomes':update_outcomes(db),'paper_accounts':[process_paper(db,a.id) for a in db.scalars(select(PaperAccount))]}
            owner=system_owner(db)
            if owner and p.get('run_id'):   # handed on is only what the reports of the owner may read
                from .strategy_reports import report_section
                found=screen_result(BY_ID['screen'].name,report_section(db,datetime.fromisoformat(p['cutoff']) if p.get('cutoff') else now(),owner.id)[1]['strategies']);keep(db,p,found['status'],found,job_id=job.id,user_id=owner.id)
        elif aid in ('A6','A7'):result={'report_id':build_report(db,job.id).id}
        elif aid=='A9':
            from .core import rls
            from .modules.ledger.models import LedgerTransaction
            with rls.everything(db):ids=list(db.scalars(select(LedgerTransaction.id).where(LedgerTransaction.status=='pending').limit(500)))
            result={'queued':[enqueue(db,'ledger_classify',{'transaction_id':x},queue='ledger',priority=40).id for x in ids]}
        elif aid=='A10':
            from .modules.jobs import snapshot_all
            result=snapshot_all(db)
        elif aid=='A11':result={'status':'waiting','message':'收到帳單照片或口語的提醒時才會執行'}
        else:result={'status':'replay_ready','message':'監控引擎可重播，正式行情待接入'}
        agent.last_run_at=now()
        agent.last_status='ok'
        return result
    from .modules.jobs import handle as module_job
    result=module_job(db,job)
    if result is not None:return result
    raise ValueError('未知工作類型')
