"""What a step hands to the next one, in one shape for all of them: who, how it went, a view, a summary, findings with
the numbers of the evidence they rest on, what speaks against it, what was missing, and the fields a role adds.

A model is asked for its part of that (`role_output`, `summary_output`); who it is and how it went are filled in by the
program. Every finding has to rest on evidence of the program. The words of another role are never evidence: they are
handed over next to it, not among it, so a model cannot even name them as a source.
"""
import json
import re
from difflib import SequenceMatcher
from typing import Annotated,Literal
from pydantic import BaseModel,Field,create_model
from .schemas import ResearchOutput,Strict

STANCES=('偏多','中立','偏空','不適用')
NONE='不適用'
Stance=Literal[STANCES]
Line=Annotated[str,Field(max_length=100)]
MAX_FIELDS=3
KINDS={'text':'短文字','choice':'固定選項','flag':'是否'}


# ---------- the common shape ----------

class StepFinding(Strict):
    topic:str=Field('',max_length=60)
    text:str=Field(max_length=300)
    evidence_ids:list[str]=Field(default_factory=list,max_length=12)
    about:str=Field('',max_length=100)     # whose conclusion an objection is against


class StepJson(Strict):
    role:str=Field(max_length=100)
    status:Literal['ok','partial','fallback','failed','skipped']
    stance:Stance=NONE
    summary:str=Field('',max_length=600)
    findings:list[StepFinding]=Field(default_factory=list,max_length=20)
    counterpoints:list[Annotated[str,Field(max_length=300)]]=Field(default_factory=list,max_length=12)
    missing:list[Annotated[str,Field(max_length=300)]]=Field(default_factory=list,max_length=30)
    extra:dict[str,str|bool]=Field(default_factory=dict)


def shell(role,status,**parts):return StepJson(role=role,status=status,**parts).model_dump()


def from_research(role,out):
    """The answer of the digest or of the summary, which have a format of their own."""
    return shell(role,'ok',stance=out.get('stance',NONE),summary=out['summary'],findings=[{'topic':x['topic'],'text':x['summary'],'evidence_ids':x['evidence_ids']} for x in out['observations']],
        counterpoints=[c for x in out['observations'] for c in x['counterpoints']],missing=out['missing_data'])


def _plain(line):return re.sub(r'[\W_]+','',line)


def _alike(a,b):return a==b or min(len(a),len(b))>=6 and (a in b or b in a or SequenceMatcher(None,a,b,autojunk=False).ratio()>=.8)


def unsaid(lines,before=()):
    """The lines that say something new: neither the same as one of `before`, nor as one further up, give or take a word."""
    known=[_plain(x) for x in before];out=[]
    for x in lines:
        if (plain:=_plain(x)) and not any(_alike(plain,k) for k in known):known.append(plain);out.append(x)
    return out


# ---------- what a role is asked for ----------

class RoleFinding(Strict):
    text:str=Field(max_length=120)
    evidence_ids:list[str]=Field(min_length=1,max_length=2)


class RoleOutput(Strict):
    stance:Stance
    summary:str=Field(max_length=180)
    findings:list[RoleFinding]=Field(max_length=3)
    counterpoints:list[Line]=Field(max_length=2)
    missing:list[Line]=Field(max_length=3)

    def quoted(self):return [x.evidence_ids for x in self.findings]
    def words(self):return [self.summary,*self.counterpoints,*self.missing,*(x.text for x in self.findings),*(v for v in (getattr(self,'extra',None).model_dump().values() if getattr(self,'extra',None) else ()) if isinstance(v,str))]


def _extra(fields):
    """The fields a role adds, under the names the administrator gave them."""
    kind=lambda f:Annotated[str,Field(max_length=60)] if f['kind']=='text' else bool if f['kind']=='flag' else Literal[tuple(f['options'])]
    return create_model('Extra',__base__=Strict,**{f'field{i}':(kind(f),Field(alias=f['name'])) for i,f in enumerate(fields)})


def role_output(fields=(),against=None):
    """`against`: names of the steps whose conclusions are to be questioned; each finding is then an objection to one."""
    more={}
    if against:more['findings']=(list[create_model('Objection',__base__=RoleFinding,about=(Literal[tuple(against)],...))],Field(max_length=3))
    if fields:more['extra']=(_extra(fields),...)
    return create_model('RoleAnswer',__base__=RoleOutput,**more) if more else RoleOutput


def from_role(role,out):return shell(role,'ok',**out)


# ---------- what the summary is asked for ----------

class Reply(Strict):
    decision:Literal['採納','不採納']
    reason:str=Field(max_length=80)


class SummaryOutput(ResearchOutput):
    stance:Stance

    def words(self):return super().words()+[x['reason'] for x in (self.replies.model_dump().values() if getattr(self,'replies',None) else ())]


def summary_output(objections=()):
    """`objections`: their numbers. Every one of them is a field of its own, so none can be left without an answer."""
    if not objections:return SummaryOutput
    return create_model('SummaryAnswer',__base__=SummaryOutput,replies=(create_model('Replies',__base__=Strict,**{x:(Reply,...) for x in objections}),...))


# ---------- for people to read ----------

def as_text(x):
    """The answer of an AI step, whichever of the formats it has."""
    if 'observations' not in x:
        return '\n'.join([f"看法：{x.get('stance','')}",x.get('summary',''),*('▸ '+(f"對「{f['about']}」：" if f.get('about') else '')+f.get('text','') for f in x.get('findings',[])),*(['反方理由：'+'；'.join(x['counterpoints'])] if x.get('counterpoints') else []),
            *(['缺少：'+'；'.join(x['missing'])] if x.get('missing') else []),*(f"{k}：{'是' if v is True else '否' if v is False else v}" for k,v in (x.get('extra') or {}).items())])
    lines=([f"看法：{x['stance']}"] if x.get('stance') else [])+[x.get('summary','')]
    for o in x['observations']:
        lines+=['','▸ '+o.get('topic','')+'：'+o.get('summary','')]
        if o.get('counterpoints'):lines.append('反向觀察：'+'；'.join(o['counterpoints']))
        if o.get('invalidation'):lines.append('失效條件：'+o['invalidation'])
    if x.get('replies'):lines+=['']+['回應：'+r.get('decision','')+'，'+r.get('reason','') for r in x['replies'].values()]
    if x.get('missing_data'):lines+=['','待補資料：'+'；'.join(x['missing_data'])]
    return '\n'.join(lines)


def readable(raw,show=as_text):
    """What a model wrote, as text; as it came when it is not what was asked for."""
    try:return show(json.loads(re.sub(r'^```\w*\n|```$','',raw.strip())))[:4000]
    except Exception:return raw[:4000]
