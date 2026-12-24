"""Wealth OS: pgvector, ledger and wealth schemas, RAG chunks."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from pgvector.sqlalchemy import Vector
revision='a7d4c2e9b1f3'
down_revision='72fb87a401d2'
branch_labels=None
depends_on=None

L='ledger';W='wealth'


def ts(name,nullable=False):return sa.Column(name,sa.DateTime(timezone=True),nullable=nullable)
def s(name,n=36,nullable=False,**kw):return sa.Column(name,sa.String(n),nullable=nullable,**kw)
def money(name,nullable=False):return sa.Column(name,sa.Numeric(14,2),nullable=nullable)


def upgrade():
    op.execute('CREATE EXTENSION IF NOT EXISTS vector')
    op.execute('CREATE SCHEMA IF NOT EXISTS ledger')
    op.execute('CREATE SCHEMA IF NOT EXISTS wealth')
    op.create_table('accounts',s('id',primary_key=True),s('user_id'),s('name',100),s('kind',20),s('currency',3),money('opening_balance'),sa.Column('opening_date',sa.Date(),nullable=True),
        sa.Column('card_aliases',JSONB(),nullable=False),sa.Column('statement_day',sa.Integer(),nullable=True),sa.Column('due_day',sa.Integer(),nullable=True),sa.Column('archived',sa.Boolean(),nullable=False),ts('created_at'),schema=L)
    op.create_index('ix_ledger_accounts_user_id','accounts',['user_id'],schema=L)
    op.create_table('categories',s('id',primary_key=True),s('user_id'),s('name',60),sa.Column('parent_id',sa.String(36),sa.ForeignKey('ledger.categories.id'),nullable=True),s('kind',10),
        money('monthly_budget',True),sa.Column('description',sa.Text(),nullable=False),sa.Column('sort',sa.Integer(),nullable=False),sa.Column('archived',sa.Boolean(),nullable=False),sa.UniqueConstraint('user_id','name'),schema=L)
    op.create_index('ix_ledger_categories_user_id','categories',['user_id'],schema=L)
    op.create_table('transactions',s('id',primary_key=True),s('user_id'),
        sa.Column('account_id',sa.String(36),sa.ForeignKey('ledger.accounts.id'),nullable=True),sa.Column('counter_account_id',sa.String(36),sa.ForeignKey('ledger.accounts.id'),nullable=True),
        ts('occurred_at'),money('amount'),s('direction',10),s('currency',3),sa.Column('merchant_raw',sa.Text(),nullable=False),s('merchant_norm',200),s('card_label',100),sa.Column('note',sa.Text(),nullable=False),
        s('source',20),s('status',20),sa.Column('category_id',sa.String(36),sa.ForeignKey('ledger.categories.id'),nullable=True),sa.Column('ai_confidence',sa.Numeric(4,3),nullable=True),
        s('classify_source',20,True),sa.Column('classify_detail',JSONB(),nullable=False),s('dedupe_hash',64),s('client_ref',64,True),sa.Column('is_reconciled',sa.Boolean(),nullable=False),
        s('statement_line_id',36,True),sa.Column('raw_payload',JSONB(),nullable=False),ts('created_at'),ts('updated_at'),sa.UniqueConstraint('user_id','client_ref'),schema=L)
    op.create_index('ix_ledger_tx_user_time','transactions',['user_id','occurred_at'],schema=L)
    op.create_index('ix_ledger_tx_dedupe','transactions',['dedupe_hash','occurred_at'],schema=L)
    op.create_index('ix_ledger_tx_status','transactions',['status'],schema=L)
    for col in ('account_id','merchant_norm','category_id'):op.create_index('ix_ledger_transactions_'+col,'transactions',[col],schema=L)
    op.create_table('merchant_memory',s('id',primary_key=True),s('user_id'),s('merchant_norm',200),sa.Column('sample_raw',sa.Text(),nullable=False),
        sa.Column('category_id',sa.String(36),sa.ForeignKey('ledger.categories.id',ondelete='CASCADE'),nullable=False),sa.Column('embedding',Vector(1024),nullable=True),s('embedding_model',80,True),
        s('source',20),sa.Column('hits',sa.Integer(),nullable=False),ts('updated_at'),sa.UniqueConstraint('user_id','merchant_norm'),schema=L)
    op.execute('CREATE INDEX ix_merchant_memory_embedding ON ledger.merchant_memory USING hnsw (embedding vector_cosine_ops) WITH (m=16, ef_construction=64)')
    op.create_table('webhook_keys',s('id',primary_key=True),s('user_id'),s('name',100),s('key_hash',64,unique=True),s('prefix',12),ts('created_at'),ts('last_used_at',True),ts('revoked_at',True),schema=L)
    op.create_table('statement_imports',s('id',primary_key=True),s('user_id'),sa.Column('account_id',sa.String(36),sa.ForeignKey('ledger.accounts.id'),nullable=False),s('filename',200),
        *[sa.Column(x,sa.Integer(),nullable=False) for x in ('rows','matched','created','skipped')],sa.Column('detail',JSONB(),nullable=False),ts('created_at'),schema=L)
    op.create_table('statement_lines',s('id',primary_key=True),sa.Column('import_id',sa.String(36),sa.ForeignKey('ledger.statement_imports.id',ondelete='CASCADE'),nullable=False),s('account_id'),s('fingerprint',64),
        sa.Column('occurred_on',sa.Date(),nullable=False),sa.Column('description',sa.Text(),nullable=False),money('amount'),s('direction',10),s('status',20),s('transaction_id',36,True),sa.Column('match_score',sa.Numeric(4,3),nullable=True),schema=L)
    op.create_index('ix_ledger_statement_lines_import_id','statement_lines',['import_id'],schema=L)
    op.create_index('ix_statement_lines_fingerprint','statement_lines',['account_id','fingerprint'],schema=L)
    op.create_table('holdings',s('id',primary_key=True),s('user_id'),sa.Column('account_id',sa.String(36),sa.ForeignKey('ledger.accounts.id'),nullable=True),
        sa.Column('instrument_id',sa.String(40),sa.ForeignKey('instruments.id'),nullable=False),sa.Column('quantity',sa.Integer(),nullable=False),sa.Column('avg_cost',sa.Numeric(18,4),nullable=False),
        sa.Column('note',sa.Text(),nullable=False),ts('updated_at'),sa.UniqueConstraint('user_id','account_id','instrument_id'),schema=W)
    op.create_table('net_worth_snapshots',s('id',primary_key=True),s('user_id'),sa.Column('day',sa.Date(),nullable=False),*[sa.Column(x,sa.Numeric(16,2),nullable=False) for x in ('cash','securities','liabilities','net_worth')],
        sa.Column('detail',JSONB(),nullable=False),ts('created_at'),sa.UniqueConstraint('user_id','day'),schema=W)
    op.create_index('ix_wealth_net_worth_snapshots_day','net_worth_snapshots',['day'],schema=W)
    op.create_table('advisor_questions',s('id',primary_key=True),s('user_id'),sa.Column('question',sa.Text(),nullable=False),s('status',20),sa.Column('plan',JSONB(),nullable=False),
        sa.Column('results',JSONB(),nullable=False),sa.Column('answer',JSONB(),nullable=False),sa.Column('error',sa.Text(),nullable=False),ts('created_at'),schema=W)
    op.create_table('document_chunks',s('id',primary_key=True),s('source_kind',20),s('source_ref'),s('source_name',60),s('instrument_id',40,True),sa.Column('title',sa.Text(),nullable=False),
        sa.Column('content',sa.Text(),nullable=False),sa.Column('url',sa.Text(),nullable=False),ts('published_at',True),sa.Column('chunk_index',sa.Integer(),nullable=False),s('content_hash',64,unique=True),
        sa.Column('embedding',Vector(1024),nullable=True),s('embedding_model',80,True),ts('created_at'))
    for col in ('source_ref','instrument_id','published_at'):op.create_index('ix_document_chunks_'+col,'document_chunks',[col])
    op.execute('CREATE INDEX ix_document_chunks_embedding ON document_chunks USING hnsw (embedding vector_cosine_ops) WITH (m=16, ef_construction=64)')


def downgrade():
    op.drop_table('document_chunks')
    for name in ('advisor_questions','net_worth_snapshots','holdings'):op.drop_table(name,schema=W)
    for name in ('statement_lines','statement_imports','webhook_keys','merchant_memory','transactions','categories','accounts'):op.drop_table(name,schema=L)
    op.execute('DROP SCHEMA IF EXISTS wealth');op.execute('DROP SCHEMA IF EXISTS ledger')
