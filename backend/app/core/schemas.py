"""API と業務処理で共有する入出力の契約。"""

import re
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any, List, Literal, Optional

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    field_serializer,
    field_validator,
)

JST = timezone(timedelta(hours=9))
MAX_ID = 9223372036854775807


def safe_text(value: str) -> str:
    """DB に保存できない文字を保存前に拒否する。"""
    if "\x00" in value or any(0xD800 <= ord(char) <= 0xDFFF for char in value):
        raise ValueError("使用できない文字が含まれています。")
    return value


Title = Annotated[str, Field(min_length=1, max_length=200), AfterValidator(safe_text)]
Content = Annotated[str, Field(min_length=1, max_length=20000), AfterValidator(safe_text)]
AuthorName = Annotated[str, Field(min_length=1, max_length=100), AfterValidator(safe_text)]
CategoryName = Annotated[str, Field(min_length=1, max_length=50), AfterValidator(safe_text)]


class ArticleCreate(BaseModel):
    """記事の新規入力。"""

    model_config = ConfigDict(extra="forbid")
    title: Title
    content: Content
    author: AuthorName
    category: CategoryName
    published_at: AwareDatetime = Field(default_factory=lambda: datetime.now(JST))

    @field_validator("title", mode="before")
    @classmethod
    def trim_title(cls, value: Any) -> Any:
        """タイトルの前後だけを正規化する。"""
        return value.strip() if isinstance(value, str) else value

    @field_validator("published_at", mode="before")
    @classmethod
    def require_iso_timestamp(cls, value: Any) -> Any:
        """API の日時は ISO 8601 文字列、CSV の経路は datetime に限定する。"""
        if isinstance(value, datetime):
            return value
        if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}[Tt].+", value):
            raise ValueError("タイムゾーン付きの ISO 8601 文字列で入力してください。")
        return value

    @field_validator("published_at")
    @classmethod
    def normalize_timestamp(cls, value: datetime) -> datetime:
        """日本時間へ変換できない日時を保存前に拒否する。"""
        try:
            return value.astimezone(JST)
        except (ValueError, OverflowError) as exc:
            raise ValueError("日本時間で表せる日時を入力してください。") from exc


class ArticleUpdate(ArticleCreate):
    """全項目の更新では公開日時も必須とする。"""

    published_at: AwareDatetime


class SearchParams(BaseModel):
    """一覧・検索の条件を検証する。"""

    q: Optional[str] = Field(default=None, max_length=200)
    mode: Literal["keyword", "semantic"] = "keyword"
    category: Optional[CategoryName] = None
    author: Optional[AuthorName] = None
    page: int = Field(default=1, ge=1, le=2147483647)
    per_page: int = Field(default=20, ge=1, le=100)

    @field_validator("q", mode="before")
    @classmethod
    def normalize_query(cls, value: Any) -> Any:
        """空の検索語を一覧として扱う。"""
        if not isinstance(value, str):
            return value
        if not value.strip():
            return None
        return safe_text(value.strip())


class ArticleSummary(BaseModel):
    """著者・分類・日時を持つ記事の共通応答。"""

    id: int
    title: str
    author: str
    category: str
    published_at: datetime

    @field_serializer("published_at")
    def serialize_published_at(self, value: datetime) -> str:
        """公開日時を日本時間に統一する。"""
        return value.astimezone(JST).isoformat()


class ArticleItem(ArticleSummary):
    """本文全体を含めない一覧項目。"""

    excerpt: str
    duplicate_count: int
    score: Optional[float] = None


class ArticleDetail(ArticleSummary):
    """保存済みの記事全文。"""

    content: str
    duplicate_count: int
    created_at: datetime
    updated_at: datetime

    @field_serializer("created_at", "updated_at")
    def serialize_timestamp(self, value: datetime) -> str:
        """管理日時も日本時間で返す。"""
        return value.astimezone(JST).isoformat()


class ArticlePage(BaseModel):
    """一覧の総件数とページ。"""

    items: List[ArticleItem]
    page: int
    per_page: int
    total: int


class DuplicatePage(BaseModel):
    """同じ内容を持つ他の記事。"""

    items: List[ArticleSummary]


class NamedItem(BaseModel):
    """分類または著者の識別子と表示名。"""

    id: int
    name: str


class ErrorField(BaseModel):
    """入力項目に対応する日本語の説明。"""

    name: str
    message: str


class ErrorBody(BaseModel):
    """共通のエラー本体。"""

    code: str
    message: str
    fields: List[ErrorField] = Field(default_factory=list)


class ErrorResponse(BaseModel):
    """すべての失敗応答で使用する形式。"""

    error: ErrorBody
