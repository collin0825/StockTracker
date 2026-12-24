"""Spaces and their members: a personal space for every account.

Additive, and no ledger row moves: a personal space has the id of its user, which is what the
`user_id` column of the ledger and wealth tables already holds. The previous release ignores the new
tables and keeps showing each person their own rows; accounts it creates get their space when this
release starts again (core/spaces.py ensure_personal).
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
revision='d1c6a83f5e27'
down_revision='b7e2f9c41a58'
branch_labels=None
depends_on=None

TS=sa.DateTime(timezone=True)


def upgrade():
    op.create_table('spaces',sa.Column('id',sa.String(36),primary_key=True),sa.Column('kind',sa.String(20),nullable=False),sa.Column('name',sa.String(80),nullable=False),
        sa.Column('created_by',sa.String(36),nullable=True),sa.Column('version',sa.Integer(),nullable=False),sa.Column('created_at',TS,nullable=False),sa.Column('archived_at',TS,nullable=True),schema='core')
    op.create_table('space_members',sa.Column('space_id',sa.String(36),sa.ForeignKey('core.spaces.id',ondelete='CASCADE'),primary_key=True),sa.Column('user_id',sa.String(36),primary_key=True),
        sa.Column('role',sa.String(20),nullable=False),sa.Column('display_name',sa.String(80),nullable=False),sa.Column('joined_at',TS,nullable=False),sa.Column('left_at',TS,nullable=True),schema='core')
    op.create_index('ix_core_space_members_user_id','space_members',['user_id'],schema='core')
    op.add_column('api_tokens',sa.Column('space_ids',JSONB(),nullable=False,server_default=sa.text("'[]'::jsonb")),schema='core')
    op.execute("INSERT INTO core.spaces(id,kind,name,created_by,version,created_at) SELECT id,'personal','個人',id,1,created_at FROM core.users")
    op.execute("INSERT INTO core.space_members(space_id,user_id,role,display_name,joined_at) SELECT id,id,'owner',COALESCE(NULLIF(display_name,''),username),created_at FROM core.users")


def downgrade():
    op.drop_column('api_tokens','space_ids',schema='core')
    op.drop_table('space_members',schema='core')
    op.drop_table('spaces',schema='core')
