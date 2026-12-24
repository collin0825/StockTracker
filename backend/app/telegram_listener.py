"""Receives what people send to the setup bot and the alert bot: long polling, so no public address
or open port is needed. Runs as threads of the scheduler, because Telegram allows one receiver per bot.
"""
import logging
import threading
from .db import now,transaction
from .telegram import TelegramError,call
from .telegram_setup import ALERTS,LISTENER,MANAGER,finish_waiting,handle,read,token_of,write

log=logging.getLogger(__name__)
WAIT_SECONDS=50
UPDATES={'manager':['message','managed_bot'],'alerts':['message']}
STALE_SECONDS=180


class Receiver(threading.Thread):
    def __init__(self,kind,token):
        super().__init__(name='telegram-'+kind,daemon=True);self.kind=kind;self.token=token;self.offset=0;self.stopped=threading.Event();self.error=''

    def step(self):
        """One poll. An update counts as seen only after the next poll asks for later ones."""
        for update in call(self.token,'getUpdates',{'offset':self.offset,'timeout':WAIT_SECONDS,'allowed_updates':UPDATES[self.kind]},timeout=WAIT_SECONDS+15):
            if self.stopped.is_set():return
            self.offset=update['update_id']+1
            try:handle(self.kind,self.token,update)
            except Exception as exc:log.warning('telegram %s: %s',self.kind,type(exc).__name__)  # one bad message must not block the rest
        self.error=''

    def run(self):
        pause=5
        while not self.stopped.is_set():
            try:self.step();pause=5
            except TelegramError as exc:
                self.error=str(exc)[:200];self.stopped.wait(600 if exc.code==401 else 60 if exc.code==409 else pause);pause=min(pause*2,120)
            except Exception as exc:
                self.error=type(exc).__name__;log.warning('telegram %s: %s',self.kind,self.error);self.stopped.wait(pause);pause=min(pause*2,120)


def wanted():
    """{kind: token} of the bots that have to be read now."""
    with transaction() as db:found={kind:token_of(read(db,key)) for kind,key in (('manager',MANAGER),('alerts',ALERTS))}
    return {k:v for k,v in found.items() if v}


def supervise(running,start=lambda r:r.start()):
    tokens=wanted()
    for kind,receiver in list(running.items()):
        if tokens.get(kind)!=receiver.token or (receiver.ident and not receiver.is_alive()):receiver.stopped.set();running.pop(kind)
    for kind,token in tokens.items():
        if kind not in running:running[kind]=Receiver(kind,token);start(running[kind])
    finish_waiting()
    with transaction() as db:write(db,LISTENER,{'checked_at':now().isoformat(),'bots':{k:r.error for k,r in running.items()}})


def start():
    """Called once by the scheduler process."""
    def loop():
        running={}
        while True:
            try:supervise(running)
            except Exception as exc:log.warning('telegram: %s',type(exc).__name__)
            threading.Event().wait(5)
    threading.Thread(target=loop,name='telegram-supervisor',daemon=True).start()


def listening(db):
    """{kind: '' when it works, else why not}; empty when the scheduler does not run."""
    from datetime import datetime,timedelta
    value=read(db,LISTENER)
    return value.get('bots',{}) if value and now()-datetime.fromisoformat(value['checked_at'])<timedelta(seconds=STALE_SECONDS) else {}
