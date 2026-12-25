from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from .config import settings
from .core import rls
from .db import OWNER_URL,owner_engine,transaction
from .seed import seed


def upgrade(config):
    """The newest tables with their rules, or everything as it was. One transaction, because a failed update goes back
    to the previous release, and that one runs without this step: rules taken away for a migration that then failed, or
    was killed half way, would stay away. Nobody ever sees the tables without them either."""
    with owner_engine.begin() as db:
        if set(MigrationContext.configure(db).get_current_heads())!=set(ScriptDirectory.from_config(config).get_heads()):rls.remove(db)
        config.attributes['connection']=db;command.upgrade(config,'head')   # migrations/env.py takes this connection and leaves the end to us
        if settings().db_rls:rls.create_role(db,OWNER_URL.password);rls.install(db)


def main():
    upgrade(Config('alembic.ini'))
    # As the application's own role: a start that would not work fails here, before anything is replaced.
    with transaction() as db:
        with rls.everything(db):seed(db)


if __name__=='__main__':
    main()
    print('PostgreSQL migration and initial configuration completed.')
