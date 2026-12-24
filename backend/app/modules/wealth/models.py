"""`wealth` schema: real holdings and daily net-worth snapshots of a space, advisor history of a person."""
from datetime import date,datetime
from decimal import Decimal
from sqlalchemy import String,Text,DateTime,Date,Numeric,Integer,ForeignKey,UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped,mapped_column
from ...db import Base,now
from ...models import uid

SCHEMA='wealth'
OWNER='owner'


class Holding(Base):
    """Real (not paper) positions, entered by hand or from a broker CSV."""
    __tablename__='holdings'
    __table_args__=(UniqueConstraint('user_id','account_id','instrument_id'),{'schema':SCHEMA})
    id:Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    space_id:Mapped[str]=mapped_column('user_id',String(36))
    account_id:Mapped[str|None]=mapped_column(ForeignKey('ledger.accounts.id'),nullable=True)
    instrument_id:Mapped[str]=mapped_column(ForeignKey('instruments.id'))
    quantity:Mapped[int]=mapped_column(Integer)
    avg_cost:Mapped[Decimal]=mapped_column(Numeric(18,4),default=0)
    note:Mapped[str]=mapped_column(Text,default='')
    updated_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)


class NetWorthSnapshot(Base):
    __tablename__='net_worth_snapshots'
    __table_args__=(UniqueConstraint('user_id','day'),{'schema':SCHEMA})
    id:Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    space_id:Mapped[str]=mapped_column('user_id',String(36))
    day:Mapped[date]=mapped_column(Date,index=True)
    cash:Mapped[Decimal]=mapped_column(Numeric(16,2))
    securities:Mapped[Decimal]=mapped_column(Numeric(16,2))
    liabilities:Mapped[Decimal]=mapped_column(Numeric(16,2))
    net_worth:Mapped[Decimal]=mapped_column(Numeric(16,2))
    detail:Mapped[dict]=mapped_column(JSONB,default=dict)
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)


class FxRate(Base):
    """TWD per unit of a foreign currency, one row per day (modules/wealth/fx.py). Shared by all users."""
    __tablename__='fx_rates'
    __table_args__={'schema':SCHEMA}
    currency:Mapped[str]=mapped_column(String(3),primary_key=True)
    day:Mapped[date]=mapped_column(Date,primary_key=True)
    rate:Mapped[Decimal]=mapped_column(Numeric(18,8))
    source:Mapped[str]=mapped_column(String(40))
    fetched_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)


class AdvisorQuestion(Base):
    __tablename__='advisor_questions'
    __table_args__={'schema':SCHEMA}
    id:Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    user_id:Mapped[str]=mapped_column(String(36))
    space_id:Mapped[str|None]=mapped_column(String(36),nullable=True)  # the ledger it was asked about; empty = personal
    question:Mapped[str]=mapped_column(Text)
    status:Mapped[str]=mapped_column(String(20),default='pending')
    plan:Mapped[dict]=mapped_column(JSONB,default=dict)
    results:Mapped[list]=mapped_column(JSONB,default=list)
    answer:Mapped[dict]=mapped_column(JSONB,default=dict)
    error:Mapped[str]=mapped_column(Text,default='')
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)
