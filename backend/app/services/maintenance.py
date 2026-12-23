"""埋め込みの再生成と再現可能な負荷用データの作成。"""

import logging
import random
from datetime import datetime, timedelta
from typing import List

from sqlalchemy.orm import Session, sessionmaker

from app.core.content import content_hash, passage_text
from app.core.schemas import JST, ArticleCreate
from app.embedding.base import Embedder
from app.models.tables import Article
from app.repositories.articles import ArticleRepository
from app.services.articles import retry_deadlocks
from app.services.documents import ensure_documents

logger = logging.getLogger(__name__)


def reembed_all(
    sessions: sessionmaker[Session], embedder: Embedder, batch_size: int = 32, force: bool = False
) -> int:
    """推論をトランザクションの外で行い、未更新の本文を短いバッチで更新する。"""
    if batch_size < 1:
        raise ValueError("バッチ件数は1以上にしてください。")
    after = ""
    updated = 0
    while True:
        with sessions.begin() as session:
            batch = ArticleRepository(session).document_texts(
                embedder.model_name, after, batch_size, force
            )
        if not batch:
            break
        vectors = embedder.embed_passages([passage for _, passage in batch])
        keys = [key for key, _ in batch]
        updated += _write_batch(sessions, keys, vectors, embedder.model_name)
        after = batch[-1][0]
    logger.info("埋め込み再生成 documents=%d model=%s", updated, embedder.model_name)
    return updated


@retry_deadlocks
def _write_batch(
    sessions: sessionmaker[Session], keys: List[str], vectors: List[List[float]], model_name: str
) -> int:
    """API の更新と競合して中断されたら、推論をやり直さず書き込みだけを再試行する。"""
    with sessions.begin() as session:
        repository = ArticleRepository(session)
        return sum(
            repository.update_document(key, vector, model_name)
            for key, vector in zip(keys, vectors, strict=True)
        )


def synthetic_articles(count: int, offset: int = 0) -> List[ArticleCreate]:
    """固定シードで一件ずつ異なる記事を生成する。"""
    rng = random.Random(20261222)
    technologies = ["PostgreSQL", "Docker", "React", "FastAPI", "Kubernetes", "RAG"]
    return [
        ArticleCreate(
            title=f"Load article {index}: {rng.choice(technologies)}",
            content=(
                f"Synthetic benchmark article {index}. "
                f"Experiment token {rng.getrandbits(128):032x}. "
                "Measure indexing, pagination and semantic retrieval on distinct documents."
            ),
            author="Load Generator",
            category="Benchmark",
            published_at=datetime(2026, 1, 1, tzinfo=JST) + timedelta(seconds=index),
        )
        for index in range(offset, offset + count)
    ]


def generate_load(
    sessions: sessionmaker[Session], embedder: Embedder, count: int, batch_size: int = 32
) -> None:
    """採番を使って負荷用の独立した記事を追加する。"""
    if count < 1:
        raise ValueError("件数は1以上にしてください。")
    if batch_size < 1:
        raise ValueError("バッチ件数は1以上にしてください。")
    with sessions.begin() as session:
        repository = ArticleRepository(session)
        category = repository.register_name("Benchmark", category=True)
        author = repository.register_name("Load Generator")
        articles = synthetic_articles(count, repository.synthetic_offset())
        for start in range(0, len(articles), batch_size):
            batch = articles[start : start + batch_size]
            ensure_documents(
                repository,
                embedder,
                {
                    content_hash(data.title, data.content): passage_text(data.title, data.content)
                    for data in batch
                },
                batch_size,
            )
            for data in batch:
                repository.add_article(
                    Article(
                        title=data.title,
                        content=data.content,
                        content_hash=content_hash(data.title, data.content),
                        author_id=author,
                        category_id=category,
                        published_at=data.published_at,
                    )
                )
    logger.info("負荷用記事を追加しました articles=%d", count)
