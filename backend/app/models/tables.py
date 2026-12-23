"""共有本文と記事の永続化モデル。"""

from datetime import datetime
from typing import List

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    SmallInteger,
    Text,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """移行とモデルで共有するメタデータ。"""


class Category(Base):
    """登録可能な分類。"""

    __tablename__ = "categories"
    id: Mapped[int] = mapped_column(SmallInteger, Identity(), primary_key=True)
    name: Mapped[str] = mapped_column(Text, unique=True)
    __table_args__ = (
        CheckConstraint("char_length(name) BETWEEN 1 AND 50", name="ck_categories_name"),
    )


class Author(Base):
    """著者名の辞書。"""

    __tablename__ = "authors"
    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    name: Mapped[str] = mapped_column(Text, unique=True)
    __table_args__ = (
        CheckConstraint("char_length(name) BETWEEN 1 AND 100", name="ck_authors_name"),
    )


class SearchDocument(Base):
    """同じ内容の記事が共有する埋め込み。"""

    __tablename__ = "search_documents"
    content_hash: Mapped[str] = mapped_column(Text, primary_key=True)
    embedding: Mapped[List[float]] = mapped_column(Vector(384))
    model_name: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (
        Index(
            "ix_search_documents_embedding",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )


class Article(Base):
    """著者・分類と公開日時を持つ記事。"""

    __tablename__ = "articles"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=False), primary_key=True)
    title: Mapped[str] = mapped_column(Text)
    content: Mapped[str] = mapped_column(Text)
    author_id: Mapped[int] = mapped_column(ForeignKey("authors.id"))
    category_id: Mapped[int] = mapped_column(ForeignKey("categories.id"))
    content_hash: Mapped[str] = mapped_column(ForeignKey("search_documents.content_hash"))
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (
        CheckConstraint("char_length(title) BETWEEN 1 AND 200", name="ck_articles_title"),
        CheckConstraint("char_length(content) BETWEEN 1 AND 20000", name="ck_articles_content"),
        Index("ix_articles_published", published_at.desc(), id.desc()),
        Index("ix_articles_category_published", category_id, published_at.desc(), id.desc()),
        Index("ix_articles_author_published", author_id, published_at.desc(), id.desc()),
        Index("ix_articles_content_hash", "content_hash"),
        Index(
            "ix_articles_title_trgm",
            "title",
            postgresql_using="gin",
            postgresql_ops={"title": "gin_trgm_ops"},
        ),
        Index(
            "ix_articles_content_trgm",
            "content",
            postgresql_using="gin",
            postgresql_ops={"content": "gin_trgm_ops"},
        ),
    )


class DataImport(Base):
    """初回投入の完了記録。"""

    __tablename__ = "data_imports"
    name: Mapped[str] = mapped_column(Text, primary_key=True)
    file_sha256: Mapped[str] = mapped_column(Text)
    row_count: Mapped[int] = mapped_column(Integer)
    imported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
