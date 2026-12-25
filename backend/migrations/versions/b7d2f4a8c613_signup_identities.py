"""Sign-up links, and other ways to sign in besides a password.

Additive; the previous release ignores both tables. Accounts made without a password carry one that nothing matches.
"""
from alembic import op
import sqlalchemy as sa
revision='b7d2f4a8c613'
down_revision='a9e2c5b7d413'
branch_labels=None
depends_on=None

TS=sa.DateTime(timezone=True)


def upgrade():
    op.create_table('user_identities',sa.Column('id',sa.String(36),primary_key=True),sa.Column('user_id',sa.String(36),sa.ForeignKey('core.users.id',ondelete='CASCADE'),nullable=False),
        sa.Column('provider',sa.String(40),nullable=False),sa.Column('subject',sa.String(200),nullable=False),sa.Column('email',sa.String(200),nullable=False),sa.Column('email_verified',sa.Boolean(),nullable=False),
        sa.Column('created_at',TS,nullable=False),sa.Column('last_used_at',TS,nullable=True),sa.UniqueConstraint('provider','subject'),schema='core')
    op.create_index('ix_core_user_identities_user_id','user_identities',['user_id'],schema='core')
    op.create_table('signup_links',sa.Column('id',sa.String(36),primary_key=True),sa.Column('token_hash',sa.String(64),nullable=False,unique=True),sa.Column('note',sa.String(80),nullable=False),
        sa.Column('max_uses',sa.Integer(),nullable=False),sa.Column('uses',sa.Integer(),nullable=False),sa.Column('created_by',sa.String(36),nullable=False),
        sa.Column('created_at',TS,nullable=False),sa.Column('expires_at',TS,nullable=False),sa.Column('revoked_at',TS,nullable=True),schema='core')


def downgrade():
    for table in ('signup_links','user_identities'):op.drop_table(table,schema='core')
