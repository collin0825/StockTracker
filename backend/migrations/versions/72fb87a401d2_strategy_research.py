"""Versioned strategies, reproducible screens and forward signal outcomes."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
revision='72fb87a401d2'
down_revision='65d83ec10aa7'
branch_labels=None
depends_on=None

def upgrade():
    op.create_table('strategies',sa.Column('id',sa.String(36),primary_key=True),sa.Column('name',sa.String(100),nullable=False),sa.Column('description',sa.Text(),nullable=False),sa.Column('enabled',sa.Boolean(),nullable=False),sa.Column('version',sa.Integer(),nullable=False),sa.Column('spec',JSONB(),nullable=False),sa.Column('created_at',sa.DateTime(timezone=True),nullable=False),sa.Column('updated_at',sa.DateTime(timezone=True),nullable=False))
    op.create_table('strategy_versions',sa.Column('id',sa.String(36),primary_key=True),sa.Column('strategy_id',sa.String(36),sa.ForeignKey('strategies.id'),nullable=False),sa.Column('version',sa.Integer(),nullable=False),sa.Column('snapshot',JSONB(),nullable=False),sa.Column('created_at',sa.DateTime(timezone=True),nullable=False),sa.UniqueConstraint('strategy_id','version'))
    op.create_index('ix_strategy_versions_strategy_id','strategy_versions',['strategy_id'])
    op.create_table('screening_runs',sa.Column('id',sa.String(36),primary_key=True),sa.Column('job_id',sa.String(36),unique=True,nullable=False),sa.Column('strategy_id',sa.String(36),sa.ForeignKey('strategies.id'),nullable=False),sa.Column('version',sa.Integer(),nullable=False),sa.Column('as_of',sa.Date(),nullable=False),sa.Column('snapshot',JSONB(),nullable=False),sa.Column('result',JSONB(),nullable=False),sa.Column('created_at',sa.DateTime(timezone=True),nullable=False))
    op.create_index('ix_screening_runs_strategy_id','screening_runs',['strategy_id']);op.create_index('ix_screening_runs_as_of','screening_runs',['as_of'])
    op.create_table('strategy_signals',sa.Column('id',sa.String(36),primary_key=True),sa.Column('strategy_id',sa.String(36),sa.ForeignKey('strategies.id'),nullable=False),sa.Column('version',sa.Integer(),nullable=False),sa.Column('instrument_id',sa.String(40),nullable=False),sa.Column('signal_date',sa.Date(),nullable=False),sa.Column('snapshot',JSONB(),nullable=False),sa.Column('created_at',sa.DateTime(timezone=True),nullable=False),sa.UniqueConstraint('strategy_id','version','instrument_id','signal_date'))
    for field in ['strategy_id','instrument_id','signal_date']:op.create_index('ix_strategy_signals_'+field,'strategy_signals',[field])
    op.create_table('signal_outcomes',sa.Column('id',sa.String(36),primary_key=True),sa.Column('signal_id',sa.String(36),sa.ForeignKey('strategy_signals.id',ondelete='CASCADE'),nullable=False),sa.Column('horizon',sa.Integer(),nullable=False),sa.Column('engine_version',sa.String(40),nullable=False),sa.Column('status',sa.String(20),nullable=False),sa.Column('result',JSONB(),nullable=False),sa.Column('updated_at',sa.DateTime(timezone=True),nullable=False),sa.UniqueConstraint('signal_id','horizon','engine_version'))
    op.create_index('ix_signal_outcomes_signal_id','signal_outcomes',['signal_id'])
    op.create_table('strategy_drafts',sa.Column('id',sa.String(36),primary_key=True),sa.Column('prompt',sa.Text(),nullable=False),sa.Column('result',JSONB(),nullable=False),sa.Column('provider_id',sa.String(36),nullable=True),sa.Column('created_at',sa.DateTime(timezone=True),nullable=False))

def downgrade():
    for name in ['strategy_drafts','signal_outcomes','strategy_signals','screening_runs','strategy_versions','strategies']:op.drop_table(name)
