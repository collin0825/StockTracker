"""Household spaces: invitations, activity, account sharing, and who recorded what.

Additive. The previous release writes ledger rows without the new columns: `version` has a default in
the database and `created_by` may be empty (it means the owner of a personal space).
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import ARRAY
revision='e84a5d20b9c3'
down_revision='d1c6a83f5e27'
branch_labels=None
depends_on=None

TS=sa.DateTime(timezone=True)


def upgrade():
    op.create_table('space_invites',sa.Column('id',sa.String(36),primary_key=True),sa.Column('space_id',sa.String(36),sa.ForeignKey('core.spaces.id',ondelete='CASCADE'),nullable=False),
        sa.Column('role',sa.String(20),nullable=False),sa.Column('token_hash',sa.String(64),nullable=False,unique=True),sa.Column('invited_by',sa.String(36),nullable=False),
        sa.Column('created_at',TS,nullable=False),sa.Column('expires_at',TS,nullable=False),sa.Column('used_by',sa.String(36),nullable=True),sa.Column('used_at',TS,nullable=True),sa.Column('revoked_at',TS,nullable=True),schema='core')
    op.create_index('ix_core_space_invites_space_id','space_invites',['space_id'],schema='core')
    op.create_table('space_events',sa.Column('id',sa.String(36),primary_key=True),sa.Column('space_id',sa.String(36),sa.ForeignKey('core.spaces.id',ondelete='CASCADE'),nullable=False),
        sa.Column('actor_id',sa.String(36),nullable=True),sa.Column('action',sa.String(40),nullable=False),sa.Column('target',sa.String(36),nullable=False),sa.Column('account_ids',ARRAY(sa.String(36)),nullable=False,server_default='{}'),
        sa.Column('summary',sa.Text(),nullable=False),sa.Column('at',TS,nullable=False),schema='core')
    op.create_index('ix_core_space_events_space_time','space_events',['space_id','at'],schema='core')
    op.create_table('account_grants',sa.Column('account_id',sa.String(36),sa.ForeignKey('ledger.accounts.id',ondelete='CASCADE'),primary_key=True),sa.Column('grantee_kind',sa.String(10),primary_key=True),
        sa.Column('grantee_id',sa.String(36),primary_key=True),sa.Column('level',sa.String(10),nullable=False),sa.Column('granted_by',sa.String(36),nullable=False),sa.Column('created_at',TS,nullable=False),schema='ledger')
    op.create_index('ix_ledger_account_grants_grantee_id','account_grants',['grantee_id'],schema='ledger')
    op.create_table('account_owners',sa.Column('account_id',sa.String(36),sa.ForeignKey('ledger.accounts.id',ondelete='CASCADE'),primary_key=True),sa.Column('user_id',sa.String(36),primary_key=True),
        sa.Column('percent',sa.Numeric(5,2),nullable=False),schema='ledger')
    op.create_index('ix_ledger_account_owners_user_id','account_owners',['user_id'],schema='ledger')
    for table in ('accounts','categories','transactions'):op.add_column(table,sa.Column('version',sa.Integer(),nullable=False,server_default=sa.text('1')),schema='ledger')
    op.add_column('transactions',sa.Column('created_by',sa.String(36),nullable=True),schema='ledger')
    for name in ('space_id','account_id'):op.add_column('webhook_keys',sa.Column(name,sa.String(36),nullable=True),schema='ledger')
    op.add_column('advisor_questions',sa.Column('space_id',sa.String(36),nullable=True),schema='wealth')


def downgrade():
    op.drop_column('advisor_questions','space_id',schema='wealth')
    for name in ('account_id','space_id'):op.drop_column('webhook_keys',name,schema='ledger')
    op.drop_column('transactions','created_by',schema='ledger')
    for table in ('transactions','categories','accounts'):op.drop_column(table,'version',schema='ledger')
    op.drop_table('account_owners',schema='ledger');op.drop_table('account_grants',schema='ledger')
    op.drop_table('space_events',schema='core');op.drop_table('space_invites',schema='core')
