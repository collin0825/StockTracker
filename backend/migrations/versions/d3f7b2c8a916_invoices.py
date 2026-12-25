"""One transaction for one electronic invoice, and the names people gave to sellers.

Additive; the previous release ignores the column and the table.
"""
from alembic import op
import sqlalchemy as sa
revision='d3f7b2c8a916'
down_revision='c5e9a1b7d324'
branch_labels=None
depends_on=None


def upgrade():
    op.add_column('transactions',sa.Column('invoice_key',sa.String(40),nullable=True),schema='ledger')
    op.create_unique_constraint('transactions_user_id_invoice_key_key','transactions',['user_id','invoice_key'],schema='ledger')
    op.create_table('invoice_sellers',sa.Column('user_id',sa.String(36),primary_key=True),sa.Column('tax_id',sa.String(8),primary_key=True),
        sa.Column('name',sa.String(200),nullable=False),sa.Column('updated_at',sa.DateTime(timezone=True),nullable=False),schema='ledger')


def downgrade():
    op.drop_table('invoice_sellers',schema='ledger');op.drop_constraint('transactions_user_id_invoice_key_key','transactions',schema='ledger');op.drop_column('transactions','invoice_key',schema='ledger')
