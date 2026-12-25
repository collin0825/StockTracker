"""Reminders of one person, and what happened in each period.

Additive; the previous release ignores both tables.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
revision='a9e2c5b7d413'
down_revision='c4d8f1a7b350'
branch_labels=None
depends_on=None

TS=sa.DateTime(timezone=True)


def upgrade():
    op.create_table('reminders',sa.Column('id',sa.String(36),primary_key=True),sa.Column('user_id',sa.String(36),nullable=False),sa.Column('name',sa.String(100),nullable=False),sa.Column('kind',sa.String(10),nullable=False),
        sa.Column('account_id',sa.String(36),sa.ForeignKey('ledger.accounts.id',ondelete='SET NULL'),nullable=True),sa.Column('amount',sa.Numeric(14,2),nullable=True),sa.Column('currency',sa.String(3),nullable=False),
        sa.Column('due_on',sa.Date(),nullable=True),sa.Column('cycle_on',sa.Date(),nullable=True),sa.Column('anchor_day',sa.Integer(),nullable=True),sa.Column('repeat',sa.String(10),nullable=False),sa.Column('remind_at',sa.String(5),nullable=False),
        sa.Column('days_before',JSONB(),nullable=False),sa.Column('snoozed_to',sa.Date(),nullable=True),sa.Column('next_at',TS,nullable=True),sa.Column('status',sa.String(10),nullable=False),sa.Column('source',sa.String(10),nullable=False),
        sa.Column('follows_card',sa.Boolean(),nullable=False,server_default=sa.text('false')),sa.Column('client_ref',sa.String(80),nullable=True),sa.Column('detail',JSONB(),nullable=False),sa.Column('created_at',TS,nullable=False),sa.Column('updated_at',TS,nullable=False),
        sa.UniqueConstraint('user_id','client_ref'),sa.CheckConstraint("status='draft' OR due_on IS NOT NULL",name='ck_ledger_reminder_due'),schema='ledger')
    op.create_index('ix_ledger_reminders_user_id','reminders',['user_id'],schema='ledger')
    op.create_index('ix_ledger_reminders_next','reminders',['next_at'],schema='ledger',postgresql_where=sa.text("status='active'"))
    op.create_index('uq_ledger_reminders_card','reminders',['account_id'],unique=True,schema='ledger',postgresql_where=sa.text('follows_card'))
    op.create_table('reminder_events',sa.Column('reminder_id',sa.String(36),sa.ForeignKey('ledger.reminders.id',ondelete='CASCADE'),primary_key=True),sa.Column('due_on',sa.Date(),primary_key=True),sa.Column('step',sa.String(20),primary_key=True),
        sa.Column('result',sa.String(10),nullable=False),sa.Column('amount',sa.Numeric(14,2),nullable=True),sa.Column('transaction_id',sa.String(36),nullable=True),sa.Column('detail',JSONB(),nullable=False),sa.Column('note',sa.Text(),nullable=False),sa.Column('at',TS,nullable=False),schema='ledger')


def downgrade():
    for table in ('reminder_events','reminders'):op.drop_table(table,schema='ledger')
