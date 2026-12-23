"""API と CSV の試験で共有する入力データ。"""

import csv
import io
from typing import Any, Dict, List

from app.services.importing import CSV_COLUMNS


def article_input() -> Dict[str, Any]:
    """共通の正しい記事入力を返す。"""
    return {
        "title": " Docker ",
        "content": "本文",
        "author": "著者",
        "category": "DevOps",
        "published_at": "2026-12-22T10:00:00+09:00",
    }


def csv_bytes(rows: List[List[str]]) -> bytes:
    """引用符や改行を保持した検証用 CSV を作る。"""
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(CSV_COLUMNS)
    writer.writerows(rows)
    return output.getvalue().encode("utf-8")


def csv_row(identifier: str = "1") -> List[str]:
    """正しい CSV の一行を返す。"""
    return [identifier, "Docker", "本文", "著者", "DevOps", "2025-01-02 03:04:05"]
