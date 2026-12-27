"""What each AI step asks a model, the same for a real run and for a trial: the evidence, the format of the answer, the prompt
with the rules only this question needs, and how the answer becomes the result that is handed on."""
from typing import Callable,NamedTuple
from pydantic import BaseModel
from ...flow_steps import Handed,rests_on
from ...schemas import ResearchOutput
from ...step_output import from_research,from_role,role_output,shell,summary_output,unsaid
from ..prompts.catalogue import REPLIES,SUMMARY,UPSTREAM
from ..prompts.service import with_rules
from . import data
from .layout import reads

MAX_OBJECTIONS=6


class Question(NamedTuple):
    evidence:dict
    output:type[BaseModel]
    prompt:str
    result:Callable                  # the answer in the shape all steps share
    user_id:str|None=None            # whose own data it rests on
    objections:dict={}
    old:list=[]                      # what the program itself knows to be missing, or kept from the model as it is too old
    before:list=[]                   # what earlier steps said was missing

    def whole(self,out):
        """The answer with what the program knows to be missing, and without what only repeats an earlier step."""
        key='missing_data' if 'missing_data' in out else 'missing';return {**out,key:unsaid([*out[key],*self.old],self.before)}

    def behind(self,result):return rests_on(result,self.evidence['items'])


class NothingNew(ValueError):
    """There is only news to read, and none: no model is asked. `output` is the result of the step all the same."""
    def __init__(self,name):
        super().__init__(data.NO_NEWS+'，沒有問模型');self.output=shell(name,'ok',summary=data.NO_NEWS+'。')


def missed(handed):return [x for row in handed.results for x in row.output['missing']]


def about_digest(db,cutoff,name,prompt,since=None,exclude=(),holiday=False):
    items=data.news(db,cutoff,since=since,exclude=exclude,holiday=holiday)
    if not items:raise NothingNew(name)
    return Question({'today':data.occasion(db,cutoff),'items':items},ResearchOutput,prompt,lambda out:from_research(name,out))


def snapshot(role,name,layout):
    """What a role is in this flow at this moment: a run that has begun is not changed by an edit."""
    return {'name':name,'kind':role.kind,'data':reads(layout,role),'fields':role.fields}


def about_role(db,cutoff,user_id,role,handed,prompt):
    """`role`: a snapshot."""
    items,old=data.collect(db,cutoff,user_id,role['data'])
    if not items and role['data']==['news']:raise NothingNew(role['name'])
    evidence=handed.question(items,today=data.occasion(db,cutoff));owner=handed.user_id() or (user_id if data.private(role['data']) else None)
    names=list(dict.fromkeys(x.name for x in handed.results if x.model)) if role['kind']=='objection' else None
    if role['kind']=='objection' and not names:raise ValueError('前面沒有任何完成的 AI 結論，沒有東西可以檢查')
    if not evidence['items']:raise ValueError('可以讀的資料目前都是空的，沒有東西可以分析')
    return Question(evidence,role_output(role['fields'],names),prompt,lambda out:from_role(role['name'],out),owner,old=old,before=missed(handed))


def objections(handed):
    """What was brought up against the others, under numbers the summary answers to."""
    found=[(row,f) for row in handed.results for f in row.output['findings'] if f['about']]
    return {f'c{i}':{'from':row.name,'about':f['about'],'text':f['text']} for i,(row,f) in enumerate(found[:MAX_OBJECTIONS],1)}


def about_summary(found,user_id,handed,prompt,layered):
    """The last step; `found`: by workflows.gather. A flow without layers asks exactly for what it always did."""
    raised=objections(handed) if layered else {}
    evidence=handed.question(found.items,today=found.occasion,**({'objections':raised} if raised else {}))
    rules=(SUMMARY+(REPLIES if raised else '')) if layered else UPSTREAM if handed.results else ''
    return Question(evidence,summary_output(raised) if layered else ResearchOutput,with_rules(prompt,rules) if rules else prompt,lambda out:from_research('綜合研判',out),user_id,raised,[x for lines in found.old.values() for x in lines],missed(handed))
