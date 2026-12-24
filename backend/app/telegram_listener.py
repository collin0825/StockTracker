"""Receives what people send to the bots: long polling, so no public address or open port is needed.

Telegram allows one receiver per bot, so all of them run as threads of the scheduler, one per token.
A bot can have several uses: the setup bot, the alert bot, and the private chat of its person.
"""
import logging
import threading
from datetime import datetime,timedelta
from sqlalchemy.exc import InterfaceError,OperationalError
from .db import now,transaction
from .telegram import TelegramError,call,chatters,note_chat
from .telegram_chat import Chat,register_commands
from .telegram_setup import ALERTS,LISTENER,MANAGER,finish_waiting,handle,read,token_of,write

log=logging.getLogger(__name__)
WAIT_SECONDS=50
STALE_SECONDS=180
TRIES=5


class Receiver(threading.Thread):
    def __init__(self,token):
        super().__init__(name='telegram-'+token.split(':')[0],daemon=True);self.token=token;self.offset=0;self.tries=0;self.stopped=threading.Event();self.error='';self.kinds=();self.people={}

    def uses(self):return [*self.kinds,*('user:'+uid for uid in self.people.values())]

    def wanted_updates(self):
        return ['message']+(['managed_bot'] if 'manager' in self.kinds else [])+(['callback_query','my_chat_member'] if self.people else [])

    def step(self):
        """One poll. Telegram forgets an update only after a later poll asks for the next one, so a
        message that could not be handled because something was down is read again."""
        for update in call(self.token,'getUpdates',{'offset':self.offset,'timeout':WAIT_SECONDS,'allowed_updates':self.wanted_updates()},timeout=WAIT_SECONDS+15):
            if self.stopped.is_set():return
            try:self.dispatch(update)
            except (OperationalError,InterfaceError):raise
            except TelegramError as exc:
                self.tries+=1
                if exc.code in (0,429) and self.tries<TRIES:raise
                log.warning('telegram %s: reply failed (%s)',self.name,exc.code)
            except Exception as exc:log.warning('telegram %s: %s',self.name,type(exc).__name__)  # one bad message must not block the rest
            self.offset=update['update_id']+1;self.tries=0
        self.error=''

    def dispatch(self,update):
        content=update.get('callback_query') or update.get('message') or {};sender=content.get('from') or {}
        chat=(content.get('message') if 'callback_query' in update else content or {}).get('chat') or (update.get('my_chat_member') or {}).get('chat') or {}
        user_id=self.people.get(str(sender.get('id','')));linking=(content.get('text') or '').startswith('/start ') and self.kinds
        if user_id and not linking and not content.get('managed_bot_created') and 'managed_bot' not in update:
            if chat.get('type')=='private' and str(chat.get('id'))==str(sender['id']):return self.talk(user_id,update)
        for kind in self.kinds:handle(kind,self.token,update)
        if chat and not self.kinds:
            with transaction() as db:
                for uid in self.people.values():note_chat(db,uid,chat)

    def talk(self,user_id,update):
        try:Chat(user_id,self.token,update).handle()
        except (OperationalError,InterfaceError,TelegramError):raise
        except Exception as exc:
            log.warning('telegram chat: %s',type(exc).__name__)
            Chat(user_id,self.token,update).say('處理這則訊息時發生問題，請到網站確認有沒有記到。')

    def run(self):
        pause=5
        while not self.stopped.is_set():
            try:self.step();pause=5
            except TelegramError as exc:
                self.error=str(exc)[:200];self.stopped.wait(600 if exc.code==401 else 60 if exc.code==409 else pause);pause=min(pause*2,120)
            except Exception as exc:
                self.error='資料庫暫時無法使用' if isinstance(exc,(OperationalError,InterfaceError)) else type(exc).__name__;log.warning('telegram %s: %s',self.name,type(exc).__name__);self.stopped.wait(pause);pause=min(pause*2,120)


def wanted():
    """{token: {'kinds': (...), 'people': {chat id: user id}}} of the bots that have to be read now."""
    found={}
    def of(token):return found.setdefault(token,{'kinds':(),'people':{}})
    with transaction() as db:
        for kind,key in (('manager',MANAGER),('alerts',ALERTS)):
            token=token_of(read(db,key))
            if token:of(token)['kinds']+=(kind,)
        for uid,config in chatters(db):of(config['token'])['people'].setdefault(config['chat_id'],uid)
    return found


def supervise(running,start=lambda r:r.start()):
    bots=wanted()
    for token,receiver in list(running.items()):
        if token not in bots or (receiver.ident and not receiver.is_alive()):receiver.stopped.set();running.pop(token)
    for token,bot in bots.items():
        new=token not in running;receiver=running[token] if not new else running.setdefault(token,Receiver(token));menu=bot['people'] and not receiver.people
        receiver.kinds,receiver.people=bot['kinds'],bot['people']
        if menu:
            try:register_commands(token)
            except TelegramError:pass   # only the list of suggestions
        if new:start(receiver)
    finish_waiting()
    with transaction() as db:write(db,LISTENER,{'checked_at':now().isoformat(),'bots':{use:r.error for r in running.values() for use in r.uses()}})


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
    """{use: '' when it works, else why not}; empty when the scheduler does not run."""
    value=read(db,LISTENER)
    return value.get('bots',{}) if value and now()-datetime.fromisoformat(value['checked_at'])<timedelta(seconds=STALE_SECONDS) else {}
