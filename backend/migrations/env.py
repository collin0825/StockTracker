from contextlib import nullcontext
from logging.config import fileConfig
from alembic import context
from app.db import owner_engine,Base
from app import models

SCHEMAS={None,'public','core','ledger','wealth'}


def include_name(name,type_,parent_names):
    # Compare the module schemas too, but never touch unrelated schemas in the same database.
    return name in SCHEMAS if type_=='schema' else True


config=context.config
if config.config_file_name:fileConfig(config.config_file_name,disable_existing_loggers=False)
given=config.attributes.get('connection')   # app/bootstrap.py: one transaction for the migrations and the row rules
with nullcontext(given) if given is not None else owner_engine.connect() as connection:
    context.configure(connection=connection,target_metadata=Base.metadata,compare_type=True,include_schemas=True,include_name=include_name)
    with context.begin_transaction():context.run_migrations()
