"""Expose local thinking and context controls."""
from alembic import op
import sqlalchemy as sa
revision='65d83ec10aa7'
down_revision='4e51c0b732d8'
branch_labels=None
depends_on=None
def upgrade():
    op.add_column('llm_providers',sa.Column('thinking',sa.Boolean(),server_default=sa.false(),nullable=False))
    op.add_column('llm_providers',sa.Column('context_tokens',sa.Integer(),server_default='8192',nullable=False))
def downgrade():
    op.drop_column('llm_providers','context_tokens')
    op.drop_column('llm_providers','thinking')
