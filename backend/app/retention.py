"""Bound news retention without removing price/backtest history."""
from datetime import timedelta
from sqlalchemy import select,func,delete,or_
from .db import now
from .models import AppSetting,Event,Fact,Report,Outbox,ScreeningRun,StepResult,StrategySignal,SignalOutcome,StrategyDraft


def policy(db):
    row=db.get(AppSetting,'retention')
    return {'enabled':True,'news_days':180,'digest_days':30,'report_days':365,'screening_days':90,'signal_days':730,'cleanup_time':'03:20',**(row.value if row else {})}


def candidates(db,stamp=None):
    stamp=stamp or now();p=policy(db)
    events=or_(Event.first_seen_at<stamp-timedelta(days=p['news_days']),Event.published_at<stamp-timedelta(days=p['news_days']))
    digests=(Fact.dataset.in_(['global_event_digest','page_index'])) & (Fact.ingested_at<stamp-timedelta(days=min(p['digest_days'],p['news_days'])))
    reports=(Report.created_at<stamp-timedelta(days=p['report_days'])) & ~Report.id.in_(select(Outbox.report_id).where(Outbox.status=='sending'))
    return p,events,digests,reports


def state(db):
    p,events,digests,reports=candidates(db)
    last=db.get(AppSetting,'retention_last_run')
    return {'policy':p,'expired':{'news':db.scalar(select(func.count()).select_from(Event).where(events)),
        'digests':db.scalar(select(func.count()).select_from(Fact).where(digests)),
        'reports':db.scalar(select(func.count()).select_from(Report).where(reports))},'last_run':last.value if last else None,
        'notes':['新聞／公告按發布或首次收集時間較早者計齡。','報告內的證據快照依報告期限另行保存；到期連同通知文字副本清理。','清理不影響日線、財報、法人數據、回測及模擬帳務。','不會刪除 Telegram 端已發訊息或既有備份；PostgreSQL 清理空間可供重用，檔案不一定立即縮小。']}


def cleanup(db):
    p,events,digests,reports=candidates(db)
    if not p['enabled']:return {'status':'disabled','message':'保存清理已停用'}
    ids=list(db.scalars(select(Report.id).where(reports)))
    deliveries=db.execute(delete(Outbox).where(Outbox.report_id.in_(ids))).rowcount if ids else 0
    removed={'news':db.execute(delete(Event).where(events)).rowcount,'digests':db.execute(delete(Fact).where(digests)).rowcount,
        'reports':db.execute(delete(Report).where(Report.id.in_(ids))).rowcount if ids else 0,'delivery_copies':deliveries}
    # What the steps of a run handed to each other rests on the news, and goes when the digests go.
    steps=db.execute(delete(StepResult).where(StepResult.created_at<now()-timedelta(days=min(p['digest_days'],p['news_days'])))).rowcount
    strategy_removed={}
    strategy_removed['screening_runs']=db.execute(delete(ScreeningRun).where(ScreeningRun.created_at<now()-timedelta(days=p['screening_days']))).rowcount
    strategy_removed['strategy_drafts']=db.execute(delete(StrategyDraft).where(StrategyDraft.created_at<now()-timedelta(days=p['screening_days']))).rowcount
    expired_signals=select(StrategySignal.id).where(StrategySignal.created_at<now()-timedelta(days=p['signal_days']))
    strategy_removed['signal_outcomes']=db.execute(delete(SignalOutcome).where(SignalOutcome.signal_id.in_(expired_signals))).rowcount
    strategy_removed['signals']=db.execute(delete(StrategySignal).where(StrategySignal.created_at<now()-timedelta(days=p['signal_days']))).rowcount
    result={'at':now().isoformat(),'removed':removed,'strategy_removed':strategy_removed,'steps_removed':steps,'message':'到期消息與報告已依保存規則清理'}
    row=db.get(AppSetting,'retention_last_run')
    if row:row.value=result
    else:db.add(AppSetting(key='retention_last_run',value=result))
    return result
