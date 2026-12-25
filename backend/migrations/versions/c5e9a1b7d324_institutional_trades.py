"""Institutional net buying of every stock and day, in small rows of their own.

Additive; the previous release ignores the table.
"""
from alembic import op
import sqlalchemy as sa
revision='c5e9a1b7d324'
down_revision='b7d2f4a8c613'
branch_labels=None
depends_on=None


def upgrade():
    op.create_table('institutional_trades',sa.Column('instrument_id',sa.String(40),primary_key=True),sa.Column('date',sa.Date(),primary_key=True),
        *(sa.Column(name,sa.BigInteger(),nullable=False) for name in ('foreign_net','trust_net','dealer_net','total_net')),
        sa.Column('source',sa.String(60),nullable=False),sa.Column('ingested_at',sa.DateTime(timezone=True),nullable=False))
    op.create_index('ix_institutional_trades_date','institutional_trades',['date'])


def downgrade():op.drop_table('institutional_trades')
