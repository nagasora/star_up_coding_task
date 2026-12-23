"""同期 DB 接続とセッションの生成。"""

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker


def build_engine(url: str) -> Engine:
    """接続の生存を確認するプールを作る。"""
    return create_engine(url, pool_pre_ping=True, hide_parameters=True)


def session_factory(engine: Engine) -> sessionmaker[Session]:
    """トランザクション終了後も応答用の値を保持する。"""
    return sessionmaker(engine, expire_on_commit=False)
