from logging.config import fileConfig
from alembic import context
from app.db import engine,Base
from app import models

config=context.config
if config.config_file_name:fileConfig(config.config_file_name)
with engine.connect() as connection:
    context.configure(connection=connection,target_metadata=Base.metadata,compare_type=True)
    with context.begin_transaction():context.run_migrations()
