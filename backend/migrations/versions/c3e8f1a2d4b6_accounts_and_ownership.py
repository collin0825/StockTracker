"""Login accounts (schema core) and per-user ownership of watchlists, strategies and research data.

Existing rows keep user_id NULL (market) or 'owner' (ledger/wealth) until the first admin
is created; core.auth.claim_legacy then assigns them to that admin.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
revision='c3e8f1a2d4b6'
down_revision='a7d4c2e9b1f3'
branch_labels=None
depends_on=None

C='core'
OWNED=('strategies','strategy_drafts','backtests','paper_accounts','alert_rules','research_notes')


def ts(name,nullable=False):return sa.Column(name,sa.DateTime(timezone=True),nullable=nullable)
def s(name,n=36,nullable=False,**kw):return sa.Column(name,sa.String(n),nullable=nullable,**kw)


def upgrade():
    op.execute('CREATE SCHEMA IF NOT EXISTS core')
    op.create_table('users',s('id',primary_key=True),s('username',40),s('display_name',80),s('role',20),s('password_hash',200),
        sa.Column('active',sa.Boolean(),nullable=False),sa.Column('must_change_password',sa.Boolean(),nullable=False),sa.Column('failed_attempts',sa.Integer(),nullable=False),
        ts('locked_until',True),ts('password_changed_at'),ts('last_login_at',True),ts('created_at'),ts('updated_at'),sa.UniqueConstraint('username'),schema=C)
    op.create_table('sessions',s('id',primary_key=True),sa.Column('user_id',sa.String(36),sa.ForeignKey('core.users.id',ondelete='CASCADE'),nullable=False),s('token_hash',64),
        sa.Column('remember',sa.Boolean(),nullable=False),s('ip',64),s('user_agent',300),ts('created_at'),ts('last_seen_at'),ts('expires_at'),ts('revoked_at',True),sa.UniqueConstraint('token_hash'),schema=C)
    op.create_index('ix_core_sessions_user_id','sessions',['user_id'],schema=C)
    op.create_table('api_tokens',s('id',primary_key=True),sa.Column('user_id',sa.String(36),sa.ForeignKey('core.users.id',ondelete='CASCADE'),nullable=False),s('name',100),s('token_hash',64),s('prefix',16),
        ts('created_at'),ts('last_used_at',True),ts('expires_at',True),ts('revoked_at',True),sa.UniqueConstraint('token_hash'),schema=C)
    op.create_index('ix_core_api_tokens_user_id','api_tokens',['user_id'],schema=C)
    op.create_table('login_events',s('id',primary_key=True),s('user_id',nullable=True),s('username',40),s('event',30),sa.Column('success',sa.Boolean(),nullable=False),
        sa.Column('reason',sa.Text(),nullable=False),s('ip',64),s('user_agent',300),sa.Column('detail',JSONB(),nullable=False),ts('created_at'),schema=C)
    op.create_index('ix_core_login_events_user_id','login_events',['user_id'],schema=C)
    op.create_index('ix_core_login_events_created_at','login_events',['created_at'],schema=C)
    op.create_index('ix_core_login_events_ip_time','login_events',['ip','created_at'],schema=C)
    op.create_table('watchlist_items',s('user_id',primary_key=True),sa.Column('instrument_id',sa.String(40),sa.ForeignKey('instruments.id',ondelete='CASCADE'),primary_key=True),
        sa.Column('position',sa.Integer(),nullable=False),ts('created_at'))
    for table in OWNED:
        op.add_column(table,s('user_id',nullable=True))
        op.create_index(f'ix_{table}_user_id',table,['user_id'])


def downgrade():
    for table in OWNED:
        op.drop_index(f'ix_{table}_user_id',table_name=table)
        op.drop_column(table,'user_id')
    op.drop_table('watchlist_items')
    for table in ('login_events','api_tokens','sessions','users'):op.drop_table(table,schema=C)
    op.execute('DROP SCHEMA IF EXISTS core')
