from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from .config import settings
from .core import rls
from .db import OWNER_URL,owner_engine,transaction
from .seed import seed


def main():
    config=Config('alembic.ini')
    with owner_engine.begin() as db:
        if set(MigrationContext.configure(db).get_current_heads())!=set(ScriptDirectory.from_config(config).get_heads()):rls.remove(db)
    command.upgrade(config,'head')
    if settings().db_rls:
        with owner_engine.begin() as db:rls.create_role(db,OWNER_URL.password);rls.install(db)
    # As the application's own role: a start that would not work fails here, before anything is replaced.
    with transaction() as db:
        with rls.everything(db):seed(db)


if __name__=='__main__':
    main()
    print('PostgreSQL migration and initial configuration completed.')
