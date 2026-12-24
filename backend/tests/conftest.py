import os
from pathlib import Path
from dotenv import dotenv_values
from sqlalchemy.engine import make_url
import pytest
from sqlalchemy import text

config=dotenv_values(Path(__file__).resolve().parents[2]/'.env')
base=os.environ.get('TEST_DATABASE_URL') or os.environ.get('DATABASE_URL') or config['DATABASE_URL']
url=make_url(base)
if not url.database.startswith('twstock_test'):url=url.set(database='twstock_test')
os.environ['DATABASE_URL']=url.render_as_string(hide_password=False)
os.environ['LLM_ENABLED']='false'
os.environ['TELEGRAM_ENABLED']='false'
os.environ['APP_TOKEN']=''
os.environ['OLLAMA_BASE_URL']=''
os.environ['EMBEDDING_BASE_URL']=''
os.environ['METRICS_PORT']='0'
os.environ['INITIAL_ADMIN_PASSWORD']=''
os.environ['MCP_TOKEN']=''

from app.core import rls
from app.db import Base,owner_engine,Session
from app.seed import seed


@pytest.fixture
def db():
    """An empty database, and a session that sees all of it; the program under test signs in as wos_app."""
    assert owner_engine.url.database.startswith('twstock_test'), 'Never reset a non-test database'
    with owner_engine.begin() as connection:
        for statement in ('CREATE EXTENSION IF NOT EXISTS vector','CREATE SCHEMA IF NOT EXISTS core','CREATE SCHEMA IF NOT EXISTS ledger','CREATE SCHEMA IF NOT EXISTS wealth'):connection.execute(text(statement))
    Base.metadata.drop_all(owner_engine)
    Base.metadata.create_all(owner_engine)
    with owner_engine.begin() as connection:rls.install(connection)
    with Session(bind=owner_engine) as session,session.begin():
        seed(session)
        # The default test account (id 'owner') claims the seeded templates, like a first admin.
        from app.core.auth import claim_legacy,seed_user,hash_password
        from app.core.models import User
        session.add(User(id=OWNER,username='owner',display_name='Owner',role='admin',password_hash=hash_password(OWNER_PASSWORD),must_change_password=False));session.flush()
        claim_legacy(session,OWNER);seed_user(session,OWNER)
    with Session(bind=owner_engine) as session:yield session


OWNER='owner'
OWNER_PASSWORD='owner-test-passphrase'


@pytest.fixture(autouse=True)
def signed_in(request):
    """API tests run as the 'owner' admin unless marked real_auth (then cookies/tokens are real)."""
    if request.node.get_closest_marker('real_auth'):
        yield;return
    from app.main import app
    from app.core.auth import auth,Principal
    app.dependency_overrides[auth]=lambda:Principal(id=OWNER,username='owner',role='admin',via='test')
    yield
    app.dependency_overrides.pop(auth,None)


def pytest_configure(config):
    config.addinivalue_line('markers','real_auth: exercise the real login/session/token checks')
