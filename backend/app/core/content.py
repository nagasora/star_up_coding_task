"""本文共有のキーと検索語の変換。"""

import hashlib
from typing import List


def passage_text(title: str, content: str) -> str:
    """同一内容の判定と埋め込みに同じ本文を使う。"""
    return f"{title}\n{content}".strip()


def content_hash(title: str, content: str) -> str:
    """前後の空白を除いた結合本文の SHA-256 を返す。"""
    return hashlib.sha256(passage_text(title, content).encode("utf-8")).hexdigest()


def escape_like(value: str) -> str:
    """LIKE の特殊文字を文字そのものとして検索する。"""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def keyword_terms(query: str) -> List[str]:
    """全角空白を含む空白で AND 条件を分ける。"""
    return query.split()
