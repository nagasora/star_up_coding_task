"""専用 PostgreSQL で移行・投入・CRUD・検索・共有本文を検証する。"""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier, Event, Lock, get_ident
from typing import Any, Dict, List, Set, Tuple

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, event, inspect, select, text
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session, SessionTransaction, sessionmaker

from app.core.content import content_hash
from app.core.schemas import ArticleCreate, ArticleUpdate, SearchParams
from app.embedding.fake import FakeEmbedder
from app.main import create_app
from app.models.tables import Article, DataImport, SearchDocument
from app.repositories.articles import ArticleRepository
from app.services.articles import ArticleService
from app.services.importing import CsvError, seed_database
from app.services.maintenance import generate_load, reembed_all
from tests.helpers import article_input, csv_bytes, csv_row

pytestmark = pytest.mark.integration


@pytest.fixture()
def small_csv(tmp_path: Path) -> Path:
    """本文を共有する記事と順位比較用の記事を用意する。"""
    rows = [
        [
            "10",
            "Docker guide",
            "Docker containers and monitoring",
            "Ito",
            "DevOps",
            "2024-01-01 00:00:00",
        ],
        [
            "20",
            "Docker guide",
            "Docker containers and monitoring",
            "Tanaka",
            "Backend",
            "2026-01-01 00:00:00",
        ],
        ["30", "React hooks", "React component state", "Ito", "Frontend", "2025-01-01 00:00:00"],
        ["40", "A guide", "Docker hooks in containers", "Ito", "DevOps", "2025-01-02 00:00:00"],
        ["50", "Docker hooks", "Container integration", "Ito", "DevOps", "2023-01-01 00:00:00"],
    ]
    path = tmp_path / "articles.csv"
    path.write_bytes(csv_bytes(rows))
    return path


@pytest.fixture()
def seeded(
    db_sessions: sessionmaker[Session], small_csv: Path
) -> Tuple[ArticleService, FakeEmbedder]:
    """偽モデルでテストデータを投入する。"""
    embedder = FakeEmbedder()
    assert seed_database(db_sessions, embedder, small_csv, batch_size=2) == 5
    return ArticleService(db_sessions, embedder), embedder


def table_counts(sessions: sessionmaker[Session]) -> Dict[str, int]:
    """既知のテーブルの行数をまとめて読む。"""
    with sessions.begin() as session:
        return {
            name: int(session.execute(text(f"SELECT count(*) FROM {name}")).scalar_one())
            for name in ["articles", "search_documents", "authors", "categories", "data_imports"]
        }


def test_migration_creates_all_constraints_and_indexes(test_engine: Engine) -> None:
    """移行が5テーブル・拡張・HNSW・GIN・外部キーを作る。"""
    schema = inspect(test_engine)
    assert set(schema.get_table_names()) >= {
        "articles",
        "authors",
        "categories",
        "search_documents",
        "data_imports",
        "alembic_version",
    }
    assert len(schema.get_foreign_keys("articles")) == 3
    assert len(schema.get_check_constraints("articles")) == 2
    assert all(
        not column["nullable"]
        for table in ["articles", "authors", "categories", "search_documents", "data_imports"]
        for column in schema.get_columns(table)
    )
    with test_engine.connect() as connection:
        extensions = set(connection.execute(text("SELECT extname FROM pg_extension")).scalars())
        assert extensions >= {"vector", "pg_trgm"}
        indexes = "\n".join(
            connection.execute(
                text("SELECT indexdef FROM pg_indexes WHERE schemaname='public'")
            ).scalars()
        )
        assert "USING hnsw (embedding vector_cosine_ops)" in indexes
        assert "USING gin (title gin_trgm_ops)" in indexes
        assert "USING gin (content gin_trgm_ops)" in indexes
        assert "category_id, published_at DESC, id DESC" in indexes
        assert "author_id, published_at DESC, id DESC" in indexes
        vector_type = connection.execute(
            text(
                "SELECT format_type(atttypid, atttypmod) FROM pg_attribute "
                "WHERE attrelid='search_documents'::regclass AND attname='embedding'"
            )
        ).scalar_one()
        assert vector_type == "vector(384)"


def test_seed_once_preserves_edits_deletions_and_identity(
    db_sessions: sessionmaker[Session], seeded: Tuple[ArticleService, FakeEmbedder], small_csv: Path
) -> None:
    """再投入しても編集削除を戻さず、CSV最大IDの次から採番する。"""
    service, embedder = seeded
    assert embedder.passage_count == 4
    changed = ArticleUpdate.model_validate({**article_input(), "title": "Edited"})
    service.update(10, changed)
    service.delete(20)

    def forbidden_model_loader() -> FakeEmbedder:
        """投入済みならモデルを読み込む必要もないことを確認する。"""
        raise AssertionError("モデルは読み込まないはずです。")

    assert seed_database(db_sessions, forbidden_model_loader, small_csv) == 0
    assert service.detail(10).title == "Edited"
    assert service.listing(SearchParams()).total == 4
    new = service.save(ArticleCreate.model_validate(article_input()))
    assert new.id == 51
    assert new.published_at.utcoffset() is not None
    with db_sessions.begin() as session:
        assert session.get(DataImport, "articles.csv") is not None


def test_seed_changed_hash_warns_and_does_not_reimport(
    db_sessions: sessionmaker[Session],
    seeded: Tuple[ArticleService, FakeEmbedder],
    small_csv: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """投入済みのファイル変更は警告だけにし、データを保持する。"""
    _, embedder = seeded
    small_csv.write_bytes(csv_bytes([csv_row("99")]))
    assert seed_database(db_sessions, embedder, small_csv) == 0
    assert "ハッシュが異なります" in caplog.text
    assert table_counts(db_sessions)["articles"] == 5


def test_seed_validation_failure_rolls_back_all_tables(
    db_sessions: sessionmaker[Session],
    tmp_path: Path,
) -> None:
    """後続行が不正なら初回投入の記録も含めて何も保存しない。"""
    path = tmp_path / "invalid.csv"
    path.write_bytes(csv_bytes([csv_row("1"), csv_row("0")]))
    with pytest.raises(CsvError, match="3行目"):
        seed_database(db_sessions, FakeEmbedder(), path)
    assert set(table_counts(db_sessions).values()) == {0}


def test_seed_inference_failure_midway_rolls_back_all_tables(
    db_sessions: sessionmaker[Session],
    small_csv: Path,
) -> None:
    """途中の埋め込みバッチで失敗しても先行バッチを残さない。"""

    class FailingEmbedder(FakeEmbedder):
        """最初のバッチ成功後に障害を返すモデル。"""

        def embed_passages(self, texts: List[str]) -> List[List[float]]:
            """二度目以降の推論を失敗させる。"""
            if self.passage_count:
                raise RuntimeError("推論失敗")
            return super().embed_passages(texts)

    with pytest.raises(RuntimeError, match="推論失敗"):
        seed_database(db_sessions, FailingEmbedder(), small_csv, batch_size=1)
    assert set(table_counts(db_sessions).values()) == {0}


def test_crud_http_and_unknown_category_are_atomic(
    db_sessions: sessionmaker[Session],
    seeded: Tuple[ArticleService, FakeEmbedder],
) -> None:
    """CRUDの状態・日本時間・入力エラーと直後の検索反映を保証する。"""
    _, embedder = seeded
    with TestClient(create_app(embedder=embedder, sessions=db_sessions)) as client:
        before = table_counts(db_sessions)
        invalid = client.post("/api/v1/articles", json={**article_input(), "category": "unknown"})
        assert invalid.status_code == 422
        assert invalid.json()["error"]["fields"][0]["name"] == "category"
        assert table_counts(db_sessions) == before
        created = client.post("/api/v1/articles", json=article_input())
        assert created.status_code == 201
        data: Dict[str, Any] = created.json()
        assert data["published_at"].endswith("+09:00")
        assert data["created_at"].endswith("+09:00")
        assert data["updated_at"].endswith("+09:00")
        identifier = data["id"]
        assert client.get(f"/api/v1/articles/{identifier}").json() == data
        updated = client.put(
            f"/api/v1/articles/{identifier}",
            json={**article_input(), "title": "Atomic search visibility"},
        )
        assert updated.status_code == 200
        result = client.get("/api/v1/articles", params={"q": "Atomic search visibility"}).json()
        assert result["items"][0]["id"] == identifier
        assert client.get("/api/v1/categories").status_code == 200
        assert client.get("/api/v1/authors").status_code == 200
        assert client.get("/health/ready").status_code == 200
        assert client.delete(f"/api/v1/articles/{identifier}").status_code == 204
        assert client.get(f"/api/v1/articles/{identifier}").status_code == 404
        assert client.put("/api/v1/articles/99999", json=article_input()).status_code == 404
        assert client.delete("/api/v1/articles/99999").status_code == 404


def test_authors_without_articles_are_not_listed(
    db_sessions: sessionmaker[Session],
    seeded: Tuple[ArticleService, FakeEmbedder],
) -> None:
    """著者一覧には記事のある著者だけが出て、同じ名前の再投稿で戻る。"""
    _, embedder = seeded
    payload = {**article_input(), "author": "Solo Writer"}
    with TestClient(create_app(embedder=embedder, sessions=db_sessions)) as client:

        def names() -> List[str]:
            """著者一覧の名前を読む。"""
            return [item["name"] for item in client.get("/api/v1/authors").json()]

        first = client.post("/api/v1/articles", json=payload).json()
        assert "Solo Writer" in names()
        assert client.delete(f"/api/v1/articles/{first['id']}").status_code == 204
        assert "Solo Writer" not in names()
        assert client.post("/api/v1/articles", json=payload).status_code == 201
        assert "Solo Writer" in names()


def test_listing_filters_paginates_and_keeps_duplicate_counts_global(
    seeded: Tuple[ArticleService, FakeEmbedder],
) -> None:
    """一覧はまとめず、カテゴリと著者で絞り、重複数は全件基準で返す。"""
    service, _ = seeded
    first = service.listing(SearchParams(per_page=2))
    second = service.listing(SearchParams(page=2, per_page=2))
    assert first.total == second.total == 5
    assert [item.id for item in first.items] == [20, 40]
    assert [item.id for item in second.items] == [30, 10]
    result = service.listing(SearchParams(category="DevOps", author="Ito"))
    assert [item.id for item in result.items] == [40, 10, 50]
    assert next(item for item in result.items if item.id == 10).duplicate_count == 1
    assert len(service.duplicates(10).items) == service.detail(10).duplicate_count == 1
    assert service.listing(SearchParams(category="absent")).total == 0
    assert service.listing(SearchParams(page=2147483647)).items == []
    assert all(item.score is None for item in first.items)


def test_keyword_collapses_duplicates_and_prioritizes_all_title_terms(
    seeded: Tuple[ArticleService, FakeEmbedder],
) -> None:
    """全語タイトル一致を優先し、条件内で最も新しい記事を代表にする。"""
    service, _ = seeded
    page = service.listing(SearchParams(q="Docker"))
    assert page.total == 3
    assert [item.id for item in page.items] == [20, 50, 40]
    filtered = service.listing(SearchParams(q="Docker", author="Ito"))
    assert [item.id for item in filtered.items] == [10, 50, 40]
    assert filtered.items[0].duplicate_count == 1
    terms = service.listing(SearchParams(q="Docker　hooks"))
    assert [item.id for item in terms.items] == [50, 40]
    assert service.listing(SearchParams(q="Docker", per_page=1, page=2)).total == 3


def test_keyword_treats_wildcards_and_backslash_literally(
    seeded: Tuple[ArticleService, FakeEmbedder],
) -> None:
    """バックスラッシュ・%・_ はワイルドカードとして解釈しない。"""
    service, _ = seeded
    created = service.save(
        ArticleCreate.model_validate(
            {
                **article_input(),
                "title": r"Literal 100%_\path",
                "content": "x" * 161,
            }
        )
    )
    for query in [r"100%_\path", "%", "_", "\\"]:
        page = service.listing(SearchParams(q=query))
        assert [item.id for item in page.items] == [created.id]
        assert page.items[0].excerpt == "x" * 160 + "…"


class TopicEmbedder(FakeEmbedder):
    """検索条件と共有本文の順位を検証する二方向のモデル。"""

    model_name = "topics@1"

    def embed_query(self, text: str) -> List[float]:
        """Dockerを軸にした検索ベクトルを返す。"""
        return [1.0] + [0.0] * 383

    def embed_passages(self, texts: List[str]) -> List[List[float]]:
        """Dockerの本文を検索に近づけ、それ以外を直交させる。"""
        self.passage_count += len(texts)
        return [
            [1.0, 0.0] + [0.0] * 382 if "Docker" in passage else [0.0, 1.0] + [0.0] * 382
            for passage in texts
        ]


def test_semantic_collapses_filters_and_uses_latest_matching_article(
    db_sessions: sessionmaker[Session],
    small_csv: Path,
) -> None:
    """意味検索は本文単位にまとめ、条件を候補選択と代表選択の両方に掛ける。"""
    embedder = TopicEmbedder()
    seed_database(db_sessions, embedder, small_csv)
    service = ArticleService(db_sessions, embedder)
    result = service.listing(SearchParams(q="コンテナ", mode="semantic"))
    assert result.total == 4
    assert len({item.id for item in result.items}) == 4
    assert result.items[0].id == 20
    assert result.items[0].score == pytest.approx(1.0)
    filtered = service.listing(SearchParams(q="コンテナ", mode="semantic", category="DevOps"))
    assert filtered.total == 3
    assert 10 in [item.id for item in filtered.items] and 20 not in [
        item.id for item in filtered.items
    ]
    assert next(item for item in filtered.items if item.id == 10).duplicate_count == 1
    author = service.listing(SearchParams(q="コンテナ", mode="semantic", author="Tanaka"))
    assert [item.id for item in author.items] == [20]
    empty = service.listing(SearchParams(q="コンテナ", mode="semantic", category="absent"))
    assert empty.total == 0
    page = service.listing(SearchParams(q="コンテナ", mode="semantic", per_page=1, page=5))
    assert page.total == 4 and page.items == []


def test_semantic_caps_total_at_50_before_pagination(
    db_sessions: sessionmaker[Session],
    seeded: Tuple[ArticleService, FakeEmbedder],
) -> None:
    """50件を超える候補でも取得件数とページの基準を50件に固定する。"""
    service, _ = seeded
    for index in range(60):
        service.save(ArticleCreate.model_validate({**article_input(), "title": f"Unique {index}"}))
    result = service.listing(SearchParams(q="topic", mode="semantic", per_page=20, page=3))
    assert result.total == 50 and len(result.items) == 10


def test_shared_document_survives_references_and_disappears_after_last_delete(
    db_sessions: sessionmaker[Session],
    seeded: Tuple[ArticleService, FakeEmbedder],
) -> None:
    """共有本文の更新・削除で他記事の埋め込みを保護し、最後にだけ削除する。"""
    service, embedder = seeded
    original = service.detail(10)
    old_hash = content_hash(original.title, original.content)
    previous = embedder.passage_count
    shared = service.save(
        ArticleCreate(
            title=original.title,
            content=original.content,
            author="New",
            category="DevOps",
        )
    )
    assert embedder.passage_count == previous
    service.update(10, ArticleUpdate.model_validate(article_input()))
    service.delete(20)
    with db_sessions.begin() as session:
        assert session.get(SearchDocument, old_hash) is not None
    service.delete(shared.id)
    with db_sessions.begin() as session:
        assert session.get(SearchDocument, old_hash) is None
        article = session.get(Article, 10)
        assert article is not None
        assert session.get(SearchDocument, article.content_hash) is not None
    service.update(10, ArticleUpdate.model_validate({**article_input(), "title": "Replacement"}))
    with db_sessions.begin() as session:
        assert session.get(SearchDocument, content_hash("Docker", "本文")) is None


def test_model_change_recomputes_existing_document_and_reembed_all_updates_all(
    db_sessions: sessionmaker[Session],
    seeded: Tuple[ArticleService, FakeEmbedder],
) -> None:
    """モデル版の変更時だけ再計算し、一括再生成は全共有本文を更新する。"""
    service, _ = seeded
    original = service.detail(10)
    changed = FakeEmbedder()
    changed.model_name = "fake-e5@2"
    current = ArticleService(db_sessions, changed)
    current.save(
        ArticleCreate(
            title=original.title,
            content=original.content,
            author="New",
            category="DevOps",
        )
    )
    assert changed.passage_count == 1
    assert reembed_all(db_sessions, changed, batch_size=2) == 3
    assert changed.passage_count == 4
    assert reembed_all(db_sessions, changed, batch_size=2) == 0
    assert changed.passage_count == 4
    assert reembed_all(db_sessions, changed, batch_size=2, force=True) == 4
    assert changed.passage_count == 8
    with db_sessions.begin() as session:
        assert set(session.scalars(select(SearchDocument.model_name))) == {"fake-e5@2"}
        assert ArticleRepository(session).document_texts(changed.model_name, "", 10, force=True)


def test_reembed_commits_batches_and_resumes_after_failure_without_open_transaction(
    db_sessions: sessionmaker[Session],
    seeded: Tuple[ArticleService, FakeEmbedder],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """推論中は取引を閉じ、途中失敗後もコミット済みのハッシュ順バッチを再計算しない。"""
    active: Set[Session] = set()
    updated_keys: List[str] = []
    original_update = ArticleRepository.update_document

    def started(session: Session, transaction: SessionTransaction, connection: Connection) -> None:
        """推論時に残っているトランザクションを検出する。"""
        active.add(session)

    def ended(session: Session, transaction: SessionTransaction) -> None:
        """最上位トランザクションの終了を記録する。"""
        if transaction.parent is None:
            active.discard(session)

    def tracked_update(
        repository: ArticleRepository, key: str, vector: List[float], model_name: str
    ) -> int:
        """実際の更新順序を記録する。"""
        updated_keys.append(key)
        return original_update(repository, key, vector, model_name)

    class InterruptedEmbedder(FakeEmbedder):
        """最初のバッチだけ成功させるモデル。"""

        model_name = "fake-e5@resumable"

        def embed_passages(self, texts: List[str]) -> List[List[float]]:
            """推論時の取引がなく、二番目の推論前に先行更新が確定しているか調べる。"""
            assert not active
            if self.passage_count:
                with db_sessions.begin() as session:
                    assert (
                        len(
                            session.scalars(
                                select(SearchDocument).where(
                                    SearchDocument.model_name == self.model_name
                                )
                            ).all()
                        )
                        == 2
                    )
                raise RuntimeError("途中停止")
            return super().embed_passages(texts)

    event.listen(db_sessions, "after_begin", started)
    event.listen(db_sessions, "after_transaction_end", ended)
    monkeypatch.setattr(ArticleRepository, "update_document", tracked_update)
    try:
        with pytest.raises(RuntimeError, match="途中停止"):
            reembed_all(db_sessions, InterruptedEmbedder(), batch_size=2)
        resumed = FakeEmbedder()
        resumed.model_name = InterruptedEmbedder.model_name
        assert reembed_all(db_sessions, resumed, batch_size=2) == 2
        assert resumed.passage_count == 2
        assert len(updated_keys) == 4
        assert updated_keys == sorted(updated_keys)
        assert reembed_all(db_sessions, resumed, batch_size=2) == 0
    finally:
        event.remove(db_sessions, "after_begin", started)
        event.remove(db_sessions, "after_transaction_end", ended)


def test_reembed_does_not_revive_documents_deleted_or_edited_during_inference(
    db_sessions: sessionmaker[Session], seeded: Tuple[ArticleService, FakeEmbedder]
) -> None:
    """推論中にAPIが削除・編集した本文をUPDATEだけで扱い、孤立行を復活させない。"""
    service, _ = seeded
    deleted = service.detail(10)
    edited = service.detail(30)
    removed_keys = {content_hash(data.title, data.content) for data in [deleted, edited]}

    class ConcurrentEmbedder(FakeEmbedder):
        """推論の途中で別トランザクションの記事操作を再現する。"""

        model_name = "fake-e5@concurrent"

        def embed_passages(self, texts: List[str]) -> List[List[float]]:
            """読み出し後の本文を削除・変更してから推論結果を返す。"""
            if not self.passage_count:
                service.delete(10)
                service.delete(20)
                service.update(30, ArticleUpdate.model_validate(article_input()))
            return super().embed_passages(texts)

    reembed_all(db_sessions, ConcurrentEmbedder(), batch_size=4)
    with db_sessions.begin() as session:
        documents = set(session.scalars(select(SearchDocument.content_hash)))
        references = set(session.scalars(select(Article.content_hash)))
    assert documents == references
    assert documents.isdisjoint(removed_keys)


@pytest.mark.parametrize("rows", [[], [csv_row(), []]])
def test_seed_empty_or_blank_csv_does_not_record_an_import(
    db_sessions: sessionmaker[Session], tmp_path: Path, rows: List[List[str]]
) -> None:
    """空のデータや空行を含むCSVでは投入履歴も記事も残さない。"""
    path = tmp_path / "articles.csv"
    path.write_bytes(csv_bytes(rows))
    with pytest.raises(CsvError):
        seed_database(db_sessions, FakeEmbedder(), path)
    assert set(table_counts(db_sessions).values()) == {0}


def test_generate_load_continues_numbering_and_respects_embedding_batch_size(
    db_sessions: sessionmaker[Session],
) -> None:
    """負荷用生成を繰り返しても本文は重ならず、指定サイズで推論する。"""

    class BatchEmbedder(FakeEmbedder):
        """実際に渡された推論バッチの件数を記録する。"""

        def __init__(self) -> None:
            """推論件数とバッチ履歴を初期化する。"""
            super().__init__()
            self.batches: List[int] = []

        def embed_passages(self, texts: List[str]) -> List[List[float]]:
            """バッチサイズを記録して偽のベクトルを返す。"""
            self.batches.append(len(texts))
            return super().embed_passages(texts)

    embedder = BatchEmbedder()
    generate_load(db_sessions, embedder, count=5, batch_size=2)
    generate_load(db_sessions, embedder, count=5, batch_size=2)
    assert table_counts(db_sessions)["articles"] == 10
    assert table_counts(db_sessions)["search_documents"] == 10
    assert embedder.batches == [2, 2, 1, 2, 2, 1]
    with db_sessions.begin() as session:
        articles = session.scalars(select(Article)).all()
        assert len({article.content for article in articles}) == 10
        assert any(article.title.startswith("Load article 9:") for article in articles)


def run_concurrently(first: Callable[[], None], second: Callable[[], None]) -> None:
    """二つのDB操作を別スレッド・別セッションで実行し、両方の結果を確認する。"""
    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(operation) for operation in [first, second]]
        for future in futures:
            future.result(timeout=30)


@pytest.mark.parametrize("first", ["create", "delete"])
def test_concurrent_creation_and_last_deletion_preserve_the_new_reference(
    db_sessions: sessionmaker[Session],
    seeded: Tuple[ArticleService, FakeEmbedder],
    monkeypatch: pytest.MonkeyPatch,
    first: str,
) -> None:
    """最後の参照の削除と同じ本文の作成が競合しても、新しい記事と本文を残す。"""
    service, _ = seeded
    service.delete(20)
    original = service.detail(10)
    data = ArticleCreate(
        title=original.title,
        content=original.content,
        author=original.author,
        category=original.category,
    )
    gate = Barrier(2)
    first_done = Event()
    cleanup = ArticleRepository.cleanup_document
    upsert = ArticleRepository.upsert_document

    def synchronized_cleanup(repository: ArticleRepository, key: str) -> None:
        """削除が共有本文のロックへ到達する時点をそろえる。"""
        gate.wait(timeout=10)
        if first == "create":
            assert first_done.wait(timeout=10)
        cleanup(repository, key)
        if first == "delete":
            first_done.set()

    def synchronized_upsert(
        repository: ArticleRepository, key: str, vector: List[float], model_name: str
    ) -> None:
        """作成側を削除の前後それぞれで共有本文に競合させる。"""
        gate.wait(timeout=10)
        if first == "delete":
            assert first_done.wait(timeout=10)
        upsert(repository, key, vector, model_name)
        if first == "create":
            first_done.set()

    def create() -> None:
        """削除と同じ本文を別の記事として保存する。"""
        service.save(data)

    monkeypatch.setattr(ArticleRepository, "cleanup_document", synchronized_cleanup)
    monkeypatch.setattr(ArticleRepository, "upsert_document", synchronized_upsert)
    run_concurrently(lambda: service.delete(10), create)
    with db_sessions.begin() as session:
        key = content_hash(original.title, original.content)
        assert len(session.scalars(select(Article).where(Article.content_hash == key)).all()) == 1
        assert session.get(SearchDocument, key) is not None


def test_concurrent_deletion_of_shared_articles_removes_only_unreferenced_document(
    db_sessions: sessionmaker[Session],
    seeded: Tuple[ArticleService, FakeEmbedder],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """同じ本文を持つ最後の2記事を並行削除しても参照も孤立した本文も残さない。"""
    service, _ = seeded
    original = service.detail(10)
    gate = Barrier(2)
    cleanup = ArticleRepository.cleanup_document

    def synchronized_cleanup(repository: ArticleRepository, key: str) -> None:
        """両方が記事の削除を終えてから本文をロックする。"""
        gate.wait(timeout=10)
        cleanup(repository, key)

    monkeypatch.setattr(ArticleRepository, "cleanup_document", synchronized_cleanup)
    run_concurrently(lambda: service.delete(10), lambda: service.delete(20))
    with db_sessions.begin() as session:
        assert session.get(SearchDocument, content_hash(original.title, original.content)) is None
        assert session.get(Article, 10) is None
        assert session.get(Article, 20) is None
        assert len(session.scalars(select(SearchDocument)).all()) == 3


def test_concurrent_swapped_updates_retry_deadlock_and_preserve_both_documents(
    db_sessions: sessionmaker[Session],
    seeded: Tuple[ArticleService, FakeEmbedder],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A→BとB→Aを同時保存し、デッドロック後も両記事と共有本文が整合する。"""
    service, _ = seeded
    service.delete(20)
    first, second = service.detail(10), service.detail(30)
    first_data = ArticleUpdate.model_validate(
        {
            **article_input(),
            "title": second.title,
            "content": second.content,
            "author": "Ito",
        }
    )
    second_data = ArticleUpdate.model_validate(
        {
            **article_input(),
            "title": first.title,
            "content": first.content,
            "author": "Ito",
        }
    )
    gate = Barrier(2)
    seen: Set[int] = set()
    mutex = Lock()
    upsert = ArticleRepository.upsert_document
    attempts: List[str] = []

    def synchronized_upsert(
        repository: ArticleRepository, key: str, vector: List[float], model_name: str
    ) -> None:
        """最初の試行では両方が移動先の行をロックしてから記事を更新する。"""
        upsert(repository, key, vector, model_name)
        with mutex:
            attempts.append(key)
            initial = get_ident() not in seen
            seen.add(get_ident())
        if initial:
            gate.wait(timeout=10)

    monkeypatch.setattr(ArticleRepository, "upsert_document", synchronized_upsert)

    def update_first() -> None:
        """Aの記事をBの本文へ更新する。"""
        service.update(first.id, first_data)

    def update_second() -> None:
        """Bの記事をAの本文へ更新する。"""
        service.update(second.id, second_data)

    run_concurrently(update_first, update_second)
    assert len(attempts) >= 3
    assert service.detail(10).content == second.content
    assert service.detail(30).content == first.content
    with db_sessions.begin() as session:
        assert session.get(SearchDocument, content_hash(first.title, first.content)) is not None
        assert session.get(SearchDocument, content_hash(second.title, second.content)) is not None
        assert set(session.scalars(select(SearchDocument.content_hash))) == set(
            session.scalars(select(Article.content_hash))
        )
