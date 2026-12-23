from alembic import context

from claims_copilot.config import Settings
from claims_copilot.db.session import make_engine
from claims_copilot.db.tables import Base

database_url = context.config.attributes.get("database_url") or Settings().database_url

with make_engine(database_url).connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
