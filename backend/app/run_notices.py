"""How a scheduled flow went → the alert bot.

One message for every start of a flow that writes or sends a report: it worked, something is missing, it failed, it was made up
for, or it never began. A day without trading has no planned time, so nothing is said about it. Every administrator chooses all
of them, only trouble, or none; those without the alert bot hear about failures through their own bot, as with every other alert.

It runs as a thread of the scheduler, beside the loop that starts the flows: when that loop hangs, a start that did not happen
is still noticed. The messages have names of flows, roles and sources, counts and reasons of the program; nothing about stocks,
money or people. docs/observability.md has the full picture.
"""
import logging
import threading
from datetime import datetime,timedelta
from uuid import NAMESPACE_URL,uuid5
from zoneinfo import ZoneInfo
from sqlalchemy import func,select
from .core.alerts import RETRY_AFTER,count
from .core.catchup import LOOK_BACK,ON_TIME,TZ,locked,log as schedule_log
from .db import now,transaction
from .flow_steps import AI_OFF
from .llm import RULES
from .models import AppSetting,Job,Schedule,WorkflowEvent
from .modules.compose import layout as L
from .research_runs import RUN,engine,jobs_of,run_view,source_names

log=logging.getLogger(__name__)
KEY='run_notices'
POLL_SECONDS=30
SETTLED=timedelta(seconds=20)     # a moment for whatever the last step still adds
NOT_BEGUN=16                      # looks in a row without a start (8 minutes awake): a computer that was asleep makes up for it first
OVERDUE=timedelta(minutes=30)     # after the last deadline of a run that does not end
KEEP=timedelta(hours=12)          # a message that cannot be delivered
LOST=('failed','expired','cancelled');OPEN=('running','waiting')
TITLE={'ok':'成功','gaps':'完成，但有缺','failed':'失敗','cancelled':'已取消'}


def moment(value):return value.astimezone(TZ).strftime('%m/%d %H:%M')


def reports(steps):return any(s['id']=='report' or s['kind']=='send' for s in steps)


# ---------- what one run comes down to ----------

def switched_off(step):return step['state']=='fallback' and any(x['why']==AI_OFF for x in step['notes'])


def fine(step):
    """A source that may only be asked again later is not a gap: the data of before is used. Nor is AI that somebody keeps off."""
    return step['state'] in ('ok','skipped') or switched_off(step) or step['kind']=='download' and step['state']=='partial' and not any(step['jobs'].get(x) for x in LOST)


def _claim_detail(attempt):
    ranks=attempt.get('claim_ranks') or []
    has_num=bool(attempt.get('claim_numbers'))
    parts=[]
    if has_num:parts.append('自己寫了數字')
    if ranks:parts.append('用了排名詞'+'、'.join('「'+w+'」' for w in ranks[:6]))
    return '、'.join(parts)


def _failure_kind(step):
    """Classify why an AI step did not produce an adopted answer."""
    attempts=step.get('attempts') or []
    if any(x.get('check') for x in attempts):return 'rejected'
    err=next((x.get('error') for x in reversed(attempts) if x.get('error')),'')
    if err in ('timeout','late'):return 'timeout'
    if err in ('connection_error','http_error'):return 'unreachable'
    why=' '.join(n.get('why','') for n in step.get('notes',[]))
    if '逾時' in why or '時間到了' in why:return 'timeout'
    if '連線' in why or '連不上' in why or 'HTTP ' in why:return 'unreachable'
    return 'other'


def reason(step):
    """In one sentence. What a model wrote is never quoted: it is about stocks. Fixed ranking words (e.g. 「最高」) are safe."""
    refused=next((x for x in reversed(step.get('attempts',[])) if x.get('check')),None) if step['state'] in ('fallback','failed') else None
    if refused:
        if refused['check']=='invalid_claims':
            detail=_claim_detail(refused)
            return f'「{step["name"]}」寫的內容沒有通過檢查（{detail or RULES["invalid_claims"]}）'
        return f'「{step["name"]}」寫的內容沒有通過檢查（{RULES[refused["check"]]}）'
    kind=_failure_kind(step) if step.get('ai') else 'other'
    if kind=='timeout':return f'「{step["name"]}」模型回應逾時'
    if kind=='unreachable':return f'「{step["name"]}」連不上模型'
    why=next((x['why'] for x in step['notes'] if x['why']),'')
    return f'「{step["name"]}」{why or "沒有完成"}'[:200]


def _good_note(good):
    """Brief annotation on the AI line when an adopted step needed a second try or partial trimming."""
    notes=[]
    for s in good:
        retried=len(s.get('attempts') or [])>1 or bool(s.get('again'))
        trimmed=bool(s.get('trimmed'))
        if retried and trimmed:notes.append(f'「{s["name"]}」第二次拿掉部分內容後採用')
        elif trimmed:notes.append(f'「{s["name"]}」拿掉部分內容後採用')
        elif retried:notes.append(f'「{s["name"]}」第二次通過')
    return '（'+'；'.join(notes)+'）' if notes else ''


def about_ai(steps,jobs):
    """Whether a model really wrote something: a step can also end well without one, because it is off or had nothing to read."""
    asked=[s for s in steps if s['ai'] and s['state']!='skipped'];lost=[s for s in asked if not fine(s)];made={j.payload.get('step'):j.result for j in jobs if not j.payload.get('user_id')}
    if any(s['state'] in OPEN for s in asked):return '還沒有做完'
    wrote=lambda s:{'report':made.get('report',{}).get('status')=='ai_reviewed','digest':made.get('digest',{}).get('mode')=='llm'}.get(s['id'],True)
    idle=lambda s:s['id']=='report' and bool(made.get('report',{}).get('no_news')) or s['id']=='digest' and made.get('digest',{}).get('mode')=='none'
    good=[s for s in asked if s['state']=='ok' and wrote(s)];off=[s for s in asked if s not in lost and not idle(s) and (switched_off(s) or s['id']=='report' and s not in good)]
    if not good+lost+off:return '沒有用到'
    named_sep=lambda rows:'、'.join('「'+s['name']+'」' for s in rows)
    named_tight=lambda rows:''.join('「'+s['name']+'」' for s in rows)
    without=any(s['id']=='report' for s in lost+off)
    if not lost:
        if good:
            head='有使用'+_good_note(good)
            return '，'.join(x for x in (head,f'{named_sep(off)}的 AI 沒有開啟' if off else '','報告改用程式整理的內容' if without else '') if x)
        return '，'.join(x for x in ('沒有使用',f'{named_sep(off)}的 AI 沒有開啟' if off else '','報告改用程式整理的內容' if without else '') if x)
    rejected=[s for s in lost if _failure_kind(s)=='rejected']
    timed_out=[s for s in lost if _failure_kind(s)=='timeout']
    unreach=[s for s in lost if _failure_kind(s)=='unreachable']
    other=[s for s in lost if _failure_kind(s)=='other']
    issues=[]
    if rejected:issues.append(f'{named_tight(rejected)}寫的內容沒有通過檢查，沒有採用')
    if timed_out:issues.append(f'{named_tight(timed_out)}逾時')
    if unreach:issues.append(f'{named_tight(unreach)}連不上模型')
    if other:issues.append(f'{named_tight(other)}沒有完成')
    if good:
        head='有使用'+_good_note(good)+'，但'+'，'.join(issues)
    elif rejected:
        head='有執行，但'+'，'.join(issues)
    elif timed_out or unreach:
        head='，'.join(issues)
    else:
        head='沒有使用，'+'，'.join(issues)
    tail=[]
    if off:tail.append(f'{named_sep(off)}的 AI 沒有開啟')
    if without:tail.append('報告改用程式整理的內容')
    return head+('；'+'，'.join(tail) if tail else '')


def about_sources(jobs,names):
    states=[(j.status,j.payload['source_id']) for j in jobs if j.kind=='source_sync'];lost=[sid for s,sid in states if s in LOST];good=sum(s=='succeeded' for s,_ in states);bad=len(lost);later=len(states)-good-bad
    if not states:return ''
    names=[names.get(x,x) for x in lost];named='（'+'、'.join(names[:3])+('等' if len(names)>3 else '')+'）' if names else ''
    return '，'.join(x for x in (f'{good} 個更新了' if bad or later else f'{good} 個都更新了',f'{bad} 個失敗{named}' if bad else '',f'{later} 個稍後才能再下載' if later else '') if x)


def messages(jobs):
    """(delivered, lost); whoever has no message because the own report failed counts as well."""
    return sum(j.kind=='send_report' and j.status=='succeeded' for j in jobs),sum(j.payload.get('step')=='send' and j.status in LOST for j in jobs)


def about_message(steps,jobs):
    step=next((s for s in steps if s['kind']=='send'),None);good,bad=messages(jobs)
    if not step:return '這個流程只產生報告，不寄送'
    if good and bad:return f'{good} 人已送出，{bad} 人沒有送出'
    if good:return '已送出' if good==1 else f'已送出給 {good} 人'
    if bad or step['state'] in OPEN:return '沒有送出'
    if any(j.payload.get('run',{}).get('quiet') for j in jobs):return '補跑時已經收盤，只留在網站'
    return step['notes'][0]['why'] if step['notes'] else '只留在網站'


def took(seconds):return f'{round(seconds)} 秒' if seconds<90 else f'{round(seconds/60)} 分鐘'


def result_of(view,jobs,names,stuck=False):
    """(level, whether a failure is to be told in any case, text) of a run that is over."""
    steps=view['steps'];good,bad=messages(jobs);unsent=bad and not good
    state='failed' if stuck or unsent or view['state']=='failed' else 'cancelled' if view['state']=='cancelled' else 'ok' if all(fine(s) for s in steps) else 'gaps'
    late=view['trigger']=='caught_up';begun=datetime.fromisoformat(view['started_at']);ended=view['ended_at'] and datetime.fromisoformat(view['ended_at'])
    work_ended=max((datetime.fromisoformat(s['ended_at']) for s in steps if s['kind']!='send' and s.get('ended_at')),default=None)
    send_step=next((s for s in steps if s['kind']=='send'),None)
    sent_at=datetime.fromisoformat(send_step['ended_at']) if send_step and send_step.get('ended_at') and good else None
    waited_to_send=bool(work_ended and sent_at and (sent_at-work_ended).total_seconds()>=60)
    if waited_to_send:
        timing=f'{work_ended.astimezone(TZ):%H:%M} 整理完成（花了 {took((work_ended-begun).total_seconds())}），{sent_at.astimezone(TZ):%H:%M} 依設定的時間寄出'
    elif work_ended or ended:
        timing=f'花了 {took(((work_ended or ended)-begun).total_seconds())}'
    else:
        timing=''
    trouble=[s for s in steps if not fine(s) and s['kind']!='download'];at=next((s['name'] for s in steps if s['state'] in OPEN),'')
    why=f'過了最後期限還沒有做完，停在「{at}」' if stuck else '；'.join(reason(s) for s in trouble) if trouble else ''
    sources=about_sources(jobs,names)
    lines=[f'【排程{"補跑" if late else ""}{TITLE[state]}】{view["name"]}',f'預定 {moment(datetime.fromisoformat(view["planned_at"]))}，{begun.astimezone(TZ):%H:%M} {"補跑" if late else "開始"}'+(f'，{timing}' if timing else ''),
        'AI：'+about_ai(steps,jobs),*(['資料來源：'+sources] if sources else []),'報告：'+about_message(steps,jobs),*(['原因：'+why] if why else [])]
    level='failed' if state in ('failed','cancelled') else 'gaps' if late else state
    return level,level=='failed' or any(j.kind in ('report','send_report') and j.status=='failed' for j in jobs),'\n'.join(lines)


def ended(db,since,told,stamp):
    """[(key, level, always, text)] of the scheduled runs that are over and not told yet."""
    trigger=Job.payload['run']['trigger'].astext;out=[]
    ids=[x for x in db.scalars(select(RUN).select_from(Job).where(RUN.is_not(None),Job.created_at>=max(since,stamp-timedelta(days=1)),trigger.in_(('schedule','caught_up'))).group_by(RUN).order_by(func.min(Job.created_at))) if x not in told]
    if not ids:return out
    found=jobs_of(db,*ids);names=source_names(db)
    for rid in ids:
        jobs=found[rid];view=run_view(db,rid,jobs,'',stamp,names)
        if not reports(view['steps']):told[rid]=stamp.isoformat();continue
        last=max([j.deadline_at for j in jobs if j.deadline_at] or [jobs[0].created_at+timedelta(hours=2)]);stuck=view['state'] in OPEN
        if stuck and stamp<last+OVERDUE or max(j.updated_at for j in jobs)>stamp-SETTLED:continue
        out.append((rid,*result_of(view,jobs,names,stuck)))
    return out


# ---------- what did not begin ----------

def run_id(schedule,planned):
    """As agent_schedule.py numbers it."""
    return str(uuid5(NAMESPACE_URL,f'wealth-os:{schedule.id}:{planned.astimezone(ZoneInfo(schedule.timezone)).date()}:{schedule.time}'))


def not_run(name,planned,why):
    return 'failed',True,f'【排程沒有執行】{name}\n預定 {"、".join(moment(x) for x in planned[-5:])}\n原因：{why}'


def flows_with_reports(db):
    flows={x.id:x for x in db.scalars(select(WorkflowEvent))}
    return {fid:f for fid,f in flows.items() if any(s.id=='report' or s.kind=='send' for s,_ in L.steps_in(db,f))}


def given_up(db,flows,since,told):
    """What the scheduler wrote down as not run: too late, only the newest is made up for, or it could not be started."""
    out=[];names={s.name:flows[s.event_id] for s in db.scalars(select(Schedule).where(Schedule.event_id.in_(flows))) if not s.config.get('archived')}
    for x in reversed(schedule_log(db)):
        key=f"log:{x['title']}:{x['planned'][-1]}"
        if x['result'] in ('skipped','failed') and x['title'] in names and datetime.fromisoformat(x['at'])>since and key not in told:out.append((key,*not_run(names[x['title']].name,[datetime.fromisoformat(t) for t in x['planned']],x['reason'])))
    return out


def not_begun(db,flows,state,told,stamp):
    """Planned, and nobody started it: found by comparing the plan with the jobs."""
    from .scheduler import planned_times,signature
    row=db.get(AppSetting,'scheduler');since=(row.value if row else {}).get('since','');known,waited,out=state.get('schedules',{}),state.get('late',{}),[];state['schedules'],state['late']={},{}
    if not engine(db):return out
    given={(x['title'],t) for x in schedule_log(db) for t in x['planned'] if x['result']!='caught_up'}
    for s in db.scalars(select(Schedule).where(Schedule.enabled.is_(True),Schedule.event_id.in_([k for k,f in flows.items() if f.enabled]))):
        plan=signature(s,since);before=known.get(s.id);start=max(datetime.fromisoformat(before[1]),stamp-LOOK_BACK) if before and before[0]==plan else stamp;until=max(start,stamp-ON_TIME);open_=[]
        for planned in sorted(t for t in planned_times(db,s)(start,until) if start<t<=until):
            key=f'{s.id}:{planned.isoformat()}'
            if key in told or (s.name,planned.isoformat()) in given or db.scalar(select(Job.id).where(RUN==run_id(s,planned)).limit(1)):continue
            looks=waited.get(key,0)+1
            if looks<NOT_BEGUN:state['late'][key]=looks;open_.append(planned)
            else:out.append((key,*not_run(flows[s.event_id].name,[planned],'過了預定時間還沒有開始，請到「AI 與流程」確認排程有沒有在執行')))
        state['schedules'][s.id]=[plan,(min(open_)-timedelta(seconds=1) if open_ else until).isoformat()]
    return out


# ---------- telling ----------

def wants(config,x):
    """`runs`: all, problems or none for the alert bot; 'failures' stands for somebody who still has alerts on the own bot."""
    choice=config.get('runs','failures');return choice=='all' or choice=='problems' and x['level']!='ok' or choice=='failures' and x['always']


class Notifier:
    def __init__(self,send=None):
        from .telegram import send_text
        self.send=send or send_text;self.paused={}

    def look(self,stamp):
        """What there is to tell, and to whom: [(user id, configuration, key, text)]."""
        from .telegram_setup import alert_recipients
        with transaction() as db:
            row=locked(db,KEY);state=dict(row.value) or {'since':stamp.isoformat()};since=datetime.fromisoformat(state['since'])
            told={k:t for k,t in state.get('told',{}).items() if datetime.fromisoformat(t)>stamp-LOOK_BACK-timedelta(days=2)};flows=flows_with_reports(db)
            new=[*ended(db,since,told,stamp),*given_up(db,flows,since,told),*not_begun(db,flows,state,told,stamp)]
            for key,*_ in new:told[key]=stamp.isoformat()
            people=alert_recipients(db);waiting=[*state.get('waiting',[]),*({'key':k,'level':level,'always':always,'text':text,'at':stamp.isoformat(),'told':[]} for k,level,always,text in new)]
            waiting=[x for x in waiting if datetime.fromisoformat(x['at'])>stamp-KEEP and any(wants(c,x) and uid not in x['told'] for uid,c in people)]
            row.value={**state,'told':told,'waiting':waiting}
            return [(uid,c,x['key'],x['text']) for x in waiting for uid,c in people if wants(c,x) and uid not in x['told']]

    def step(self,stamp=None):
        stamp=stamp or now();sent=0
        for uid,config,key,text in self.look(stamp):
            if self.paused.get(uid,stamp)>stamp:continue
            try:self.send(config,text)
            except Exception as exc:
                self.paused[uid]=stamp+RETRY_AFTER;log.warning('run notices: not sent (%s)',type(exc).__name__);count('failed');continue
            count('sent');sent+=1
            with transaction() as db:
                row=locked(db,KEY);row.value={**row.value,'waiting':[{**x,'told':[*x['told'],uid]} if x['key']==key else x for x in row.value.get('waiting',[])]}
        return sent


def start():
    """Called once by the scheduler process."""
    logging.getLogger('httpx').setLevel(logging.WARNING)
    notifier=Notifier();stop=threading.Event()
    def loop():
        while not stop.is_set():
            try:notifier.step()
            except Exception as exc:log.warning('run notices: %s',type(exc).__name__)
            stop.wait(POLL_SECONDS)
    threading.Thread(target=loop,name='run-notices',daemon=True).start()
    return stop
