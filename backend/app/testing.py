"""Run the suite against a dedicated PostgreSQL database, never application data."""
import os
import subprocess
import sys
from sqlalchemy import create_engine,text
from sqlalchemy.engine import make_url
from .config import settings

if __name__=='__main__':
    url=make_url(settings().database_url)
    admin=create_engine(url.set(database='postgres'),isolation_level='AUTOCOMMIT')
    with admin.connect() as connection:
        if not connection.scalar(text("select 1 from pg_database where datname='twstock_test'")):
            connection.execute(text('create database twstock_test'))
    env={**os.environ,'TEST_DATABASE_URL':url.set(database='twstock_test').render_as_string(hide_password=False),'LLM_ENABLED':'false','TELEGRAM_ENABLED':'false'}
    raise SystemExit(subprocess.call([sys.executable,'-m','pytest','-q','-p','no:cacheprovider',*sys.argv[1:]],env=env))
