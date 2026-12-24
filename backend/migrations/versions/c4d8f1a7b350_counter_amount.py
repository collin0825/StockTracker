"""What really arrived in the other account of a transfer between currencies.

Additive; the previous release ignores it and estimates the amount as before.
"""
from alembic import op
import sqlalchemy as sa
revision='c4d8f1a7b350'
down_revision='f3c7a1e6d284'
branch_labels=None
depends_on=None


def upgrade():op.add_column('transactions',sa.Column('counter_amount',sa.Numeric(14,2),nullable=True),schema='ledger')


def downgrade():op.drop_column('transactions','counter_amount',schema='ledger')
