"""Reminders of one person (docs/telegram.md). In the `ledger` schema, because they point at its accounts."""
from datetime import date,datetime
from decimal import Decimal
from sqlalchemy import String,Text,DateTime,Date,Numeric,Integer,Boolean,CheckConstraint,ForeignKey,Index,UniqueConstraint,text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped,mapped_column
from ...db import Base,now
from ...models import uid

SCHEMA='ledger'


class Reminder(Base):
    """Something to be done by a day: once, or again and again. `due_on` is the period that is open now."""
    __tablename__='reminders'
    __table_args__=(
        UniqueConstraint('user_id','client_ref'),
        CheckConstraint("status='draft' OR due_on IS NOT NULL",name='ck_ledger_reminder_due'),
        Index('ix_ledger_reminders_next','next_at',postgresql_where=text("status='active'")),
        # The switch on a credit card has one reminder, however often it is switched.
        Index('uq_ledger_reminders_card','account_id',unique=True,postgresql_where=text('follows_card')),
        {'schema':SCHEMA})
    id:Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    user_id:Mapped[str]=mapped_column(String(36),index=True)
    name:Mapped[str]=mapped_column(String(100),default='')
    kind:Mapped[str]=mapped_column(String(10),default='other')  # card | other
    account_id:Mapped[str|None]=mapped_column(ForeignKey(SCHEMA+'.accounts.id',ondelete='SET NULL'),nullable=True)  # the credit card, of the same person
    amount:Mapped[Decimal|None]=mapped_column(Numeric(14,2),nullable=True)
    currency:Mapped[str]=mapped_column(String(3),default='TWD')
    due_on:Mapped[date|None]=mapped_column(Date,nullable=True)
    cycle_on:Mapped[date|None]=mapped_column(Date,nullable=True)       # the day the rhythm gives; a bill may move due_on for one time
    anchor_day:Mapped[int|None]=mapped_column(Integer,nullable=True)   # 31 stays 31 after a short month
    repeat:Mapped[str]=mapped_column(String(10),default='none')        # none | weekly | monthly | yearly
    remind_at:Mapped[str]=mapped_column(String(5),default='09:00')
    days_before:Mapped[list]=mapped_column(JSONB,default=lambda:[3,0])
    snoozed_to:Mapped[date|None]=mapped_column(Date,nullable=True)
    next_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)   # when there is something to do; everything before it is done
    status:Mapped[str]=mapped_column(String(10),default='active')      # draft (not confirmed yet) | active | paused | done
    source:Mapped[str]=mapped_column(String(10),default='web')         # web | text | photo
    follows_card:Mapped[bool]=mapped_column(Boolean,default=False,server_default=text('false'))   # made by the switch on the account form
    client_ref:Mapped[str|None]=mapped_column(String(80),nullable=True)   # the Telegram message it came from
    detail:Mapped[dict]=mapped_column(JSONB,default=dict)              # what a bill said, and the message that shows a draft
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)
    updated_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)


class ReminderEvent(Base):
    """What happened in one period. The key is what keeps a message from being sent twice."""
    __tablename__='reminder_events'
    __table_args__={'schema':SCHEMA}
    reminder_id:Mapped[str]=mapped_column(ForeignKey(SCHEMA+'.reminders.id',ondelete='CASCADE'),primary_key=True)
    due_on:Mapped[date]=mapped_column(Date,primary_key=True)
    step:Mapped[str]=mapped_column(String(20),primary_key=True)        # d3 | d0 | late | again:2027-01-06 | over
    result:Mapped[str]=mapped_column(String(10))                       # queued | skipped | paid | missed
    amount:Mapped[Decimal|None]=mapped_column(Numeric(14,2),nullable=True)
    transaction_id:Mapped[str|None]=mapped_column(String(36),nullable=True)
    detail:Mapped[dict]=mapped_column(JSONB,default=dict)
    note:Mapped[str]=mapped_column(Text,default='')
    at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)
