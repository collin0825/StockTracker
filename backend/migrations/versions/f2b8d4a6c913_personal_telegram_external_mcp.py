"""One Telegram bot per person, report ownership and external MCP servers.

Additive for the schema, so the previous release keeps working after a rollback. The shared
bot settings are copied to the system owner (earliest active admin); the old row stays only for
such a rollback and is removed the next time that owner saves their own settings.

Finished net-worth jobs listed every user's name and total in the job log; those results are
reduced to a count.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
revision='f2b8d4a6c913'
down_revision='e5b1c7d9a2f4'
branch_labels=None
depends_on=None

OWNER="(SELECT id FROM core.users WHERE role='admin' AND active ORDER BY created_at,id LIMIT 1)"
TS=sa.DateTime(timezone=True)


def upgrade():
    for table in ('reports','notification_outbox'):
        op.add_column(table,sa.Column('user_id',sa.String(36),nullable=True))
        op.create_index(f'ix_{table}_user_id',table,['user_id'])
        op.execute(f'UPDATE {table} SET user_id={OWNER}')
    op.execute(f"INSERT INTO app_settings(key,value) SELECT 'telegram:'||u.id,s.value FROM app_settings s,{OWNER} u WHERE s.key='telegram' ON CONFLICT (key) DO NOTHING")
    op.execute("""UPDATE jobs SET result=jsonb_build_object('snapshots',jsonb_array_length(result->'snapshots')) WHERE jsonb_typeof(result->'snapshots')='array'""")
    op.create_table('mcp_servers',sa.Column('id',sa.String(36),primary_key=True),sa.Column('slug',sa.String(24),nullable=False,unique=True),sa.Column('name',sa.String(80),nullable=False),
        sa.Column('url',sa.Text(),nullable=False),sa.Column('auth_header',sa.String(60),nullable=False),sa.Column('encrypted_secret',sa.Text(),nullable=False),
        sa.Column('enabled',sa.Boolean(),nullable=False),sa.Column('members_allowed',sa.Boolean(),nullable=False),sa.Column('daily_calls',sa.Integer(),nullable=False),
        sa.Column('tools',JSONB(),nullable=False),sa.Column('server_info',JSONB(),nullable=False),sa.Column('last_check_at',TS,nullable=True),sa.Column('last_error',sa.Text(),nullable=False),
        sa.Column('created_at',TS,nullable=False),sa.Column('updated_at',TS,nullable=False),schema='core')
    op.create_table('mcp_calls',sa.Column('id',sa.String(36),primary_key=True),sa.Column('server_id',sa.String(36),sa.ForeignKey('core.mcp_servers.id',ondelete='CASCADE'),nullable=False),
        sa.Column('user_id',sa.String(36),nullable=True),sa.Column('tool',sa.String(128),nullable=False),sa.Column('ok',sa.Boolean(),nullable=False),sa.Column('error',sa.String(300),nullable=False),
        sa.Column('duration_ms',sa.Integer(),nullable=False),sa.Column('created_at',TS,nullable=False),schema='core')
    op.create_index('ix_core_mcp_calls_server_time','mcp_calls',['server_id','created_at'],schema='core')


def downgrade():
    op.drop_table('mcp_calls',schema='core')
    op.drop_table('mcp_servers',schema='core')
    op.execute("DELETE FROM app_settings WHERE key LIKE 'telegram:%' OR key='system_alerts_state'")
    for table in ('notification_outbox','reports'):
        op.drop_index(f'ix_{table}_user_id',table_name=table)
        op.drop_column(table,'user_id')
