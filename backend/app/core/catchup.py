"""Timed work that is not lost while the computer was off or asleep.

Every timed task remembers until when it was looked at. Whatever was planned between then and now is due:
the newest such time runs once, older ones are only written down. A task that is new, was switched on
again or got another time starts from this moment, because its signature changed: times before that were
never missed. The jobs themselves are de-duplicated by *planned* time, so a restart, a second scheduler
and a task that is just on time never run it twice.
"""
from datetime import datetime,time,timedelta
from typing import NamedTuple
from zoneinfo import ZoneInfo
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from ..models import AppSetting

TZ=ZoneInfo('Asia/Taipei')
LOG_KEY='schedule_log'
LOG_SIZE=60
ON_TIME=timedelta(minutes=2)    # a slow moment is not a missed schedule
LOOK_BACK=timedelta(days=8)     # one more than a week, so a weekly task is still found
LIMITS=('day','off',1,3,6,12)   # what an administrator can choose: the same day, never, or this many hours


class Due(NamedTuple):
    planned:datetime
    late:bool

    def title(self,name,tz=TZ):return f'{name}（補跑，原定 {self.planned.astimezone(tz):%m/%d %H:%M}）' if self.late else name


def at(day,clock,tz=TZ):return datetime.combine(day,time(int(clock[:2]),int(clock[3:])),tz)


def days(start,end,tz=TZ):
    day,last=start.astimezone(tz).date(),end.astimezone(tz).date()
    while day<=last:yield day;day+=timedelta(days=1)


def daily(clock,tz=TZ):return lambda start,end:[at(d,clock,tz) for d in days(start,end,tz)]


def locked(db,key):
    """The row, for this transaction only: two schedulers take turns."""
    db.execute(insert(AppSetting).values(key=key,value={}).on_conflict_do_nothing())
    return db.scalar(select(AppSetting).where(AppSetting.key==key).with_for_update().execution_options(populate_existing=True))


def note(db,title,planned,result,reason,stamp):
    """One line for the schedule page: caught_up, skipped or failed."""
    row=locked(db,LOG_KEY);entry={'at':stamp.isoformat(),'title':title,'planned':[x.isoformat() for x in planned],'result':result,'reason':reason}
    row.value={'entries':[entry,*row.value.get('entries',[])][:LOG_SIZE]}


def log(db):
    row=db.get(AppSetting,LOG_KEY);return row.value.get('entries',[]) if row else []


def in_time(limit,planned,stamp,tz):
    if limit is None:return True
    if limit=='off':return False
    if limit=='day':return planned.astimezone(tz).date()==stamp.astimezone(tz).date()
    return stamp-planned<=timedelta(hours=limit)


class Clock:
    """`with Clock(db,stamp,'upkeep') as clock: clock.due(...)` for every task of that group."""
    def __init__(self,db,stamp,group):self.db=db;self.stamp=stamp;self.key='schedule_clock:'+group;self.seen={}

    def __enter__(self):
        self.row=locked(self.db,self.key);self.before=dict(self.row.value);return self

    def __exit__(self,kind,*_):
        if not kind:self.row.value=self.seen   # tasks that are gone or switched off are forgotten

    def due(self,name,signature,times,title,limit='day',tz=TZ,too_late='超過補跑期限'):
        """The planned time to run now, or None. `times(start,end)` lists planned times around a period."""
        minute=self.stamp.replace(second=0,microsecond=0)-timedelta(microseconds=1);known=self.before.get(name)
        seen=datetime.fromisoformat(known[1]) if known and known[0]==signature else minute
        self.seen[name]=[signature,max(seen,self.stamp).isoformat()]
        start=max(min(seen,minute),self.stamp-LOOK_BACK)
        found=sorted(t for t in times(start,self.stamp) if start<t<=self.stamp)
        if not found:return None
        *older,planned=found;late=self.stamp-planned>ON_TIME
        if late and not in_time(limit,planned,self.stamp,tz):
            note(self.db,title,found,'skipped','補跑已關閉' if limit=='off' else too_late,self.stamp);return None
        if older:note(self.db,title,older,'skipped','只補最近一次',self.stamp)
        if late:note(self.db,title,[planned],'caught_up','',self.stamp)
        return Due(planned,late)
