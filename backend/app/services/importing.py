"""CSV の検証と初回投入を行う。"""

import csv
import hashlib
import io
import logging
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from time import perf_counter
from typing import Callable, Dict, List, Set, Union

from pydantic import ValidationError
from sqlalchemy.orm import Session, sessionmaker

from app.core.content import content_hash, passage_text
from app.core.schemas import JST, MAX_ID, ArticleCreate
from app.embedding.base import Embedder
from app.models.tables import Article
from app.repositories.articles import ArticleRepository
from app.services.documents import ensure_documents

logger = logging.getLogger(__name__)
CSV_COLUMNS = ["id", "title", "content", "author", "category", "published_at"]


class CsvError(ValueError):
    """行番号と検証理由を保持する投入エラー。"""

    def __init__(self, line: int, reason: str) -> None:
        """CSV の物理行番号を含む説明を作る。"""
        super().__init__(f"CSV {line}行目: {reason}")


@dataclass(frozen=True)
class CsvArticle:
    """検証済みの識別子と記事入力。"""

    id: int
    data: ArticleCreate


def parse_csv(raw: bytes) -> List[CsvArticle]:
    """全行を API と同じ規則で検証し、不正を黙って飛ばさない。"""
    try:
        decoded = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise CsvError(raw[: exc.start].count(b"\n") + 1, "UTF-8で読み込めません。") from exc
    reader = csv.reader(io.StringIO(decoded, newline=""), strict=True)
    records: List[CsvArticle] = []
    seen: Set[int] = set()
    try:
        if next(reader, None) != CSV_COLUMNS:
            raise CsvError(
                1, "列は id,title,content,author,category,published_at の順にしてください。"
            )
        while True:
            line = reader.line_num + 1
            values = next(reader, None)
            if values is None:
                break
            if not values:
                raise CsvError(line, "空行は使用できません。")
            if len(values) != len(CSV_COLUMNS):
                raise CsvError(line, "列数が一致しません。")
            row = dict(zip(CSV_COLUMNS, values, strict=True))
            try:
                if not re.fullmatch(r"[0-9]+", row["id"]):
                    raise ValueError("id は正の整数にしてください。")
                identifier = int(row["id"])
                if not 1 <= identifier < MAX_ID:
                    raise ValueError("id は採番可能な正の64ビット整数にしてください。")
                if identifier in seen:
                    raise ValueError("id が重複しています。")
                if not re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}", row["published_at"]):
                    raise ValueError("published_at は YYYY-MM-DD HH:MM:SS にしてください。")
                timestamp = datetime.strptime(row["published_at"], "%Y-%m-%d %H:%M:%S")
                data = ArticleCreate.model_validate(
                    {
                        **{
                            name: row[name]
                            for name in CSV_COLUMNS
                            if name not in {"id", "published_at"}
                        },
                        "published_at": timestamp.replace(tzinfo=JST),
                    }
                )
            except ValidationError as exc:
                names = ", ".join(str(error["loc"][0]) for error in exc.errors())
                raise CsvError(line, f"{names} の入力規則に違反しています。") from exc
            except (ValueError, OverflowError) as exc:
                raise CsvError(line, str(exc)) from exc
            seen.add(identifier)
            records.append(CsvArticle(identifier, data))
    except csv.Error as exc:
        raise CsvError(max(reader.line_num, 1), "CSV の引用符や列の形式が不正です。") from exc
    if not records:
        raise CsvError(reader.line_num + 1, "データ行を1件以上指定してください。")
    return records


def seed_database(
    sessions: sessionmaker[Session],
    embedder: Union[Embedder, Callable[[], Embedder]],
    path: Path,
    batch_size: int = 32,
) -> int:
    """完了記録のない場合に限り、全件を一つのトランザクションで投入する。"""
    if batch_size < 1:
        raise ValueError("バッチ件数は1以上にしてください。")
    started = perf_counter()
    embedding_count = 0
    with sessions.begin() as session:
        repository = ArticleRepository(session)
        repository.lock_import()
        record = repository.import_record()
        if record is not None:
            try:
                current_digest = hashlib.sha256(path.read_bytes()).hexdigest()
            except OSError:
                logger.warning("投入済みです。比較用のCSVを読み込めません。")
            else:
                if current_digest != record.file_sha256:
                    logger.warning(
                        "投入済みCSVと現在のファイルのハッシュが異なります。再投入しません。"
                    )
            return 0
        raw = path.read_bytes()
        articles = parse_csv(raw)
        unique: Dict[str, str] = {}
        for article in articles:
            data = article.data
            unique[content_hash(data.title, data.content)] = passage_text(data.title, data.content)
        model = embedder() if callable(embedder) else embedder
        embedding_count = ensure_documents(repository, model, unique, batch_size)
        categories: Dict[str, int] = {}
        authors: Dict[str, int] = {}
        for article in articles:
            data = article.data
            if data.category not in categories:
                categories[data.category] = repository.register_name(data.category, category=True)
            if data.author not in authors:
                authors[data.author] = repository.register_name(data.author)
            repository.add_article(
                Article(
                    id=article.id,
                    title=data.title,
                    content=data.content,
                    author_id=authors[data.author],
                    category_id=categories[data.category],
                    content_hash=content_hash(data.title, data.content),
                    published_at=data.published_at,
                )
            )
        repository.record_import(hashlib.sha256(raw).hexdigest(), len(articles))
        repository.reset_identity()
    logger.info(
        "投入完了 articles=%d embeddings=%d elapsed=%.3fs",
        len(articles),
        embedding_count,
        perf_counter() - started,
    )
    return len(articles)
