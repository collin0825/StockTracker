"""What each AI step asks a model, the same for a real run and for a trial: the evidence, the format of the answer, the prompt
with the rules only this question needs, and how the answer becomes the result that is handed on."""
from typing import Callable,NamedTuple
from pydantic import BaseModel
from ...flow_steps import Handed,rests_on
from ...schemas import ResearchOutput
from ...step_output import from_research,from_role,role_output,summary_output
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
    old:list=[]                      # what was kept from the model because it is not about the last session

    def whole(self,out):
        """The answer, with what the program itself knows to be missing."""
        key='missing_data' if 'missing_data' in out else 'missing';return {**out,key:[*out[key],*self.old]} if self.old else out

    def behind(self,result):return rests_on(result,self.evidence['items'])


def snapshot(role,name,layout):
    """What a role is in this flow at this moment: a run that has begun is not changed by an edit."""
    return {'name':name,'kind':role.kind,'data':reads(layout,role),'fields':role.fields}


def about_role(db,cutoff,user_id,role,handed,prompt):
    """`role`: a snapshot."""
    items,old=data.collect(db,cutoff,user_id,role['data']);evidence=handed.question(items);owner=handed.user_id() or (user_id if data.private(role['data']) else None)
    names=list(dict.fromkeys(x.name for x in handed.results if x.model)) if role['kind']=='objection' else None
    if role['kind']=='objection' and not names:raise ValueError('前面沒有任何完成的 AI 結論，沒有東西可以檢查')
    if not evidence['items']:raise ValueError('可以讀的資料目前都是空的，沒有東西可以分析')
    return Question(evidence,role_output(role['fields'],names),prompt,lambda out:from_role(role['name'],out),owner,old=old)


def objections(handed):
    """What was brought up against the others, under numbers the summary answers to."""
    found=[(row,f) for row in handed.results for f in row.output['findings'] if f['about']]
    return {f'c{i}':{'from':row.name,'about':f['about'],'text':f['text']} for i,(row,f) in enumerate(found[:MAX_OBJECTIONS],1)}


def about_summary(found,user_id,handed,prompt,layered):
    """The last step; `found`: by workflows.gather. A flow without layers asks exactly for what it always did."""
    raised=objections(handed) if layered else {}
    evidence=handed.question(found.items,**({'objections':raised} if raised else {}))
    rules=(SUMMARY+(REPLIES if raised else '')) if layered else UPSTREAM if handed.results else ''
    return Question(evidence,summary_output(raised) if layered else ResearchOutput,with_rules(prompt,rules) if rules else prompt,lambda out:from_research('綜合研判',out),user_id,raised,[x for lines in found.old.values() for x in lines])
