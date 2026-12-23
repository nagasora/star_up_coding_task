"""実接続とオフライン SQL の両方に対応する移行環境。"""

from alembic import context
from sqlalchemy import create_engine, pool

from app.core.settings import Settings
from app.models.tables import Base


def run_migrations() -> None:
    """環境変数の接続先で移行する。"""
    url = Settings().database_url
    if context.is_offline_mode():
        context.configure(
            url=url,
            target_metadata=Base.metadata,
            literal_binds=True,
            dialect_opts={"paramstyle": "named"},
        )
        with context.begin_transaction():
            context.run_migrations()
    else:
        engine = create_engine(url, poolclass=pool.NullPool, hide_parameters=True)
        with engine.connect() as connection:
            context.configure(
                connection=connection, target_metadata=Base.metadata, compare_type=True
            )
            with context.begin_transaction():
                context.run_migrations()
        engine.dispose()


run_migrations()
