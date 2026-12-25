"""Readings that take longer than a request may: worked on in this process, so that a picture never leaves its memory.

A phone asks again until the answer is there; a browser would give up on one long request. After a restart
nothing is left, and the picture is taken again.
"""
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from ...core import quota
from ...models import uid

log=logging.getLogger(__name__)
KEPT=600                   # seconds an answer stays
MINE,ALL=2,8               # readings at a time, of one person and of everybody
_pool=ThreadPoolExecutor(2,'scan');_lock=threading.Lock();_tickets={}


def start(user_id,work):
    """`work()` returns the answer or raises ValueError with words for the person. The number to ask with."""
    with _lock:
        for key in [k for k,t in _tickets.items() if time.monotonic()-t['at']>KEPT and t['state']!='reading']:del _tickets[key]
        busy=[t for t in _tickets.values() if t['state']=='reading']
        if sum(t['user']==user_id for t in busy)>=MINE:raise ValueError('前面的還在讀取，請等一下再傳。')
        if len(busy)>=ALL:raise ValueError('現在有很多人在讀取，請過一分鐘再試。')
        number=uid();ticket=_tickets[number]={'user':user_id,'at':time.monotonic(),'state':'reading'}
    _pool.submit(_run,ticket,user_id,work);return number


def _run(ticket,user_id,work):
    try:
        with quota.acting_for(user_id):done={'state':'done','result':work()}
    except ValueError as exc:done={'state':'failed','error':str(exc)}
    except Exception as exc:
        log.warning('Not read: %s',type(exc).__name__);done={'state':'failed','error':'讀取時發生問題，請再試一次。'}
    with _lock:ticket.update(done,at=time.monotonic())


def look(user_id,number):
    """{state: reading | done | failed, …}, or None for what is gone or belongs to somebody else."""
    with _lock:ticket=_tickets.get(number);return dict(ticket) if ticket and ticket['user']==user_id else None
