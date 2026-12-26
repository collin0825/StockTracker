import re
from sqlalchemy import select,func,or_
from .models import Instrument,Event,Fact,AppSetting,Job
from .data import public,research,json_value


def ordered_watchlist(db,user_id):
    """One user's watchlist in that user's order (real TWSE/TPEX stocks and ETFs only)."""
    from .models import WatchItem
    q=select(Instrument).join(WatchItem,WatchItem.instrument_id==Instrument.id).where(WatchItem.user_id==user_id,Instrument.market.in_(['TWSE','TPEX']),Instrument.kind.in_(['stock','etf']))
    return list(db.scalars(q.order_by(WatchItem.position,Instrument.code)))


def watch_ids(db,user_id):
    from .models import WatchItem
    return set(db.scalars(select(WatchItem.instrument_id).where(WatchItem.user_id==user_id))) if user_id else set()


def set_watch(db,user_id,iid,watched):
    """Add/remove one entry and keep Instrument.watched = "anyone watches it" for shared data collection."""
    from .models import WatchItem
    row=db.get(WatchItem,(user_id,iid))
    if watched and not row:
        last=db.scalar(select(func.max(WatchItem.position)).where(WatchItem.user_id==user_id))
        db.add(WatchItem(user_id=user_id,instrument_id=iid,position=(last if last is not None else -1)+1))
    elif not watched and row:db.delete(row)
    db.flush()
    inst=db.get(Instrument,iid)
    if inst:inst.watched=bool(db.scalar(select(func.count()).select_from(WatchItem).where(WatchItem.instrument_id==iid)))
    return row is None if watched else row is not None


def with_watch(item,ids):
    """Present the shared instrument row with the caller's own watch flag."""
    return {**item,'watched':item['id'] in ids}


def industry_map(db,cutoff=None):
    name=func.coalesce(func.nullif(Fact.payload['industry_name'].astext,''),func.nullif(Fact.payload['產業別'].astext,''),func.nullif(Fact.payload['Industry'].astext,''),func.nullif(Fact.payload['IndustryName'].astext,''))
    q=select(Fact.instrument_id,name).where(Fact.dataset.in_(['monthly_revenue','company_profile']),Fact.instrument_id.is_not(None),name.is_not(None))
    if cutoff:q=q.where(Fact.ingested_at<=cutoff)
    return {iid:str(val) for iid,val in db.execute(q.distinct(Fact.instrument_id).order_by(Fact.instrument_id,Fact.ingested_at.desc(),Fact.id.desc()))}


def industry(inst,mapping):return 'ETF／指數型基金' if inst.kind=='etf' else mapping.get(inst.id,'產業未分類')


def stock_news(db,inst,limit=6):
    """The newest messages about one stock: tagged with it, or with its name or its code (as a number of its own) in the title. Newest first."""
    when=func.coalesce(Event.published_at,Event.first_seen_at)
    about=[Event.tags.contains([inst['id']]),Event.title.regexp_match('(^|[^0-9])'+re.escape(inst['code'])+'([^0-9]|$)')]
    if len(inst['name'])>1:about.append(Event.title.contains(inst['name'],autoescape=True))
    return [{'id':x.id,'title':x.title,'source':x.source,'url':x.url,'at':x.published_at or x.first_seen_at} for x in db.scalars(select(Event).where(or_(*about)).order_by(when.desc()).limit(limit))]


def overview_context(db,user_id):
    watched=ordered_watchlist(db,user_id);industries=industry_map(db)
    index=None
    if db.get(Instrument,'TWSE:TAIEX'):index=research(db,'TWSE:TAIEX')
    cards=[]
    for inst in watched[:4]:
        data=research(db,inst.id);bars=data['bars'];change=bars[-1]['close']/bars[-2]['close']-1 if len(bars)>1 else None
        cards.append({'instrument':public(inst)|{'watched':True},'industry':industry(inst,industries),'bars':bars[-80:],'indicators':{k:v[-80:] for k,v in data['indicators'].items()},'change':change,'coverage':data['coverage']})
    states=db.execute(select(Job.status,func.count()).where(Job.dedup_key.like('history-%')).group_by(Job.status)).all()
    return json_value({'market_index':index,'watchlist':[public(i)|{'industry':industry(i,industries),'watched':True} for i in watched],'watchcards':cards,'history_progress':dict(states)})
