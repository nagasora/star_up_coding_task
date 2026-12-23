"""記事操作の業務判断とトランザクション境界。"""

from datetime import datetime
from functools import wraps
from typing import Callable, List

from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from app.core.errors import AppError, not_found
from app.core.schemas import (
    JST,
    MAX_ID,
    ArticleCreate,
    ArticleDetail,
    ArticleItem,
    ArticlePage,
    ArticleSummary,
    ArticleUpdate,
    DuplicatePage,
    NamedItem,
    SearchParams,
)
from app.embedding.base import Embedder
from app.models.tables import Article
from app.repositories.articles import ArticleRepository
from app.services.documents import ensure_document


def retry_deadlocks[**P, T](operation: Callable[P, T]) -> Callable[P, T]:
    """DB が取り消したデッドロックだけを、トランザクション全体で最大3回試す。"""

    @wraps(operation)
    def retried(*args: P.args, **kwargs: P.kwargs) -> T:
        """接続障害や整合性違反は再試行せず呼出し元へ返す。"""
        for attempt in range(3):
            try:
                return operation(*args, **kwargs)
            except DBAPIError as exc:
                if getattr(exc.orig, "sqlstate", None) != "40P01" or attempt == 2:
                    raise
        raise AssertionError("再試行の終了条件に到達しませんでした。")

    return retried


class ArticleService:
    """記事 API の操作をそれぞれ一つのトランザクションで実行する。"""

    def __init__(self, sessions: sessionmaker[Session], embedder: Embedder) -> None:
        """DB と推論実装を外部から差し替えられるようにする。"""
        self.sessions = sessions
        self.embedder = embedder

    def _require(
        self, repository: ArticleRepository, article_id: int, lock: bool = False
    ) -> Article:
        """DB の整数範囲外も存在しない記事として扱う。"""
        if not 1 <= article_id <= MAX_ID:
            raise not_found()
        article = repository.article(article_id, lock=lock)
        if article is None:
            raise not_found()
        return article

    def _detail(self, repository: ArticleRepository, article_id: int) -> ArticleDetail:
        """保存・取得に共通する応答を組み立てる。"""
        if not 1 <= article_id <= MAX_ID:
            raise not_found()
        result = repository.detail(article_id)
        if result is None:
            raise not_found()
        return ArticleDetail.model_validate(result)

    def detail(self, article_id: int) -> ArticleDetail:
        """記事全文を取得する。"""
        with self.sessions.begin() as session:
            return self._detail(ArticleRepository(session), article_id)

    def duplicates(self, article_id: int) -> DuplicatePage:
        """同一本文の他の記事を取得する。"""
        with self.sessions.begin() as session:
            repository = ArticleRepository(session)
            article = self._require(repository, article_id)
            return DuplicatePage(
                items=[ArticleSummary.model_validate(row) for row in repository.duplicates(article)]
            )

    def names(self, kind: str) -> List[NamedItem]:
        """辞書一覧を返す。"""
        with self.sessions.begin() as session:
            return [NamedItem.model_validate(row) for row in ArticleRepository(session).names(kind)]

    def listing(self, params: SearchParams) -> ArticlePage:
        """条件に応じて一覧・キーワード・意味検索を選ぶ。"""
        vector = (
            self.embedder.embed_query(params.q) if params.q and params.mode == "semantic" else []
        )
        with self.sessions.begin() as session:
            repository = ArticleRepository(session)
            rows, total = (
                repository.semantic(params, vector) if vector else repository.listing(params)
            )
            return ArticlePage(
                items=[ArticleItem.model_validate(row) for row in rows],
                page=params.page,
                per_page=params.per_page,
                total=total,
            )

    @retry_deadlocks
    def save(self, data: ArticleCreate, article_id: int = 0) -> ArticleDetail:
        """分類を検証し、共有本文と記事を同時に保存する。"""
        with self.sessions.begin() as session:
            repository = ArticleRepository(session)
            article = self._require(repository, article_id, lock=True) if article_id else Article()
            old_key = article.content_hash if article_id else None
            category_id = repository.category_id(data.category)
            if category_id is None:
                raise AppError(
                    422,
                    "validation_error",
                    "入力内容を確認してください。",
                    [{"name": "category", "message": "登録済みのカテゴリを選んでください。"}],
                )
            article.content_hash = ensure_document(
                repository, self.embedder, data.title, data.content
            )
            article.title = data.title
            article.content = data.content
            article.author_id = repository.register_name(data.author)
            article.category_id = category_id
            article.published_at = data.published_at
            article.updated_at = datetime.now(JST)
            repository.add_article(article)
            if old_key and old_key != article.content_hash:
                repository.cleanup_document(old_key)
            return self._detail(repository, article.id)

    def update(self, article_id: int, data: ArticleUpdate) -> ArticleDetail:
        """存在確認を伴う全項目更新を行う。"""
        if not 1 <= article_id <= MAX_ID:
            raise not_found()
        return self.save(data, article_id)

    @retry_deadlocks
    def delete(self, article_id: int) -> None:
        """記事を削除し、最後の参照なら埋め込みも削除する。"""
        with self.sessions.begin() as session:
            repository = ArticleRepository(session)
            article = self._require(repository, article_id, lock=True)
            key = article.content_hash
            repository.delete_article(article)
            repository.cleanup_document(key)
