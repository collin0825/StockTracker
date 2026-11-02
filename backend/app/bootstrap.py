from alembic.config import Config
from alembic import command
from .db import transaction
from .seed import seed

if __name__=='__main__':
    command.upgrade(Config('alembic.ini'),'head')
    with transaction() as db:seed(db)
    print('PostgreSQL migration and initial configuration completed.')
