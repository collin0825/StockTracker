"""Separate event definitions from their scheduled trigger times."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
revision='4e51c0b732d8'
down_revision='9cae5cf2541a'
branch_labels=None
depends_on=None

def upgrade():
    op.create_table('workflow_events',sa.Column('id',sa.String(36),primary_key=True),sa.Column('name',sa.String(120),nullable=False),
        sa.Column('description',sa.Text(),nullable=False),sa.Column('enabled',sa.Boolean(),nullable=False),
        sa.Column('agent_ids',postgresql.JSONB(),nullable=False),sa.Column('source_ids',postgresql.JSONB(),nullable=False),
        sa.Column('config',postgresql.JSONB(),nullable=False),sa.Column('updated_at',sa.DateTime(timezone=True),nullable=False))
    op.add_column('schedules',sa.Column('event_id',sa.String(36),nullable=True))
    op.create_foreign_key('fk_schedule_event','schedules','workflow_events',['event_id'],['id'])
    op.create_index('ix_schedules_event_id','schedules',['event_id'])

def downgrade():
    op.drop_index('ix_schedules_event_id',table_name='schedules')
    op.drop_constraint('fk_schedule_event','schedules',type_='foreignkey')
    op.drop_column('schedules','event_id')
    op.drop_table('workflow_events')
