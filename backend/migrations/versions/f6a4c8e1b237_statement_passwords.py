"""The password of the PDF statements of a card, encrypted.

Additive; the previous release ignores the table.
"""
from alembic import op
import sqlalchemy as sa
revision='f6a4c8e1b237'
down_revision='d3f7b2c8a916'
branch_labels=None
depends_on=None


def upgrade():
    op.create_table('statement_passwords',sa.Column('account_id',sa.String(36),sa.ForeignKey('ledger.accounts.id',ondelete='CASCADE'),primary_key=True),sa.Column('user_id',sa.String(36),nullable=False),
        sa.Column('encrypted',sa.Text(),nullable=False),sa.Column('updated_at',sa.DateTime(timezone=True),nullable=False),schema='ledger')


def downgrade():
    op.drop_table('statement_passwords',schema='ledger')
