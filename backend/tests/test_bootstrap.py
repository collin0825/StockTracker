"""An update of the tables (app/bootstrap.py): all of it with the row rules, or nothing. A failed update goes back to the
previous release without this step, so what it leaves behind is what the program then runs on."""
import logging
import re
import shutil
from pathlib import Path
import pytest
from alembic.config import Config
from sqlalchemy import NullPool,create_engine,text
from sqlalchemy.orm import sessionmaker
from app import bootstrap
from app.core import rls
from app.core.metrics import DatabaseCollector
from app.db import owner_engine
from app.modules.ledger.models import LedgerAccount
from test_auth import make_user

NEXT='''from alembic import op
revision='next';down_revision='{head}';branch_labels=None;depends_on=None
def upgrade():
    op.execute('CREATE TABLE ledger.half_done (id int)')
    op.execute('ALTER TABLE ledger.accounts ALTER COLUMN user_id TYPE varchar(80)')   # refused while a policy uses the column
    {end}
'''


@pytest.fixture
def fresh(monkeypatch,tmp_path):
    """A database of its own, filled by the real migrations, and a copy of them that a test can add to."""
    url=owner_engine.url;name=url.database+'_upgrade'
    server=create_engine(url.set(database='postgres'),isolation_level='AUTOCOMMIT',poolclass=NullPool)
    def drop():
        with server.connect() as c:c.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    drop()
    with server.connect() as c:c.execute(text(f'CREATE DATABASE "{name}"'))
    owner,program=(create_engine(u.set(database=name),poolclass=NullPool) for u in (url,url.set(username=rls.ROLE)))
    monkeypatch.setattr(bootstrap,'owner_engine',owner);scripts=tmp_path/'migrations';shutil.copytree('migrations',scripts,ignore=shutil.ignore_patterns('__pycache__'))
    def upgrade():config=Config('alembic.ini');config.set_main_option('script_location',str(scripts));bootstrap.upgrade(config)
    upgrade()
    with sessionmaker(owner)() as db:anna=make_user(db,'anna').id;db.add(LedgerAccount(space_id=anna,name='祕密帳戶',kind='bank'));db.commit()
    yield owner,program,anna,scripts,upgrade
    drop()


def one(engine,sql,spaces=''):
    with engine.begin() as c:
        c.execute(rls.SET,{'spaces':spaces});return c.scalar(text(sql))


ACCOUNTS='SELECT count(*) FROM ledger.accounts'


@pytest.mark.parametrize('end',["op.execute('SELECT 1/0')","raise RuntimeError('a step in Python')","op.execute('SELECT pg_terminate_backend(pg_backend_pid())')"],ids=['refused by the database','an error in the program','killed half way'])
def test_an_update_that_fails_changes_nothing_and_leaves_the_rules_in_place(fresh,end):
    owner,program,anna,scripts,upgrade=fresh;head=one(owner,'SELECT version_num FROM alembic_version')
    policies='SELECT array_agg(p::text ORDER BY p::text) FROM pg_policies p';before=one(owner,policies)
    closed=lambda:one(owner,ACCOUNTS)==1 and one(program,ACCOUNTS)==0 and one(program,ACCOUNTS,'somebody else')==0 and one(program,ACCOUNTS,anna)==1
    assert closed() and len(before)==sum(len(p) for p in rls.POLICIES.values())
    step=scripts/'versions'/'next.py';step.write_text(NEXT.format(head=head,end=end))
    with pytest.raises(Exception) as failure:upgrade()
    assert not isinstance(failure.value,AssertionError) and not isinstance(failure.value,OSError)   # what went wrong, not something hiding it
    assert closed() and one(owner,policies)==before and one(owner,'SELECT version_num FROM alembic_version')==head and one(owner,"SELECT to_regclass('ledger.half_done')") is None
    with program.connect() as c:assert rls.unprotected(c)==[]
    step.write_text(NEXT.format(head=head,end='pass'));upgrade()   # repaired: the same step goes through, with the rules on the changed column
    assert closed() and one(owner,'SELECT version_num FROM alembic_version')=='next' and one(owner,"SELECT character_maximum_length FROM information_schema.columns WHERE table_schema='ledger' AND table_name='accounts' AND column_name='user_id'")==80
    assert len(one(owner,policies))==len(before);upgrade();assert closed()   # and a start without anything new


def test_missing_rules_are_seen_by_the_program_and_told(db):
    def reported():return next(m for m in DatabaseCollector().collect() if m.name=='database_tables_without_row_rules').samples
    def look():
        from app.db import engine
        with engine.connect() as c:return rls.unprotected(c)
    assert look()==[] and [s.value for s in reported()]==[0]
    with owner_engine.begin() as c:c.execute(text('ALTER TABLE ledger.accounts DISABLE ROW LEVEL SECURITY'));c.execute(text('DROP POLICY give_back ON ledger.account_grants'))
    assert look()==['ledger.account_grants','ledger.accounts'] and [s.value for s in reported()]==[2]
    with owner_engine.begin() as c:rls.remove(c)
    assert look()==sorted(rls.POLICIES) and [s.value for s in reported()]==[len(rls.POLICIES)]
    with owner_engine.begin() as c:rls.install(c)
    assert look()==[]


def test_an_update_keeps_existing_loggers_enabled(fresh):
    _,_,_,_,upgrade=fresh
    log=logging.getLogger('app.modules.statements.pdf')
    assert not logging.getLogger('app.bootstrap').disabled and not log.disabled
    upgrade()
    assert not logging.getLogger('app.bootstrap').disabled and not log.disabled
    seen=[];handler=logging.Handler();handler.emit=lambda r:seen.append(r.getMessage())
    root=logging.getLogger();root.addHandler(handler)
    try:log.warning('kept-open')
    finally:root.removeHandler(handler)
    assert seen==['kept-open']


def test_no_migration_ends_the_transaction_by_itself():
    """It would keep the tables without their rules from there on, should a later step fail."""
    for path in Path('migrations/versions').glob('*.py'):assert not re.search(r'autocommit_block|concurrently|\bcommit\b',path.read_text(),re.I),path.name
