"""外部接続が明示された場合だけ独立したテスト DB を用意する。"""

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from app.core.database import session_factory


@pytest.fixture(scope="session")
def csv_path() -> Path:
    """コンテナと作業ディレクトリの両方で提供 CSV を探す。"""
    local = Path(__file__).resolve().parents[2] / "data" / "articles.csv"
    return local if local.is_file() else Path("/data/articles.csv")


@pytest.fixture(scope="session")
def test_engine() -> Iterator[Engine]:
    """開発用 DB に触れず techinsight_test だけを作成・移行する。"""
    database_url = os.environ.get("TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("TEST_DATABASE_URL が未設定です。")
    url = make_url(database_url)
    if url.database != "techinsight_test":
        pytest.fail("結合テストは techinsight_test 専用です。")
    administrator = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with administrator.connect() as connection:
        if not connection.execute(
            text("SELECT 1 FROM pg_database WHERE datname=:name"), {"name": "techinsight_test"}
        ).scalar():
            connection.execute(text("CREATE DATABASE techinsight_test"))
    administrator.dispose()
    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = database_url
    try:
        config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
        command.upgrade(config, "head")
    finally:
        if previous is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous
    engine = create_engine(url, pool_pre_ping=True)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture()
def db_sessions(test_engine: Engine) -> Iterator[sessionmaker[Session]]:
    """各テストの前後でテスト DB の既知のテーブルだけを空にする。"""

    def clear() -> None:
        """移行履歴は保持して投入・記事・辞書を初期化する。"""
        with test_engine.begin() as connection:
            connection.execute(
                text(
                    "TRUNCATE articles, search_documents, authors, categories, data_imports "
                    "RESTART IDENTITY CASCADE"
                )
            )

    clear()
    try:
        yield session_factory(test_engine)
    finally:
        clear()
