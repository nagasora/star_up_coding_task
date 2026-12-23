"""共有本文を再利用し、必要な埋め込みだけをバッチ生成する。"""

from typing import Dict, List, Tuple

from app.core.content import content_hash, passage_text
from app.embedding.base import Embedder
from app.repositories.articles import ArticleRepository


def ensure_documents(
    repository: ArticleRepository,
    embedder: Embedder,
    passages: Dict[str, str],
    batch_size: int = 32,
) -> int:
    """同じモデルの本文を再利用し、すべての upsert で行ロックを取る。"""
    if batch_size < 1:
        raise ValueError("バッチ件数は1以上にしてください。")
    pending: List[Tuple[str, str]] = []
    for key, passage in passages.items():
        existing = repository.document(key)
        if existing is not None and existing.model_name == embedder.model_name:
            repository.upsert_document(key, list(existing.embedding), embedder.model_name)
        else:
            pending.append((key, passage))
    for start in range(0, len(pending), batch_size):
        batch = pending[start : start + batch_size]
        vectors = embedder.embed_passages([passage for _, passage in batch])
        for (key, _), vector in zip(batch, vectors, strict=True):
            repository.upsert_document(key, vector, embedder.model_name)
    return len(pending)


def ensure_document(
    repository: ArticleRepository, embedder: Embedder, title: str, content: str
) -> str:
    """単一記事の保存にも本文共有とモデル版の判定を適用する。"""
    key = content_hash(title, content)
    ensure_documents(repository, embedder, {key: passage_text(title, content)})
    return key
