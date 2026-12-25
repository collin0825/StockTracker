"""Prompts and roles that administrators wrote, the versions of a flow, and what the steps of a run hand over to each other.

Four new tables and an index on the jobs of a run; the previous release ignores them. Flows and schedules that still
have the name they came with get a shorter one, names given by somebody are left alone. A model all flows agree on becomes the
one of the role, which they then follow; the settings of the flows stay as they are.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
revision='a7c3e9d1f582'
down_revision='f6a4c8e1b237'
branch_labels=None
depends_on=None
FLOWS={'event-preopen':('盤前市場與產業研究','盤前研究'),'event-postclose':('台股盤後完整整理','盤後研究'),'event-usclose':('美股收盤資料更新','美股資料更新')}
SCHEDULES={'event-preopen':('每日盤前整理','盤前研究'),'event-postclose':('每日盤後整理','盤後研究')}


def upgrade():
    stamp=lambda name,**kw:sa.Column(name,sa.DateTime(timezone=True),**kw)
    op.create_table('prompt_versions',sa.Column('id',sa.String(36),primary_key=True),sa.Column('prompt',sa.String(80),nullable=False),sa.Column('scope',sa.String(36),nullable=False),
        sa.Column('version',sa.Integer(),nullable=False),sa.Column('text',sa.Text(),nullable=False),sa.Column('note',sa.String(200),nullable=False),sa.Column('status',sa.String(10),nullable=False),
        sa.Column('created_by',sa.String(36),nullable=False),stamp('created_at',nullable=False),stamp('updated_at',nullable=False),sa.Column('activated_by',sa.String(36)),stamp('activated_at'),
        sa.Column('trial',JSONB(),nullable=False),sa.UniqueConstraint('prompt','scope','version'))
    for status in ('active','draft'):op.create_index('ux_prompt_versions_'+status,'prompt_versions',['prompt','scope'],unique=True,postgresql_where=sa.text(f"status='{status}'"))
    op.create_table('run_step_results',sa.Column('id',sa.String(36),primary_key=True),sa.Column('run_id',sa.String(36),nullable=False),sa.Column('step',sa.String(60),nullable=False),sa.Column('round',sa.Integer(),nullable=False),sa.Column('name',sa.String(100),nullable=False),
        sa.Column('agent',sa.String(40),nullable=False),sa.Column('job_id',sa.String(36),nullable=False),sa.Column('user_id',sa.String(36)),sa.Column('status',sa.String(20),nullable=False),sa.Column('output',JSONB(),nullable=False),
        sa.Column('evidence',JSONB(),nullable=False),sa.Column('attempts',JSONB(),nullable=False),sa.Column('why',sa.Text(),nullable=False),sa.Column('seconds',sa.Numeric(10,1),nullable=False),sa.Column('provider_id',sa.String(36),nullable=False),sa.Column('model',sa.String(150),nullable=False),
        sa.Column('prompt',JSONB(),nullable=False),stamp('created_at',nullable=False),sa.UniqueConstraint('run_id','step','round'))
    op.create_index('ix_run_step_results_created_at','run_step_results',['created_at'])
    op.create_table('research_roles',sa.Column('id',sa.String(10),sa.ForeignKey('agents.id'),primary_key=True),sa.Column('kind',sa.String(20),nullable=False),sa.Column('text',sa.Text(),nullable=False),
        sa.Column('data',JSONB(),nullable=False),sa.Column('fields',JSONB(),nullable=False),sa.Column('route',JSONB(),nullable=False),sa.Column('template',sa.String(20),nullable=False),sa.Column('archived',sa.Boolean(),nullable=False),
        sa.Column('trial',JSONB(),nullable=False),sa.Column('created_by',sa.String(36),nullable=False),stamp('created_at',nullable=False),stamp('updated_at',nullable=False))
    op.create_table('flow_versions',sa.Column('id',sa.String(36),primary_key=True),sa.Column('flow_id',sa.String(36),sa.ForeignKey('workflow_events.id'),nullable=False),sa.Column('version',sa.Integer(),nullable=False),
        sa.Column('layout',JSONB(),nullable=False),sa.Column('origin',sa.Boolean(),nullable=False),sa.Column('note',sa.String(200),nullable=False),sa.Column('status',sa.String(10),nullable=False),
        sa.Column('created_by',sa.String(36),nullable=False),stamp('created_at',nullable=False),stamp('updated_at',nullable=False),sa.Column('activated_by',sa.String(36)),stamp('activated_at'),
        sa.Column('trial',JSONB(),nullable=False),sa.UniqueConstraint('flow_id','version'))
    for status in ('active','draft'):op.create_index('ux_flow_versions_'+status,'flow_versions',['flow_id'],unique=True,postgresql_where=sa.text(f"status='{status}'"))
    op.execute("CREATE INDEX ix_jobs_run ON jobs ((payload ->> 'run_id')) WHERE (payload ->> 'run_id') IS NOT NULL")
    for table,names,column in (('workflow_events',FLOWS,'id'),('schedules',SCHEDULES,'event_id')):
        for flow,(old,new) in names.items():op.execute(sa.text(f'UPDATE {table} SET name=:new WHERE {column}=:flow AND name=:old').bindparams(new=new,flow=flow,old=old))
    for role in ('A3','A6'):
        op.execute(f"""UPDATE agents SET config=agents.config||jsonb_build_object('route',found.route) FROM (SELECT min((w.config->'agent_routes'->'{role}')::text)::jsonb AS route,
            count(DISTINCT coalesce(w.config->'agent_routes'->'{role}','null'::jsonb)) AS different FROM workflow_events w WHERE w.agent_ids @> '["{role}"]'::jsonb) AS found
            WHERE agents.id='{role}' AND found.different=1 AND found.route->>'llm_mode' IS NOT NULL""")


def downgrade():
    op.drop_index('ix_jobs_run','jobs');op.drop_table('flow_versions');op.drop_table('research_roles');op.drop_table('run_step_results');op.drop_table('prompt_versions')
