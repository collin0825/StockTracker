"""The steps a flow is made of, and what one step hands over to the next.

A step has a code, a name, a kind and the role that does it; a role can do several (A3 downloads the news and sums it
up). The jobs of a run carry the code of their step, and the list of steps as it was at that moment, so nothing that
reads a run has to know which steps exist.

What a model made of a step is kept as one StepResult per run and step: a summary, a few findings with the evidence
they rest on, and what was missing. Later steps read the results of the steps before them, of the same run only.
"""
from typing import NamedTuple
from sqlalchemy import or_,select
from .db import now
from .models import StepResult


class Step(NamedTuple):
    id:str
    name:str
    kind:str        # download, program, ai or send
    agent:str       # the role: its switch, model and limits are used
    does:str
    reads:str
    makes:str
    prompt:str=''   # modules/prompts/catalogue.py
    heading:str=''  # above its findings in a report
    intro:str=''


STEPS=(
    Step('tw','台股資料','download','A1','下載台股的收盤行情、加權指數、三大法人、營收、公告與交易日曆，並安排補上缺少的歷史股價。','證交所、櫃買中心等官方網站，以流程勾選的來源為準','收盤價、法人買賣超、公司資料與公告'),
    Step('us','美股與總經','download','A2','下載美股收盤、利率與總體經濟數據。','Alpha Vantage、FRED、SEC，需要各自的免費金鑰','美股日線與總經序列'),
    Step('news','下載新聞','download','A3','下載財經、科技與國際新聞，並去掉重複的。','流程勾選的 RSS 與網站','新聞標題、摘要與連結'),
    Step('digest','事件整理','ai','A3','請模型把下載的新聞整理成兩三件最可能影響台股的事。模型不可用或沒有通過檢查時，報告改列新聞標題。','最近收到的 20 則新聞標題與摘要','新聞重點，交給綜合研判，也放進每個人的報告',prompt='digest',heading='新聞重點',intro='AI 依已收集的新聞整理，原文見下一段。'),
    Step('quality','資料檢查','program','A4','檢查行情是不是最新的交易日、有沒有缺漏，以及今年的交易日曆在不在。','已存入的行情與日曆','缺漏清單，寫在報告的「資料來源與完整性」'),
    Step('screen','選股與成績單','program','A5','用每個啟用的策略選股，更新過去訊號的成績，並結算模擬帳戶。','日線、法人與營收','策略候選股、策略成績、模擬成交'),
    Step('report','綜合研判','ai','A6','程式先寫好整份報告的數字與表格，再請模型寫「AI 綜合研判」。沒有通過檢查時改用規則版，報告照常完成。','大盤、產業籌碼、美股總經、前面步驟的結果、自選股與策略候選','一份研究報告',prompt='report',heading='AI 綜合研判'),
    Step('send','寄出報告','send','A7','到了寄出時間，把報告用 Telegram 寄給開啟報告通知的人；每個人收到的是自己的自選股。綜合研判還沒完成時，寄出規則版。','完成的報告','Telegram 訊息'),
    Step('monitor','盤中監控','program','A8','檢查到價條件。目前沒有即時行情來源，只會回報「等待行情」。','到價提醒的條件','無'),
)
BY_ID={x.id:x for x in STEPS}
OF_ROLE={}
for _step in STEPS:OF_ROLE.setdefault(_step.agent,[]).append(_step)
ROLES=tuple(OF_ROLE)   # A1–A8, in the order they work


def steps_of(agent_ids):return [x for x in STEPS if x.agent in agent_ids]


def keep(db,payload,status,output=None,why='',seconds=0,provider_id='',model='',prompt=None,job_id='',user_id=None):
    """The result of the step a job belongs to; once more when the job is done again. Work outside of a run has none.
    `user_id`: whose own data (watchlist, strategies) it is about; None when it only rests on public data."""
    if not payload.get('run_id') or not payload.get('step'):return None
    row=db.scalar(select(StepResult).where(StepResult.run_id==payload['run_id'],StepResult.step==payload['step']))
    if not row:row=StepResult(run_id=payload['run_id'],step=payload['step']);db.add(row)
    known=BY_ID.get(row.step)
    row.name=next((x['name'] for x in (payload.get('run') or {}).get('steps',[]) if x['id']==row.step),known.name if known else row.step);row.agent=payload.get('scheduled_agent') or ''
    row.status=status;row.output=output or {};row.why=why[:1000];row.seconds=round(seconds,1);row.provider_id=provider_id or '';row.model=model or '';row.prompt=prompt or {};row.job_id=job_id;row.user_id=user_id;row.created_at=now()
    db.flush();return row


def handed_over(db,payload,user_id,step='report'):
    """What the steps before `step` found in this very run, in their order; never something of an earlier run, and
    nothing about another person's data."""
    if not payload.get('run_id'):return []
    order=[x['id'] for x in (payload.get('run') or {}).get('steps',[])];before=order[:order.index(step)] if step in order else order
    rows={x.step:x for x in db.scalars(select(StepResult).where(StepResult.run_id==payload['run_id'],StepResult.status=='ok',or_(StepResult.user_id.is_(None),StepResult.user_id==user_id)))}
    return [rows[x] for x in before if x in rows]


def as_evidence(row):
    """For the model of a later step. Quoted as `step:<code>`: the numbers of its own evidence mean nothing there."""
    return {'id':'step:'+row.step,'type':'step_result','content':{'step':row.name,'summary':row.output.get('summary',''),'observations':[{k:v for k,v in x.items() if k!='evidence_ids'} for x in row.output.get('observations',[])],'missing_data':row.output.get('missing_data',[])}}
