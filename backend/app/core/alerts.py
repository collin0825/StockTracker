"""System alerts → the Telegram of every system administrator who wants them: through the shared alert
bot once they are connected to it, until then through their own bot (telegram_setup.alert_recipients).

Prometheus decides *what* is wrong (monitoring/prometheus/rules.yml); this module only delivers it.
It runs as a thread inside the scheduler and sends directly instead of through the job queue, and it
keeps the last known recipients in memory, so an alert still goes out when the database, the API or
the workers are the part that broke. If this whole stack (or the Podman VM) is down, the watchdog in
scripts/deploy.py on the host takes over. docs/observability.md has the full picture.

Messages carry rule summaries only: service, queue and source names, never financial or personal data.
"""
import json
import logging
import sys
import threading
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
import httpx
from ..config import settings
from ..db import now,transaction
from ..models import AppSetting

log=logging.getLogger(__name__)
TZ=ZoneInfo('Asia/Taipei')
STATE_KEY='system_alerts_state'
POLL_SECONDS=30
UNREACHABLE_AFTER=5      # polls without Prometheus before that itself is reported
RETRY_AFTER=timedelta(minutes=2)
MAX_LINES=12
LEVELS={'critical':'嚴重','warning':'警告','info':'提醒'}


def fetch_firing():
    """{fingerprint: alert} for everything Prometheus currently reports as firing."""
    with httpx.Client(timeout=10,trust_env=False) as http:response=http.get(settings().prometheus_url.rstrip('/')+'/api/v1/alerts')
    response.raise_for_status();data=response.json()
    if data.get('status')!='success':raise ValueError('Prometheus 回應異常')
    firing={}
    for x in data['data']['alerts']:
        if x.get('state')!='firing':continue
        labels=x.get('labels',{});severity=labels.get('severity','warning')
        firing[json.dumps(labels,sort_keys=True)]={'name':labels.get('alertname',''),'severity':severity if severity in LEVELS else 'warning','summary':x.get('annotations',{}).get('summary') or labels.get('alertname',''),'since':x.get('activeAt',''),**({'scheduled':True} if labels.get('scheduled') else {})}
    return firing


def wants(config,alert):
    # A report that failed in a scheduled flow is told with the result of that flow (run_notices.py), unless somebody wants no results.
    if alert.get('scheduled') and config.get('runs')!='none':return False
    return alert['severity']!='info' or config.get('system_alert_level')=='info'


def clock(value):
    try:return datetime.fromisoformat(value.replace('Z','+00:00')).astimezone(TZ).strftime('%m/%d %H:%M')
    except ValueError:return ''


def compose(new,resolved):
    order=list(LEVELS);blocks=[]
    def lines(rows,render):
        shown=[render(x) for x in rows[:MAX_LINES]]
        return shown+([f'…另有 {len(rows)-MAX_LINES} 項'] if len(rows)>MAX_LINES else [])
    if new:blocks.append('\n'.join(['【系統告警】']+lines(sorted(new,key=lambda x:order.index(x['severity'])),lambda x:f'▸ {LEVELS[x["severity"]]}｜{x["summary"]}'+(f'（自 {clock(x["since"])}）' if clock(x['since']) else ''))))
    if resolved:blocks.append('\n'.join(['【告警解除】']+lines(resolved,lambda x:'▸ '+x['summary'])))
    return '\n\n'.join(blocks)


class Notifier:
    """One `step()` per poll. `active[fp]['told']` lists who received an alert, so a failed send is
    retried, a new administrator hears about what is already broken, and nobody hears twice."""
    def __init__(self,fetch=fetch_firing,send=None):
        from ..telegram import send_text
        self.fetch=fetch;self.send=send or send_text
        self.active={};self.people=[];self.misses=0;self.loaded=False;self.paused={};self.last_sent_at=None;self.last_error=''

    def refresh_people(self):
        from ..telegram_setup import alert_recipients
        try:
            with transaction() as db:
                if not self.loaded:
                    row=db.get(AppSetting,STATE_KEY)
                    if row:self.active=dict(row.value.get('active',{}));self.last_sent_at=row.value.get('last_sent_at')
                    self.loaded=True
                self.people=alert_recipients(db)
        except Exception as exc:log.warning('system alerts: recipients unchanged (%s)',type(exc).__name__)

    def firing(self,stamp):
        try:found=self.fetch();self.misses=0;return found
        except Exception as exc:
            self.misses+=1;log.warning('system alerts: Prometheus %s',type(exc).__name__)
        # Unknown is not resolved: keep what was firing, and say so once monitoring itself looks down.
        found={k:v for k,v in self.active.items() if not v.get('gone')}
        if self.misses>=UNREACHABLE_AFTER:found.setdefault('monitoring',{'name':'MonitoringDown','severity':'critical','summary':'監控主機 Prometheus 沒有回應，目前無法判斷其他服務狀態','since':stamp.isoformat()})
        return found

    def step(self,stamp=None):
        stamp=stamp or now();self.refresh_people();firing=self.firing(stamp);sent=0
        for fp,alert in firing.items():self.active[fp]={**alert,'told':self.active.get(fp,{}).get('told',[]),'gone':False}
        for fp,alert in self.active.items():
            if fp not in firing:alert['gone']=True
        for uid,config in self.people:
            if self.paused.get(uid,stamp)>stamp:continue
            new=[a for a in self.active.values() if not a['gone'] and uid not in a['told'] and wants(config,a)]
            resolved=[a for a in self.active.values() if a['gone'] and uid in a['told']]
            if not new and not resolved:continue
            try:self.send(config,compose(new,resolved))
            except Exception as exc:
                self.paused[uid]=stamp+RETRY_AFTER;self.last_error=str(exc)[:200] if isinstance(exc,ValueError) else type(exc).__name__
                count('failed');continue
            for a in new:a['told']=[*a['told'],uid]
            for a in resolved:a['told']=[x for x in a['told'] if x!=uid]
            self.last_sent_at=stamp.isoformat();self.last_error='';count('sent');sent+=1
        people={uid for uid,_ in self.people}
        self.active={fp:a for fp,a in self.active.items() if not a['gone'] or people&set(a['told'])}
        self.save(stamp)
        return sent

    def save(self,stamp):
        value={'checked_at':stamp.isoformat(),'monitoring_ok':not self.misses,'active':self.active,'recipients':len(self.people),'last_sent_at':self.last_sent_at,'last_error':self.last_error}
        try:
            with transaction() as db:
                row=db.get(AppSetting,STATE_KEY)
                if row:row.value=value
                else:db.add(AppSetting(key=STATE_KEY,value=value))
        except Exception as exc:log.warning('system alerts: state not saved (%s)',type(exc).__name__)


def count(result):
    from .metrics import SYSTEM_ALERTS
    SYSTEM_ALERTS.labels(result).inc()


def start():
    """Called once by the scheduler process."""
    if not settings().prometheus_url:return None
    logging.getLogger('httpx').setLevel(logging.WARNING)  # one line per poll otherwise
    notifier=Notifier();stop=threading.Event()
    def loop():
        while not stop.is_set():
            try:notifier.step()
            except Exception as exc:log.warning('system alerts: %s',type(exc).__name__)
            stop.wait(POLL_SECONDS)
    threading.Thread(target=loop,name='system-alerts',daemon=True).start()
    return stop


def status(db):
    row=db.get(AppSetting,STATE_KEY);value=dict(row.value) if row else {}
    checked=value.get('checked_at')
    running=bool(checked and now()-datetime.fromisoformat(checked)<timedelta(seconds=POLL_SECONDS*6))
    active=[{k:a.get(k) for k in ('name','severity','summary','since')}|{'delivered':bool(a.get('told'))} for a in value.get('active',{}).values() if not a.get('gone')]
    return {'configured':bool(settings().prometheus_url),'running':running,'checked_at':checked,'monitoring_ok':bool(value.get('monitoring_ok')),'recipients':value.get('recipients',0),'last_sent_at':value.get('last_sent_at'),'last_error':value.get('last_error',''),
            'active':sorted(active,key=lambda x:(list(LEVELS).index(x['severity']),x['since']))}


def send_test(db,user_id):
    """A sample in the real format, the way this administrator receives alerts, to nobody else."""
    from ..telegram import send_text
    from ..telegram_setup import alert_route
    config=alert_route(db,user_id)
    if not config:raise ValueError('你目前收不到系統告警，請先連接告警 bot')
    text=compose([{'severity':'warning','summary':'這是測試告警，系統目前沒有因此異常','since':now().isoformat()}],[])
    return {'status':'sent','message_id':send_text(config,text)['message_id']}


def host_recipients():
    """For the host watchdog, which must be able to reach the phone while no container runs."""
    from ..telegram_setup import alert_recipients
    with transaction() as db:return [{'token':c['token'],'chat_id':c['chat_id']} for _,c in alert_recipients(db)]


if __name__=='__main__':
    if sys.argv[1:]!=['recipients']:raise SystemExit('usage: python -m app.core.alerts recipients')
    print(json.dumps(host_recipients()))
