"""`ledger` schema. Not to be confused with public.cash_ledger (paper-trading cash).

Every row belongs to one space (core/spaces.py). The database column is still called `user_id`: a
personal space has the id of its user, so existing rows, constraints and the previous release stay valid.
"""
from datetime import date,datetime
from decimal import Decimal
from pgvector.sqlalchemy import Vector
from sqlalchemy import String,Text,DateTime,Date,Numeric,Integer,Boolean,CheckConstraint,ForeignKey,UniqueConstraint,Index,text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped,mapped_column
from ...db import Base,now
from ...models import uid
from ...core.embeddings import VECTOR_DIM

SCHEMA='ledger'
OWNER='owner'  # legacy single-user marker; claimed by the first admin (core.auth.claim_legacy)


class LedgerAccount(Base):
    __tablename__='accounts'
    __table_args__={'schema':SCHEMA}
    id:Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    space_id:Mapped[str]=mapped_column('user_id',String(36),index=True)
    name:Mapped[str]=mapped_column(String(100))
    kind:Mapped[str]=mapped_column(String(20))  # bank | cash | credit_card | securities
    currency:Mapped[str]=mapped_column(String(3),default='TWD')
    opening_balance:Mapped[Decimal]=mapped_column(Numeric(14,2),default=0)
    opening_date:Mapped[date|None]=mapped_column(Date,nullable=True)
    card_aliases:Mapped[list]=mapped_column(JSONB,default=list)
    statement_day:Mapped[int|None]=mapped_column(Integer,nullable=True)
    due_day:Mapped[int|None]=mapped_column(Integer,nullable=True)
    archived:Mapped[bool]=mapped_column(Boolean,default=False)
    version:Mapped[int]=mapped_column(Integer,default=1,server_default=text('1'))  # raised by every change a person makes
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)


class AccountGrant(Base):
    """An exception to what a role allows for one account (access.py)."""
    __tablename__='account_grants'
    __table_args__={'schema':SCHEMA}
    account_id:Mapped[str]=mapped_column(ForeignKey(SCHEMA+'.accounts.id',ondelete='CASCADE'),primary_key=True)
    grantee_kind:Mapped[str]=mapped_column(String(10),primary_key=True)  # space: a personal account shown to a household | user: a member who sees less
    grantee_id:Mapped[str]=mapped_column(String(36),primary_key=True,index=True)
    level:Mapped[str]=mapped_column(String(10))  # none | balance | read
    granted_by:Mapped[str]=mapped_column(String(36))
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)


class AccountOwner(Base):
    """The part of a household account a member counts in their own net worth. Nothing by default."""
    __tablename__='account_owners'
    __table_args__={'schema':SCHEMA}
    account_id:Mapped[str]=mapped_column(ForeignKey(SCHEMA+'.accounts.id',ondelete='CASCADE'),primary_key=True)
    user_id:Mapped[str]=mapped_column(String(36),primary_key=True,index=True)
    percent:Mapped[Decimal]=mapped_column(Numeric(5,2))


class Category(Base):
    __tablename__='categories'
    __table_args__=(UniqueConstraint('user_id','name'),{'schema':SCHEMA})
    id:Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    space_id:Mapped[str]=mapped_column('user_id',String(36),index=True)
    name:Mapped[str]=mapped_column(String(60))
    parent_id:Mapped[str|None]=mapped_column(ForeignKey(SCHEMA+'.categories.id'),nullable=True)
    kind:Mapped[str]=mapped_column(String(10),default='expense')  # expense | income | transfer
    monthly_budget:Mapped[Decimal|None]=mapped_column(Numeric(14,2),nullable=True)
    description:Mapped[str]=mapped_column(Text,default='')
    sort:Mapped[int]=mapped_column(Integer,default=100)
    archived:Mapped[bool]=mapped_column(Boolean,default=False)
    version:Mapped[int]=mapped_column(Integer,default=1,server_default=text('1'))  # raised by every change a person makes


class LedgerTransaction(Base):
    __tablename__='transactions'
    __table_args__=(
        Index('ix_ledger_tx_user_time','user_id','occurred_at'),
        Index('ix_ledger_tx_dedupe','dedupe_hash','occurred_at'),
        Index('ix_ledger_tx_status','status'),
        UniqueConstraint('user_id','client_ref'),
        UniqueConstraint('user_id','invoice_key'),
        {'schema':SCHEMA})
    id:Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    space_id:Mapped[str]=mapped_column('user_id',String(36))
    account_id:Mapped[str|None]=mapped_column(ForeignKey(SCHEMA+'.accounts.id'),nullable=True,index=True)
    counter_account_id:Mapped[str|None]=mapped_column(ForeignKey(SCHEMA+'.accounts.id'),nullable=True)
    occurred_at:Mapped[datetime]=mapped_column(DateTime(timezone=True))
    amount:Mapped[Decimal]=mapped_column(Numeric(14,2))  # always positive; direction carries the sign
    direction:Mapped[str]=mapped_column(String(10),default='expense')  # expense | income | transfer
    currency:Mapped[str]=mapped_column(String(3),default='TWD')
    # TWD value of a foreign-currency row at that day's rate; NULL for TWD rows and until a rate is known.
    amount_twd:Mapped[Decimal|None]=mapped_column(Numeric(14,2),nullable=True)
    # Transfers between currencies: what arrived in counter_account, in its currency. NULL = estimated with that day's rate.
    counter_amount:Mapped[Decimal|None]=mapped_column(Numeric(14,2),nullable=True)
    merchant_raw:Mapped[str]=mapped_column(Text,default='')
    merchant_norm:Mapped[str]=mapped_column(String(200),default='',index=True)
    card_label:Mapped[str]=mapped_column(String(100),default='')
    note:Mapped[str]=mapped_column(Text,default='')
    source:Mapped[str]=mapped_column(String(20),default='manual')  # applepay | import | manual | telegram
    status:Mapped[str]=mapped_column(String(20),default='pending')  # pending | classified | needs_review
    category_id:Mapped[str|None]=mapped_column(ForeignKey(SCHEMA+'.categories.id'),nullable=True,index=True)
    ai_confidence:Mapped[Decimal|None]=mapped_column(Numeric(4,3),nullable=True)
    classify_source:Mapped[str|None]=mapped_column(String(20),nullable=True)
    classify_detail:Mapped[dict]=mapped_column(JSONB,default=dict)
    dedupe_hash:Mapped[str]=mapped_column(String(64),default='')
    client_ref:Mapped[str|None]=mapped_column(String(64),nullable=True)
    invoice_key:Mapped[str|None]=mapped_column(String(40),nullable=True)  # AB12345678@20261224: one invoice, one transaction
    is_reconciled:Mapped[bool]=mapped_column(Boolean,default=False)
    statement_line_id:Mapped[str|None]=mapped_column(String(36),nullable=True)
    raw_payload:Mapped[dict]=mapped_column(JSONB,default=dict)
    created_by:Mapped[str|None]=mapped_column(String(36),nullable=True)  # who recorded it; empty = the owner of a personal space
    paid_by:Mapped[str|None]=mapped_column(String(36),nullable=True)  # household only: who advanced the money; empty = common money
    version:Mapped[int]=mapped_column(Integer,default=1,server_default=text('1'))  # raised by every change a person makes
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)
    updated_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)


class TransactionShare(Base):
    """The part of a household transaction one member bears, in its currency. The parts add up to the amount."""
    __tablename__='transaction_shares'
    __table_args__={'schema':SCHEMA}
    transaction_id:Mapped[str]=mapped_column(ForeignKey(SCHEMA+'.transactions.id',ondelete='CASCADE'),primary_key=True)
    user_id:Mapped[str]=mapped_column(String(36),primary_key=True)
    amount:Mapped[Decimal]=mapped_column(Numeric(14,2))


class TransactionLink(Base):
    """A personal transaction that was also put into a household. Personal totals count only `own_amount`;
    it is kept here so that they need not look into the household, which the person may have left."""
    __tablename__='transaction_links'
    __table_args__={'schema':SCHEMA}
    origin_tx_id:Mapped[str]=mapped_column(ForeignKey(SCHEMA+'.transactions.id',ondelete='CASCADE'),primary_key=True)
    origin_space_id:Mapped[str]=mapped_column(String(36))
    tx_id:Mapped[str]=mapped_column(ForeignKey(SCHEMA+'.transactions.id',ondelete='CASCADE'),unique=True)
    space_id:Mapped[str]=mapped_column(String(36))
    own_amount:Mapped[Decimal]=mapped_column(Numeric(14,2))


class Settlement(Base):
    """Money one member gave another to even out. Not spending; always in TWD."""
    __tablename__='settlements'
    __table_args__=(CheckConstraint('amount > 0',name='ck_ledger_settlement_amount'),CheckConstraint('from_user <> to_user',name='ck_ledger_settlement_people'),{'schema':SCHEMA})
    id:Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    space_id:Mapped[str]=mapped_column(String(36),index=True)
    from_user:Mapped[str]=mapped_column(String(36))
    to_user:Mapped[str]=mapped_column(String(36))
    amount:Mapped[Decimal]=mapped_column(Numeric(14,2))
    settled_on:Mapped[date]=mapped_column(Date)
    note:Mapped[str]=mapped_column(Text,default='')
    created_by:Mapped[str]=mapped_column(String(36))
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)


class MerchantMemory(Base):
    __tablename__='merchant_memory'
    __table_args__=(
        UniqueConstraint('user_id','merchant_norm'),
        Index('ix_merchant_memory_embedding','embedding',postgresql_using='hnsw',postgresql_with={'m':16,'ef_construction':64},postgresql_ops={'embedding':'vector_cosine_ops'}),
        {'schema':SCHEMA})
    id:Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    space_id:Mapped[str]=mapped_column('user_id',String(36))
    merchant_norm:Mapped[str]=mapped_column(String(200))
    sample_raw:Mapped[str]=mapped_column(Text,default='')
    category_id:Mapped[str]=mapped_column(ForeignKey(SCHEMA+'.categories.id',ondelete='CASCADE'))
    embedding=mapped_column(Vector(VECTOR_DIM),nullable=True)
    embedding_model:Mapped[str|None]=mapped_column(String(80),nullable=True)
    source:Mapped[str]=mapped_column(String(20),default='user')  # user | llm
    hits:Mapped[int]=mapped_column(Integer,default=0)
    updated_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)


class InvoiceSeller(Base):
    """The name a person gave to a seller. An electronic invoice only has the tax number of the shop."""
    __tablename__='invoice_sellers'
    __table_args__={'schema':SCHEMA}
    user_id:Mapped[str]=mapped_column(String(36),primary_key=True)
    tax_id:Mapped[str]=mapped_column(String(8),primary_key=True)
    name:Mapped[str]=mapped_column(String(200))
    updated_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)


class StatementPassword(Base):
    """What opens the PDF statements of a card, encrypted. A table of its own, so that no list of accounts ever carries it."""
    __tablename__='statement_passwords'
    __table_args__={'schema':SCHEMA}
    account_id:Mapped[str]=mapped_column(ForeignKey(SCHEMA+'.accounts.id',ondelete='CASCADE'),primary_key=True)
    space_id:Mapped[str]=mapped_column('user_id',String(36))
    encrypted:Mapped[str]=mapped_column(Text)
    updated_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)


class WebhookKey(Base):
    __tablename__='webhook_keys'
    __table_args__={'schema':SCHEMA}
    id:Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    user_id:Mapped[str]=mapped_column(String(36))
    name:Mapped[str]=mapped_column(String(100))
    key_hash:Mapped[str]=mapped_column(String(64),unique=True)
    prefix:Mapped[str]=mapped_column(String(12))
    # Where its payments go; empty = the owner's personal ledger, account by card name.
    space_id:Mapped[str|None]=mapped_column(String(36),nullable=True)
    account_id:Mapped[str|None]=mapped_column(String(36),nullable=True)
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)
    last_used_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)
    revoked_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)


class StatementImport(Base):
    __tablename__='statement_imports'
    __table_args__={'schema':SCHEMA}
    id:Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    space_id:Mapped[str]=mapped_column('user_id',String(36))
    account_id:Mapped[str]=mapped_column(ForeignKey(SCHEMA+'.accounts.id'))
    filename:Mapped[str]=mapped_column(String(200),default='')
    rows:Mapped[int]=mapped_column(Integer,default=0)
    matched:Mapped[int]=mapped_column(Integer,default=0)
    created:Mapped[int]=mapped_column(Integer,default=0)
    skipped:Mapped[int]=mapped_column(Integer,default=0)
    detail:Mapped[dict]=mapped_column(JSONB,default=dict)
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)


class StatementLine(Base):
    __tablename__='statement_lines'
    __table_args__=(Index('ix_statement_lines_fingerprint','account_id','fingerprint'),{'schema':SCHEMA})
    id:Mapped[str]=mapped_column(String(36),primary_key=True,default=uid)
    import_id:Mapped[str]=mapped_column(ForeignKey(SCHEMA+'.statement_imports.id',ondelete='CASCADE'),index=True)
    account_id:Mapped[str]=mapped_column(String(36))
    fingerprint:Mapped[str]=mapped_column(String(64))
    occurred_on:Mapped[date]=mapped_column(Date)
    description:Mapped[str]=mapped_column(Text,default='')
    amount:Mapped[Decimal]=mapped_column(Numeric(14,2))
    direction:Mapped[str]=mapped_column(String(10),default='expense')
    status:Mapped[str]=mapped_column(String(20))  # matched | created | payment | already_imported
    transaction_id:Mapped[str|None]=mapped_column(String(36),nullable=True)
    match_score:Mapped[Decimal|None]=mapped_column(Numeric(4,3),nullable=True)
