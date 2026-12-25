"""What fits into a model. There is a limit to what it can read, so some of the evidence may have to stay out: never all of
one kind while another is complete. Every kind keeps its most important items first, then the rest is filled up, one of each
kind in turn. What stayed out is counted by kind, for the record of the step.
"""
import json
from collections import Counter
from itertools import zip_longest
from typing import NamedTuple


class Kind(NamedTuple):
    name:str
    types:tuple     # of the items
    least:int       # as many are given up last


KINDS=(             # the most important first
    Kind('大盤與法人',('market','institutions'),3),
    Kind('產業籌碼',('industry','industry_flow'),4),
    Kind('新聞與公告',('news',),4),
    Kind('策略候選',('strategy_candidate',),4),
    Kind('美股與總經',('us_market','macro'),3),
    Kind('自選股',('watch',),2),
    Kind('營收與財報',('fundamentals',),2),
)
OTHER=Kind('其他資料',(),0)
BEHIND='前面角色引用的資料'
KIND_OF={t:k for k in KINDS for t in k.types}
OURS={'short','least','rest','left_out'}   # how far the cutting is; not for the model


def in_turn(groups):
    """The first of each group, then the second of each."""
    return [x for row in zip_longest(*groups) for x in row if x is not None]


def ranked(items):
    """(what every kind keeps, everything else): both with the most important first."""
    groups={k:[] for k in (*KINDS,OTHER)}
    for x in items:groups[KIND_OF.get(x.get('type'),OTHER)].append(x)
    return in_turn([v[:k.least] for k,v in groups.items()]),in_turn([v[k.least:] for k,v in groups.items()])


def shortened(handed,level):
    """A result of an earlier step with less in it. The view, the summary and one finding always stay."""
    if level<1:return handed
    out={**{k:v for k,v in handed.items() if k not in ('counterpoints','extra')},'missing':handed.get('missing',[])[:1]}
    return {**out,'findings':out.get('findings',[])[:1]} if level>1 else out


def dropped(packed,gone,name):
    packed['items']=[x for x in packed['items'] if x is not gone];packed['omitted_items']+=1;packed.setdefault('left_out',Counter())[name]+=1
    for x in packed.get('upstream',[]):
        for f in x.get('findings',[]):f['evidence_ids']=[i for i in f['evidence_ids'] if i!=gone['id']]
    return True


def less(packed,keep):
    """One thing less for the model to read, or False when nothing more may go. The first `keep` items are what the results of
    earlier steps rest on. In this order: what is more than the least of a kind, the details of those results, the rest of
    the evidence, and last what the results rest on. The view and the summary of a result stay in any case."""
    if 'rest' not in packed:packed['least'],packed['rest']=ranked(packed['items'][keep:])
    name=lambda x:KIND_OF.get(x.get('type'),OTHER).name
    if packed['rest']:gone=packed['rest'].pop();return dropped(packed,gone,name(gone))
    if packed.get('upstream') and packed.get('short',0)<2:
        packed['short']=packed.get('short',0)+1;packed['upstream']=[shortened(x,packed['short']) for x in packed['upstream']];return True
    if packed['least']:gone=packed['least'].pop();return dropped(packed,gone,name(gone))
    return dropped(packed,packed['items'][-1],BEHIND) if packed['items'] else False


FOR_THE_PROGRAM={'digest','ingested_at','url'}


def slim(value):
    """The same without what says nothing to a model: empty fields, our own bookkeeping, and the tail of long fractions."""
    if isinstance(value,dict):return {k:v for k,x in value.items() if k not in FOR_THE_PROGRAM and (v:=slim(x)) not in (None,'',[],{})}
    if isinstance(value,list):return [slim(x) for x in value]
    return float(f'{value:.6g}') if isinstance(value,float) and value==value and abs(value)<1e6 else round(value) if isinstance(value,float) and abs(value)<1e18 else value


def packed_up(evidence):
    """To cut from, without touching the original."""
    packed={**{k:v for k,v in evidence.items() if k!='keep'},'items':list(evidence.get('items',[])),'omitted_items':0}
    if packed.get('upstream'):packed['upstream']=json.loads(json.dumps(packed['upstream'],default=str))
    return packed


def told(packed):return {k:v for k,v in packed.items() if k not in OURS}


def numbered(packed):
    """Evidence under short numbers, as a model makes mistakes when it copies long ones. (what it reads, short → real)"""
    short={x['id']:f'e{i}' for i,x in enumerate(packed['items'],1)}
    seen={**told(packed),'items':[{**slim(x),'id':short[x['id']]} for x in packed['items']]}
    if seen.get('upstream'):seen['upstream']=[slim({**x,'findings':[{**f,'evidence_ids':[short[i] for i in f['evidence_ids'] if i in short]} for f in x['findings']]}) for x in seen['upstream']]
    return seen,{v:k for k,v in short.items()}
