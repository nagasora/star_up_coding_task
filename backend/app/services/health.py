"""DB とモデルの準備状態を確認する。"""

from typing import Optional

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from app.core.errors import unavailable
from app.embedding.base import Embedder


def check_ready(sessions: sessionmaker[Session], embedder: Optional[Embedder]) -> None:
    """推論可能なモデルと DB 接続が揃っていることを確認する。"""
    if embedder is None:
        raise unavailable()
    with sessions.begin() as session:
        session.execute(text("SELECT 1"))
