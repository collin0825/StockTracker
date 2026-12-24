from contextlib import contextmanager
from datetime import datetime, timezone
from sqlalchemy import NullPool, create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from .config import settings
from .core import rls


def now():
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


OWNER_URL = make_url(settings().database_url)
engine = create_engine(OWNER_URL.set(username=rls.ROLE) if settings().db_rls else OWNER_URL, pool_pre_ping=True, pool_size=5, max_overflow=5)
# The owner of the tables: for migrations and tests only. Opens no connection until it is used.
owner_engine = create_engine(OWNER_URL, poolclass=NullPool)
Session = sessionmaker(engine, expire_on_commit=False)
rls.attach(Session)


def get_db():
    with Session() as session:
        yield session


@contextmanager
def transaction():
    with Session.begin() as session:
        yield session
