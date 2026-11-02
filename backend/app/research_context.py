from sqlalchemy import select,func
from .models import Instrument,Fact,AppSetting,Job
from .data import public,research,json_value


def ordered_watchlist(db):
    items=list(db.scalars(select(Instrument).where(Instrument.watched.is_(True),Instrument.market.in_(['TWSE','TPEX']),Instrument.kind.in_(['stock','etf'])).order_by(Instrument.code)))
    row=db.get(AppSetting,'watchlist_order');ids=row.value.get('ids',[]) if row else []
    rank={iid:n for n,iid in enumerate(ids)}
    return sorted(items,key=lambda x:(rank.get(x.id,len(ids)),x.code))


def remember_watch(db,iid,watched):
    row=db.get(AppSetting,'watchlist_order');ids=list(row.value.get('ids',[])) if row else []
    ids=[x for x in ids if x!=iid]
    if watched:ids.append(iid)
    if row:row.value={'ids':ids}
    else:db.add(AppSetting(key='watchlist_order',value={'ids':ids}))


def industry_map(db,cutoff=None):
    q=select(Fact).where(Fact.dataset.in_(['monthly_revenue','company_profile']))
    if cutoff:q=q.where(Fact.ingested_at<=cutoff)
    result={}
    for row in db.scalars(q.order_by(Fact.ingested_at,Fact.id)):
        name=row.payload.get('industry_name') or row.payload.get('產業別') or row.payload.get('Industry') or row.payload.get('IndustryName')
        if row.instrument_id and name:result[row.instrument_id]=str(name)
    return result


def industry(inst,mapping):return 'ETF／指數型基金' if inst.kind=='etf' else mapping.get(inst.id,'產業未分類')


def overview_context(db):
    watched=ordered_watchlist(db);industries=industry_map(db)
    index=None
    if db.get(Instrument,'TWSE:TAIEX'):index=research(db,'TWSE:TAIEX')
    cards=[]
    for inst in watched[:4]:
        data=research(db,inst.id);bars=data['bars'];change=bars[-1]['close']/bars[-2]['close']-1 if len(bars)>1 else None
        cards.append({'instrument':public(inst),'industry':industry(inst,industries),'bars':bars[-80:],'indicators':{k:v[-80:] for k,v in data['indicators'].items()},'change':change,'coverage':data['coverage']})
    states=db.execute(select(Job.status,func.count()).where(Job.dedup_key.like('history-%')).group_by(Job.status)).all()
    return json_value({'market_index':index,'watchlist':[public(i)|{'industry':industry(i,industries)} for i in watched],'watchcards':cards,'history_progress':dict(states)})
