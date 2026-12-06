import os
from pathlib import Path
from dotenv import dotenv_values
from sqlalchemy.engine import make_url
import pytest

config=dotenv_values(Path(__file__).resolve().parents[2]/'.env')
base=os.environ.get('TEST_DATABASE_URL') or os.environ.get('DATABASE_URL') or config['DATABASE_URL']
url=make_url(base).set(database='twstock_test')
os.environ['DATABASE_URL']=url.render_as_string(hide_password=False)
os.environ['LLM_ENABLED']='false'
os.environ['TELEGRAM_ENABLED']='false'
os.environ['APP_TOKEN']=''
os.environ['OLLAMA_BASE_URL']=''

from app.db import Base,engine,Session
from app.seed import seed


@pytest.fixture
def db():
    assert engine.url.database=='twstock_test', 'Never reset a non-test database'
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with Session.begin() as session:seed(session)
    with Session() as session:yield session
