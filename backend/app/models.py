from datetime import date, datetime
from decimal import Decimal
from uuid import uuid4
from sqlalchemy import String, Text, DateTime, Date, Numeric, Integer, BigInteger, Boolean, ForeignKey, UniqueConstraint, Index, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from .db import Base, now


def uid():
    return str(uuid4())


class Instrument(Base):
    __tablename__ = 'instruments'
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    code: Mapped[str] = mapped_column(String(20), index=True)
    name: Mapped[str] = mapped_column(String(120))
    market: Mapped[str] = mapped_column(String(20))
    kind: Mapped[str] = mapped_column(String(20), default='stock')
    # True while at least one user has it on their watchlist; drives shared data collection.
    watched: Mapped[bool] = mapped_column(Boolean, default=False)


class WatchItem(Base):
    """One user's watchlist entry; position is that user's display order."""
    __tablename__ = 'watchlist_items'
    user_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    instrument_id: Mapped[str] = mapped_column(ForeignKey('instruments.id', ondelete='CASCADE'), primary_key=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Strategy(Base):
    __tablename__ = 'strategies'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    # Owner (core.users.id). NULL only for rows created before accounts existed; claimed by the first admin.
    user_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(Text, default='')
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    spec: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class StrategyVersion(Base):
    __tablename__ = 'strategy_versions'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    strategy_id: Mapped[str] = mapped_column(ForeignKey('strategies.id'), index=True)
    version: Mapped[int] = mapped_column(Integer)
    snapshot: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (UniqueConstraint('strategy_id','version'),)


class ScreeningRun(Base):
    __tablename__ = 'screening_runs'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    job_id: Mapped[str] = mapped_column(String(36), unique=True)
    strategy_id: Mapped[str] = mapped_column(ForeignKey('strategies.id'), index=True)
    version: Mapped[int] = mapped_column(Integer)
    as_of: Mapped[date] = mapped_column(Date, index=True)
    snapshot: Mapped[dict] = mapped_column(JSONB)
    result: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class StrategySignal(Base):
    __tablename__ = 'strategy_signals'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    strategy_id: Mapped[str] = mapped_column(ForeignKey('strategies.id'), index=True)
    version: Mapped[int] = mapped_column(Integer)
    instrument_id: Mapped[str] = mapped_column(String(40), index=True)
    signal_date: Mapped[date] = mapped_column(Date, index=True)
    snapshot: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (UniqueConstraint('strategy_id','version','instrument_id','signal_date'),)


class SignalOutcome(Base):
    __tablename__ = 'signal_outcomes'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    signal_id: Mapped[str] = mapped_column(ForeignKey('strategy_signals.id',ondelete='CASCADE'), index=True)
    horizon: Mapped[int] = mapped_column(Integer)
    engine_version: Mapped[str] = mapped_column(String(40), default='signal-next-open-1')
    status: Mapped[str] = mapped_column(String(20), default='pending')
    result: Mapped[dict] = mapped_column(JSONB, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (UniqueConstraint('signal_id','horizon','engine_version'),)


class StrategyDraft(Base):
    __tablename__ = 'strategy_drafts'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    # Owner (core.users.id). NULL only for rows created before accounts existed; claimed by the first admin.
    user_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    prompt: Mapped[str] = mapped_column(Text)
    result: Mapped[dict] = mapped_column(JSONB)
    provider_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Bar(Base):
    __tablename__ = 'daily_bar_versions'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    instrument_id: Mapped[str] = mapped_column(ForeignKey('instruments.id'), index=True)
    date: Mapped[date] = mapped_column(Date, index=True)
    open: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    high: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    low: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    close: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    volume: Mapped[int] = mapped_column(BigInteger)
    source: Mapped[str] = mapped_column(String(60))
    digest: Mapped[str] = mapped_column(String(64))
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (UniqueConstraint('instrument_id', 'date', 'source', 'digest'), Index('ix_bars_lookup', 'instrument_id', 'date', 'ingested_at'))


class Fact(Base):
    __tablename__ = 'fact_versions'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    instrument_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    dataset: Mapped[str] = mapped_column(String(80), index=True)
    source: Mapped[str] = mapped_column(String(60))
    digest: Mapped[str] = mapped_column(String(64), unique=True)
    payload: Mapped[dict] = mapped_column(JSONB)
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Event(Base):
    __tablename__ = 'events'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    source: Mapped[str] = mapped_column(String(60), index=True)
    external_key: Mapped[str] = mapped_column(String(64), unique=True)
    title: Mapped[str] = mapped_column(Text)
    summary: Mapped[str] = mapped_column(Text, default='')
    url: Mapped[str] = mapped_column(Text, default='')
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    tags: Mapped[list] = mapped_column(JSONB, default=list)


class TradingDay(Base):
    __tablename__ = 'trading_days'
    date: Mapped[date] = mapped_column(Date, primary_key=True)
    is_open: Mapped[bool] = mapped_column(Boolean)
    note: Mapped[str] = mapped_column(Text, default='')
    source: Mapped[str] = mapped_column(String(60), default='manual')


class Source(Base):
    __tablename__ = 'data_sources'
    id: Mapped[str] = mapped_column(String(60), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    group: Mapped[str] = mapped_column(String(30))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    access: Mapped[str] = mapped_column(String(30), default='api')
    cost_tier: Mapped[str] = mapped_column(String(30), default='free')
    key_ref: Mapped[str] = mapped_column(String(80), default='')
    url: Mapped[str] = mapped_column(Text)
    license_url: Mapped[str] = mapped_column(Text, default='')
    status: Mapped[str] = mapped_column(String(30), default='never')
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str] = mapped_column(Text, default='')
    rows: Mapped[int] = mapped_column(Integer, default=0)
    config: Mapped[dict] = mapped_column(JSONB, default=dict)


class Agent(Base):
    __tablename__ = 'agents'
    id: Mapped[str] = mapped_column(String(10), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    llm_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    provider_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    config: Mapped[dict] = mapped_column(JSONB, default=dict)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_status: Mapped[str] = mapped_column(String(30), default='never')


class Provider(Base):
    __tablename__ = 'llm_providers'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    name: Mapped[str] = mapped_column(String(100))
    kind: Mapped[str] = mapped_column(String(20))
    base_url: Mapped[str] = mapped_column(Text)
    model: Mapped[str] = mapped_column(String(150), default='')
    key_ref: Mapped[str] = mapped_column(String(100), default='')
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    thinking: Mapped[bool] = mapped_column(Boolean,default=False)
    context_tokens: Mapped[int] = mapped_column(Integer,default=8192)
    is_free: Mapped[bool] = mapped_column(Boolean, default=False)
    input_price: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=0)
    output_price: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=0)
    max_input_tokens: Mapped[int] = mapped_column(Integer, default=6000)
    max_output_tokens: Mapped[int] = mapped_column(Integer, default=1500)
    daily_calls: Mapped[int] = mapped_column(Integer, default=6)
    timeout_seconds: Mapped[int] = mapped_column(Integer, default=60)


class Budget(Base):
    __tablename__ = 'budgets'
    id: Mapped[str] = mapped_column(String(30), primary_key=True, default='global')
    daily_limit: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=0)
    monthly_limit: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=0)


class Usage(Base):
    __tablename__ = 'llm_usage'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    provider_id: Mapped[str] = mapped_column(String(36))
    agent_id: Mapped[str] = mapped_column(String(10))
    # Who asked; NULL for scheduled system work (core/quota.py).
    user_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    model: Mapped[str] = mapped_column(String(150))
    status: Mapped[str] = mapped_column(String(30), default='reserved')
    reserved_cost: Mapped[Decimal] = mapped_column(Numeric(14, 8), default=0)
    actual_cost: Mapped[Decimal | None] = mapped_column(Numeric(14, 8), nullable=True)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    detail: Mapped[dict] = mapped_column(JSONB, default=dict)


class Job(Base):
    __tablename__ = 'jobs'
    # All jobs of one run of a flow, without reading the whole table.
    __table_args__ = (Index('ix_jobs_run', text("(payload ->> 'run_id'::text)"), postgresql_where=text("(payload ->> 'run_id'::text) IS NOT NULL")),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    kind: Mapped[str] = mapped_column(String(40), index=True)
    queue: Mapped[str] = mapped_column(String(30), index=True)
    status: Mapped[str] = mapped_column(String(30), default='pending', index=True)
    payload: Mapped[dict] = mapped_column(JSONB, default=dict)
    result: Mapped[dict] = mapped_column(JSONB, default=dict)
    error: Mapped[str] = mapped_column(Text, default='')
    dedup_key: Mapped[str | None] = mapped_column(String(200), unique=True, nullable=True)
    priority: Mapped[int] = mapped_column(Integer, default=50)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=2)
    scheduled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Backtest(Base):
    __tablename__ = 'backtests'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    # Owner (core.users.id). NULL only for rows created before accounts existed; claimed by the first admin.
    user_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    job_id: Mapped[str] = mapped_column(String(36), unique=True)
    instrument_id: Mapped[str] = mapped_column(String(40))
    params: Mapped[dict] = mapped_column(JSONB)
    result: Mapped[dict] = mapped_column(JSONB)
    data_snapshot: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class PaperAccount(Base):
    __tablename__ = 'paper_accounts'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    # Owner (core.users.id). NULL only for rows created before accounts existed; claimed by the first admin.
    user_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(100))
    initial_cash: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    cash: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class PaperOrder(Base):
    __tablename__ = 'paper_orders'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    account_id: Mapped[str] = mapped_column(ForeignKey('paper_accounts.id'), index=True)
    instrument_id: Mapped[str] = mapped_column(ForeignKey('instruments.id'))
    side: Mapped[str] = mapped_column(String(10))
    quantity: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(30), default='pending')
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    filled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fill_price: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    fees: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=0)
    reason: Mapped[str] = mapped_column(Text, default='')


class Position(Base):
    __tablename__ = 'positions'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    account_id: Mapped[str] = mapped_column(ForeignKey('paper_accounts.id'))
    instrument_id: Mapped[str] = mapped_column(ForeignKey('instruments.id'))
    quantity: Mapped[int] = mapped_column(Integer, default=0)
    cost: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=0)
    __table_args__ = (UniqueConstraint('account_id', 'instrument_id'),)


class CashEntry(Base):
    __tablename__ = 'cash_ledger'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    account_id: Mapped[str] = mapped_column(ForeignKey('paper_accounts.id'))
    order_id: Mapped[str | None] = mapped_column(String(36), nullable=True, unique=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 4))
    kind: Mapped[str] = mapped_column(String(30))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class AlertRule(Base):
    __tablename__ = 'alert_rules'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    # Owner (core.users.id). NULL only for rows created before accounts existed; claimed by the first admin.
    user_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    instrument_id: Mapped[str] = mapped_column(ForeignKey('instruments.id'))
    direction: Mapped[str] = mapped_column(String(10))
    price: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    cooldown_minutes: Mapped[int] = mapped_column(Integer, default=30)
    last_trigger_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_condition: Mapped[bool] = mapped_column(Boolean, default=False)


class Alert(Base):
    __tablename__ = 'alerts'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    rule_id: Mapped[str] = mapped_column(String(36))
    instrument_id: Mapped[str] = mapped_column(String(40))
    payload: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Report(Base):
    __tablename__ = 'reports'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    # Whose watchlist and strategies the report contains; only that person may read it. NULL = the system owner.
    user_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(30), default='rules_only')
    cutoff: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    content: Mapped[str] = mapped_column(Text)
    evidence: Mapped[dict] = mapped_column(JSONB, default=dict)
    llm_result: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class StepResult(Base):
    """What one step of a run hands over to the next. `output`: the shape all steps share (step_output.py). `evidence`: the
    originals its findings rest on, so that later steps can point at them as well. `round`: always 1 so far; a role that is
    asked back would answer in a second one."""
    __tablename__ = 'run_step_results'
    __table_args__ = (UniqueConstraint('run_id','step','round'),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    run_id: Mapped[str] = mapped_column(String(36))
    step: Mapped[str] = mapped_column(String(60))
    round: Mapped[int] = mapped_column(Integer, default=1)
    name: Mapped[str] = mapped_column(String(100), default='')
    agent: Mapped[str] = mapped_column(String(40), default='')
    job_id: Mapped[str] = mapped_column(String(36), default='')
    # Whose watchlist and strategies it is about; NULL when it only rests on public data.
    user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    status: Mapped[str] = mapped_column(String(20))
    output: Mapped[dict] = mapped_column(JSONB, default=dict)
    evidence: Mapped[list] = mapped_column(JSONB, default=list)
    why: Mapped[str] = mapped_column(Text, default='')
    # Every time a model was asked: with thinking or not, how it went, how long it took.
    attempts: Mapped[list] = mapped_column(JSONB, default=list)
    seconds: Mapped[Decimal] = mapped_column(Numeric(10, 1), default=0)
    provider_id: Mapped[str] = mapped_column(String(36), default='')
    model: Mapped[str] = mapped_column(String(150), default='')
    prompt: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)


class Outbox(Base):
    __tablename__ = 'notification_outbox'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    report_id: Mapped[str] = mapped_column(String(100), unique=True)
    # Whose Telegram bot delivers it. NULL = the system owner.
    user_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(30), default='pending')
    parts: Mapped[list] = mapped_column(JSONB)
    message_ids: Mapped[list] = mapped_column(JSONB, default=list)
    error: Mapped[str] = mapped_column(Text, default='')
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Note(Base):
    __tablename__ = 'research_notes'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    # Owner (core.users.id). NULL only for rows created before accounts existed; claimed by the first admin.
    user_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    instrument_id: Mapped[str] = mapped_column(String(40), index=True)
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class WorkflowEvent(Base):
    __tablename__ = 'workflow_events'
    id: Mapped[str] = mapped_column(String(36),primary_key=True,default=uid)
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text,default='')
    enabled: Mapped[bool] = mapped_column(Boolean,default=True)
    agent_ids: Mapped[list] = mapped_column(JSONB,default=list)
    source_ids: Mapped[list] = mapped_column(JSONB,default=list)
    config: Mapped[dict] = mapped_column(JSONB,default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)


class Schedule(Base):
    __tablename__ = 'schedules'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    name: Mapped[str] = mapped_column(String(100))
    event_id: Mapped[str | None] = mapped_column(ForeignKey('workflow_events.id'),nullable=True,index=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    time: Mapped[str] = mapped_column(String(5))
    timezone: Mapped[str] = mapped_column(String(60), default='Asia/Taipei')
    weekdays: Mapped[list] = mapped_column(JSONB, default=lambda:[0,1,2,3,4,5,6])
    trading_days_only: Mapped[bool] = mapped_column(Boolean, default=False)
    action: Mapped[str] = mapped_column(String(30))
    source_ids: Mapped[list] = mapped_column(JSONB, default=list)
    cutoff_time: Mapped[str] = mapped_column(String(5), default='08:20')
    deadline_time: Mapped[str] = mapped_column(String(5), default='08:50')
    config: Mapped[dict] = mapped_column(JSONB, default=dict)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AppSetting(Base):
    __tablename__ = 'app_settings'
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[dict] = mapped_column(JSONB)


class MarketQuote(Base):
    __tablename__ = 'market_quotes'
    instrument_id: Mapped[str] = mapped_column(ForeignKey('instruments.id'), primary_key=True)
    payload: Mapped[dict] = mapped_column(JSONB)
    event_time: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


# Module models register on the same metadata (Alembic, tests and create_all see them).
from .modules.ledger import models as _ledger_models  # noqa: E402,F401
from .modules.reminders import models as _reminder_models  # noqa: E402,F401
from .modules.wealth import models as _wealth_models  # noqa: E402,F401
from .modules.market import models as _market_models  # noqa: E402,F401
from .modules.flows import models as _flow_models  # noqa: E402,F401
from .modules.prompts import models as _prompt_models  # noqa: E402,F401
from .modules.compose import models as _compose_models  # noqa: E402,F401
from .core import models as _core_models  # noqa: E402,F401
