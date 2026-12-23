"""記事・辞書・共有本文・初回投入記録を作る。"""

from typing import Optional

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision: str = "0001"
down_revision: Optional[str] = None
branch_labels: Optional[str] = None
depends_on: Optional[str] = None


def upgrade() -> None:
    """必要な拡張、全テーブル、検索用索引を作る。"""
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.create_table(
        "categories",
        sa.Column("id", sa.SmallInteger(), sa.Identity(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False, unique=True),
        sa.CheckConstraint("char_length(name) BETWEEN 1 AND 50", name="ck_categories_name"),
    )
    op.create_table(
        "authors",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False, unique=True),
        sa.CheckConstraint("char_length(name) BETWEEN 1 AND 100", name="ck_authors_name"),
    )
    op.create_table(
        "search_documents",
        sa.Column("content_hash", sa.Text(), primary_key=True),
        sa.Column("embedding", Vector(384), nullable=False),
        sa.Column("model_name", sa.Text(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_table(
        "articles",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), primary_key=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("author_id", sa.BigInteger(), sa.ForeignKey("authors.id"), nullable=False),
        sa.Column("category_id", sa.SmallInteger(), sa.ForeignKey("categories.id"), nullable=False),
        sa.Column(
            "content_hash",
            sa.Text(),
            sa.ForeignKey("search_documents.content_hash"),
            nullable=False,
        ),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint("char_length(title) BETWEEN 1 AND 200", name="ck_articles_title"),
        sa.CheckConstraint("char_length(content) BETWEEN 1 AND 20000", name="ck_articles_content"),
    )
    op.create_table(
        "data_imports",
        sa.Column("name", sa.Text(), primary_key=True),
        sa.Column("file_sha256", sa.Text(), nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=False),
        sa.Column(
            "imported_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index(
        "ix_articles_published", "articles", [sa.text("published_at DESC"), sa.text("id DESC")]
    )
    op.create_index(
        "ix_articles_category_published",
        "articles",
        ["category_id", sa.text("published_at DESC"), sa.text("id DESC")],
    )
    op.create_index(
        "ix_articles_author_published",
        "articles",
        ["author_id", sa.text("published_at DESC"), sa.text("id DESC")],
    )
    op.create_index("ix_articles_content_hash", "articles", ["content_hash"])
    for column in ("title", "content"):
        op.create_index(
            f"ix_articles_{column}_trgm",
            "articles",
            [column],
            postgresql_using="gin",
            postgresql_ops={column: "gin_trgm_ops"},
        )
    op.create_index(
        "ix_search_documents_embedding",
        "search_documents",
        ["embedding"],
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )


def downgrade() -> None:
    """外部キーの参照順を守って全テーブルと拡張を戻す。"""
    for table in ("data_imports", "articles", "search_documents", "authors", "categories"):
        op.drop_table(table)
    op.execute("DROP EXTENSION IF EXISTS pg_trgm")
    op.execute("DROP EXTENSION IF EXISTS vector")
