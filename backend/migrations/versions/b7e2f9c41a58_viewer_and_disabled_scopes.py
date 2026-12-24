"""Modules an administrator switched off for one person (the read-only role needs no schema change).

Additive: the previous release ignores the column. It gives an unknown role no rights at all, so
after a rollback a `viewer` cannot see more than before.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
revision='b7e2f9c41a58'
down_revision='f2b8d4a6c913'
branch_labels=None
depends_on=None


def upgrade():
    op.add_column('users',sa.Column('disabled_scopes',JSONB(),nullable=False,server_default=sa.text("'[]'::jsonb")),schema='core')


def downgrade():
    op.drop_column('users','disabled_scopes',schema='core')
