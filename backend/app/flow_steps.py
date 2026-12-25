"""The steps a flow is made of, and what one step hands over to the next.

A step has a code, a name, a kind and the role that does it; a role can do several (A3 downloads the news and sums it
up). A role that somebody made is a step of its own, under the number of the role. The jobs of a run carry the code of
their step, and the list of steps as it was at that moment, so nothing that reads a run has to know which steps exist.

What came out of a step is kept as one StepResult per run and step, in the shape all steps share (step_output.py), with the
originals its findings rest on. Later steps read the results of the steps before them, of the same run only. They get the
originals along with it: a finding always rests on those, never on the word of another role.
"""
from typing import NamedTuple
from sqlalchemy import select
from .db import now
from .models import Job,StepResult
from .modules.compose.data import names
from .step_output import from_research,shell

# Tokens an answer may take on a model at home, and how many more with thinking first. Without an end a model can think until
# nothing fits any more, and then there is no answer at all.
ANSWER=2500
THINKING=8000
AI_OFF='這個角色的 AI 沒有開啟'


class Step(NamedTuple):
    id:str
    name:str
    kind:str        # download, program, ai or send
    agent:str       # the role: its switch, model and limits are used
    does:str
    reads:str
    makes:str
    prompt:str=''   # modules/prompts/catalogue.py
    think:bool=False   # whether the model may think first, unless the flow says otherwise
    heading:str=''  # above its findings in a report
    intro:str=''


STEPS=(
    Step('tw','台股資料','download','A1','下載台股的收盤行情、加權指數、三大法人、營收、公告與交易日曆，並安排補上缺少的歷史股價。','證交所、櫃買中心等官方網站，以流程勾選的來源為準','收盤價、法人買賣超、公司資料與公告'),
    Step('us',names('global'),'download','A2','下載美股收盤、美國公債利率、美元兌台幣匯率與油價。','Alpha Vantage、FRED、SEC，需要各自的免費金鑰','美股日線與總經序列'),
    Step('news','新聞','download','A3','下載財經、科技與國際新聞，並去掉重複的。公司公告由「台股資料」下載。','流程勾選的 RSS 與網站','新聞標題、摘要與連結'),
    Step('digest','事件整理','ai','A3','請模型把下載的新聞整理成兩三件最可能影響台股的事。模型不可用或沒有通過檢查時，報告改列新聞標題。',names('news')+'：7 天內的 20 則標題與摘要，上一個交易日收盤之後的優先','新聞重點，交給綜合研判，也放進每個人的報告',prompt='digest',heading='新聞重點',intro='AI 依已收集的新聞整理，原文見下一段。'),
    Step('quality','資料檢查','program','A4','檢查行情是不是最新的交易日、有沒有缺漏，以及今年的交易日曆在不在。','已存入的行情與日曆','缺漏清單，寫在報告的「資料來源與完整性」'),
    Step('screen','選股與成績單','program','A5','用每個啟用的策略選股，更新過去訊號的成績，並結算模擬帳戶。','日線、法人與營收','策略候選股、策略成績、模擬成交'),
    Step('report','綜合研判','ai','A6','程式先寫好整份報告的數字與表格，再請模型寫「AI 綜合研判」。沒有通過檢查時改用規則版，報告照常完成。',names('market','industries','flows','global','news','watchlist','candidates')+'，以及前面步驟的結果','一份研究報告',prompt='report',heading='AI 綜合研判'),
    Step('send','寄出報告','send','A7','到了寄出時間，把報告用 Telegram 寄給開啟報告通知的人；每個人收到的是自己的自選股。綜合研判還沒完成時，寄出規則版。','完成的報告','Telegram 訊息'),
    Step('monitor','盤中監控','program','A8','檢查到價條件。目前沒有即時行情來源，只會回報「等待行情」。','到價提醒的條件','無'),
)
BY_ID={x.id:x for x in STEPS}
OF_ROLE={}
for _step in STEPS:OF_ROLE.setdefault(_step.agent,[]).append(_step)
ROLES=tuple(OF_ROLE)   # A1–A8, in the order they work


def steps_of(agent_ids):return [x for x in STEPS if x.agent in agent_ids]


def thinking(route,step=None):
    """The setting of a step: what the flow says about it, or what is best for the step."""
    chosen=(route or {}).get('think')
    return chosen if chosen is not None else bool(step and step.think)


def tokens(think):return ANSWER+THINKING if think else ANSWER


# ---------- keeping a result ----------

def keep(db,payload,status,output=None,why='',seconds=0,provider_id='',model='',prompt=None,job_id='',user_id=None,evidence=(),attempts=()):
    """The result of the step a job belongs to; once more when the job is done again. Work outside of a run has none.
    `user_id`: whose own data (watchlist, strategies) it is about; None when it only rests on public data."""
    if not payload.get('run_id') or not payload.get('step'):return None
    row=db.scalar(select(StepResult).where(StepResult.run_id==payload['run_id'],StepResult.step==payload['step'],StepResult.round==1))
    if not row:row=StepResult(run_id=payload['run_id'],step=payload['step'],round=1);db.add(row)
    row.name=name_of(payload,row.step);row.agent=payload.get('scheduled_agent') or ''
    row.status=status;row.output=output or shell(row.name,status);row.why=why[:1000];row.seconds=round(seconds,1);row.provider_id=provider_id or '';row.model=model or '';row.prompt=prompt or {};row.job_id=job_id;row.user_id=user_id;row.created_at=now()
    row.evidence=list(evidence);row.attempts=list(attempts)
    db.flush();return row


def name_of(payload,step):
    known=BY_ID.get(step);return next((x['name'] for x in (payload.get('run') or {}).get('steps',[]) if x['id']==step),known.name if known else step)


def rests_on(output,items):
    """The originals behind the findings of a result."""
    quoted={i for x in output['findings'] for i in x['evidence_ids']};return [x for x in items if x['id'] in quoted]


# ---------- what the steps before found ----------

class Handed(NamedTuple):
    """For the step that comes next. `absent`: steps that should have been here, and why they are not."""
    results:list=[]
    absent:list=[]

    def user_id(self):return next((x.user_id for x in self.results if x.user_id),None)   # rests on somebody's own data

    def question(self,items,**more):
        """What a model reads: the results first, then the originals behind them, then everything else (evidence.less)."""
        behind={}
        for row in self.results:
            if row.model:behind|={x['id']:x for x in row.evidence}   # what the program found is among the rest anyway
        evidence=[*behind.values(),*(x for x in items if x['id'] not in behind)]
        return {**({'upstream':[row.output for row in self.results]} if self.results else {}),**({'absent':self.absent} if self.absent else {}),**more,'items':evidence,'keep':len(behind)}


def before(steps,step):
    """The steps whose results a step gets: all layers above it. Without layers, what comes before it in the list."""
    mine=next((x for x in steps if x['id']==step),None);work=[x for x in steps if x['kind'] in ('ai','program')]
    if mine is None:return work
    if 'layer' in mine:return [x for x in work if x['layer']<mine['layer']]
    order=[x['id'] for x in steps];return [x for x in work if order.index(x['id'])<order.index(step)]


def handed_over(db,payload,user_id,step='report'):
    """What the steps before `step` found in this very run, in their order; never something of an earlier run, and
    nothing about another person's data."""
    if not payload.get('run_id'):return Handed()
    from .research_runs import reason
    rows={x.step:x for x in db.scalars(select(StepResult).where(StepResult.run_id==payload['run_id']).order_by(StepResult.round))}
    jobs={x.payload.get('step'):x for x in db.scalars(select(Job).where(Job.payload['run_id'].astext==payload['run_id']).order_by(Job.created_at))};found=[];absent=[]
    for s in before((payload.get('run') or {}).get('steps',[]),step):
        row=rows.get(s['id']);job=jobs.get(s['id'])
        if row and row.status in ('ok','partial'):
            if row.user_id in (None,user_id):found.append(row)
        elif s['kind']=='ai' and (not row or row.user_id in (None,user_id)):
            why='這個角色已經停用' if s.get('off') else row.why if row else reason(job) if job and job.status in ('failed','expired','cancelled') else '時間到了還沒有完成'
            absent.append({'role':s['name'],'why':why})
    return Handed(found,absent)


# ---------- the steps the program does itself ----------

def quality_result(name,result):
    issues=result['issues'];return shell(name,'partial' if issues else 'ok',summary='資料有缺漏，下結論時要考慮。' if issues else '行情與交易日曆都是最新的。',missing=[x[:300] for x in issues[:30]])


def screen_result(name,strategies):
    """`strategies`: as the report has them. What each picked, by its own rules; the figures stay in the report."""
    found=[x for x in strategies if x['status']=='available']
    findings=[{'topic':x['name'][:60],'text':('符合條件的前幾檔：'+'、'.join(r['instrument']['code']+' '+r['instrument']['name']+'（'+r['industry']+'）' for r in x['rows']))[:300] if x['rows'] else '這次沒有符合條件的股票','evidence_ids':['candidate:'+x['strategy_id']+':'+r['instrument']['id'] for r in x['rows']]} for x in found[:20]]
    return shell(name,'ok' if len(found)==len(strategies) else 'partial',summary='每一套啟用的策略依自己的規則選股。' if strategies else '沒有啟用的策略。',findings=findings,missing=[(x['name']+'還沒有這個交易日的選股結果')[:300] for x in strategies if x not in found][:30])
