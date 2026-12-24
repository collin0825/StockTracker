"""Access-token scopes, per-person AI limits and exchange rates.

Only additive: every new column is nullable or has a server default, so the previous
release keeps working against this schema and a deploy can be rolled back without
touching the database (docs/deploy.md).

Tokens created before scopes existed get read-only access instead of silently keeping
everything their owner can do; recreate one that has to write.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
revision='e5b1c7d9a2f4'
down_revision='c3e8f1a2d4b6'
branch_labels=None
depends_on=None


def upgrade():
    op.add_column('api_tokens',sa.Column('scopes',JSONB(),nullable=False,server_default=sa.text("'[]'::jsonb")),schema='core')
    op.execute("""UPDATE core.api_tokens SET scopes='["research:read","ledger:read","wealth:read"]'::jsonb""")
    op.add_column('users',sa.Column('ai_daily_calls',sa.Integer(),nullable=True),schema='core')
    op.add_column('users',sa.Column('ai_monthly_usd',sa.Numeric(10,2),nullable=True),schema='core')
    op.add_column('llm_usage',sa.Column('user_id',sa.String(36),nullable=True))
    op.create_index('ix_llm_usage_user_id','llm_usage',['user_id'])
    op.add_column('transactions',sa.Column('amount_twd',sa.Numeric(14,2),nullable=True),schema='ledger')
    op.create_table('fx_rates',sa.Column('currency',sa.String(3),primary_key=True),sa.Column('day',sa.Date(),primary_key=True),
        sa.Column('rate',sa.Numeric(18,8),nullable=False),sa.Column('source',sa.String(40),nullable=False),sa.Column('fetched_at',sa.DateTime(timezone=True),nullable=False),schema='wealth')


def downgrade():
    op.drop_table('fx_rates',schema='wealth')
    op.drop_column('transactions','amount_twd',schema='ledger')
    op.drop_index('ix_llm_usage_user_id',table_name='llm_usage')
    op.drop_column('llm_usage','user_id')
    op.drop_column('users','ai_monthly_usd',schema='core')
    op.drop_column('users','ai_daily_calls',schema='core')
    op.drop_column('api_tokens','scopes',schema='core')
