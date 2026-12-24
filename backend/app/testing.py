"""Run the suite against a dedicated PostgreSQL database, never application data."""
import os
import subprocess
import sys
from sqlalchemy import create_engine,text
from sqlalchemy.engine import make_url
from .config import settings
from .core import rls

if __name__=='__main__':
    name='twstock_test'+os.environ.get('TEST_SLOT','')   # parts of the suite can run at the same time, each in its own database
    url=make_url(settings().database_url)
    admin=create_engine(url.set(database='postgres'),isolation_level='AUTOCOMMIT')
    with admin.connect() as connection:
        if not connection.scalar(text('select 1 from pg_database where datname=:n'),{'n':name}):
            connection.execute(text(f'create database "{name}"'))
    with create_engine(url.set(database='postgres')).begin() as connection:rls.create_role(connection,url.password)
    env={**os.environ,'TEST_DATABASE_URL':url.set(database=name).render_as_string(hide_password=False),'LLM_ENABLED':'false','TELEGRAM_ENABLED':'false'}
    raise SystemExit(subprocess.call([sys.executable,'-m','pytest','-q','-p','no:cacheprovider',*sys.argv[1:]],env=env))
