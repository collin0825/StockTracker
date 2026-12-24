"""Splitting household transactions: who paid, who bears which part, settlements, and shared copies.

Additive; the previous release ignores all of it.
"""
from alembic import op
import sqlalchemy as sa
revision='f3c7a1e6d284'
down_revision='e84a5d20b9c3'
branch_labels=None
depends_on=None

TS=sa.DateTime(timezone=True)


def tx(name,**more):return sa.Column(name,sa.String(36),sa.ForeignKey('ledger.transactions.id',ondelete='CASCADE'),nullable=False,**more)


def upgrade():
    op.add_column('transactions',sa.Column('paid_by',sa.String(36),nullable=True),schema='ledger')
    op.create_table('transaction_shares',tx('transaction_id',primary_key=True),sa.Column('user_id',sa.String(36),primary_key=True),sa.Column('amount',sa.Numeric(14,2),nullable=False),schema='ledger')
    op.create_table('transaction_links',tx('origin_tx_id',primary_key=True),sa.Column('origin_space_id',sa.String(36),nullable=False),tx('tx_id',unique=True),sa.Column('space_id',sa.String(36),nullable=False),
        sa.Column('own_amount',sa.Numeric(14,2),nullable=False),schema='ledger')
    op.create_table('settlements',sa.Column('id',sa.String(36),primary_key=True),sa.Column('space_id',sa.String(36),nullable=False),sa.Column('from_user',sa.String(36),nullable=False),sa.Column('to_user',sa.String(36),nullable=False),
        sa.Column('amount',sa.Numeric(14,2),nullable=False),sa.Column('settled_on',sa.Date(),nullable=False),sa.Column('note',sa.Text(),nullable=False),sa.Column('created_by',sa.String(36),nullable=False),sa.Column('created_at',TS,nullable=False),
        sa.CheckConstraint('amount > 0',name='ck_ledger_settlement_amount'),sa.CheckConstraint('from_user <> to_user',name='ck_ledger_settlement_people'),schema='ledger')
    op.create_index('ix_ledger_settlements_space_id','settlements',['space_id'],schema='ledger')


def downgrade():
    for table in ('settlements','transaction_links','transaction_shares'):op.drop_table(table,schema='ledger')
    op.drop_column('transactions','paid_by',schema='ledger')
