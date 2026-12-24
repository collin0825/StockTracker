"""Small immutable candidate/delta snapshots for web, charts and Telegram."""
from datetime import datetime
from sqlalchemy import select
from .models import Strategy,ScreeningRun
from .strategy_service import completed_session,market_context
from .data import json_value


def report_section(db,cutoff):
    session=completed_session(db,cutoff);groups=[];lines=['','【策略候選與變動】'];chart=[]
    # Shared Telegram report: only the system owner's strategies (other users' picks stay private).
    from .core.auth import system_owner
    owner=system_owner(db)
    for strategy in db.scalars(select(Strategy).where(Strategy.enabled.is_(True),Strategy.user_id==(owner.id if owner else None)).order_by(Strategy.name)):
        runs=db.scalars(select(ScreeningRun).where(ScreeningRun.strategy_id==strategy.id,ScreeningRun.version==strategy.version,ScreeningRun.as_of==session).order_by(ScreeningRun.created_at.desc()).limit(10))
        run=next((r for r in runs if datetime.fromisoformat(r.snapshot.get('data_cutoff',r.created_at.isoformat()))<=cutoff),None)
        if not run:
            groups.append({'strategy_id':strategy.id,'name':strategy.name,'version':strategy.version,'status':'missing','rows':[]})
            lines.append('▸ '+strategy.name+'：此交易日尚無有效選股快照');continue
        rows=[r for r in run.result['rows'] if r['matched']][:3];diff=run.result.get('diff',{})
        group={'strategy_id':strategy.id,'name':strategy.name,'version':strategy.version,'as_of':str(run.as_of),'run_id':run.id,'status':'available','summary':run.result['summary'],'diff':diff,'rows':rows};groups.append(group)
        lines.append(f'▸ {strategy.name} v{strategy.version}｜符合 {run.result["summary"]["matched"]} 檔｜新增 {len(diff.get("added",[]))}／退出 {len(diff.get("removed",[]))}')
        for row in rows:
            lines.append(f'  • {row["instrument"]["code"]} {row["instrument"]["name"]}｜{row["industry"]}｜規則分 {row["score"]:.1f}｜'+ '、'.join(row['reasons']))
            chart.append({'industry':row['instrument']['code']+' '+row['instrument']['name'],'score':row['score']})
    context=market_context(db,session,cutoff)
    lines+=['','【隔夜市場與夜盤】']
    for row in context['observations']:
        if row['quality']=='available' and row['change'] is not None:lines.append(f'▸ {row["instrument_id"]}｜{row["date"]}｜{row["change"]:+.2%}')
        else:lines.append('▸ '+row['instrument_id']+'：'+('資料過期' if row['quality']=='stale' else '尚無資料'))
    lines.append('夜盤：'+context['night_session']['status']+'；未到齊時不推估開盤。')
    return lines,json_value({'session':str(session),'strategies':groups,'preopen_context':context}),chart[:8]
