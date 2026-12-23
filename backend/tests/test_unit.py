"""DB とモデルを使わず入力・正規化・HTTP の契約を確認する。"""

import math
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, List, cast

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError

from app.api.routes import get_service
from app.core.content import content_hash, escape_like, keyword_terms, passage_text
from app.core.database import build_engine, session_factory
from app.core.schemas import JST, ArticleCreate, ArticleUpdate, SearchParams
from app.embedding.fake import FakeEmbedder
from app.main import create_app
from app.services.articles import ArticleService, retry_deadlocks
from app.services.importing import CsvError, parse_csv
from app.services.maintenance import synthetic_articles
from tests.helpers import article_input, csv_bytes, csv_row


def test_provided_csv_has_1000_articles_and_449_documents(csv_path: Path) -> None:
    """提供データを API 規則で受理し、本文449種類と日本時間を保持する。"""
    rows = parse_csv(csv_path.read_bytes())
    assert len(rows) == 1000
    assert len({content_hash(row.data.title, row.data.content) for row in rows}) == 449
    assert rows[0].data.published_at.tzinfo == JST


@pytest.mark.parametrize(
    "field,value",
    [
        ("title", " "),
        ("title", "a" * 201),
        ("content", ""),
        ("content", "a" * 20001),
        ("author", "a" * 101),
        ("category", "a" * 51),
        ("published_at", "2026-12-22T10:00:00"),
        ("published_at", "9999-12-31T23:59:59+00:00"),
        ("title", "x\x00"),
        ("content", "x\x00"),
        ("author", "x\x00"),
        ("category", "x\x00"),
        ("title", "\ud800"),
    ],
)
def test_article_input_rejects_invalid_values(field: str, value: str) -> None:
    """文字数・タイムゾーン・DB非対応文字を保存前に拒否する。"""
    with pytest.raises(ValidationError):
        ArticleCreate.model_validate({**article_input(), field: value})


def test_create_defaults_timestamp_and_update_requires_it() -> None:
    """作成の日時は省略でき、更新の日時は必須とする。"""
    data = article_input()
    data.pop("published_at")
    assert ArticleCreate.model_validate(data).published_at.tzinfo is not None
    with pytest.raises(ValidationError):
        ArticleUpdate.model_validate(data)
    assert ArticleCreate.model_validate(data).title == "Docker"
    assert ArticleCreate.model_validate({**data, "content": "  "}).content == "  "


@pytest.mark.parametrize("identifier", ["0", "-1", "abc", "1.5", "9223372036854775807"])
def test_csv_invalid_id_reports_line_number(identifier: str) -> None:
    """CSVの不正IDは2行目の理由として報告する。"""
    with pytest.raises(CsvError, match="2行目:.*id"):
        parse_csv(csv_bytes([csv_row(identifier)]))


def test_csv_duplicate_id_reports_the_later_line() -> None:
    """後から現れた重複 ID の物理行番号を報告する。"""
    with pytest.raises(CsvError, match="3行目:.*重複"):
        parse_csv(csv_bytes([csv_row(), csv_row()]))


@pytest.mark.parametrize(
    "column,value",
    [
        (1, ""),
        (2, "\x00"),
        (3, "a" * 101),
        (4, "a" * 51),
        (5, "2025-99-02 03:04:05"),
        (5, "2025-01-02T03:04:05"),
    ],
)
def test_csv_invalid_fields_report_line_number(column: int, value: str) -> None:
    """CSVでもAPIと同じ制約と日時書式を適用する。"""
    row = csv_row()
    row[column] = value
    with pytest.raises(CsvError, match="2行目"):
        parse_csv(csv_bytes([row]))


def test_csv_reports_header_encoding_and_column_errors() -> None:
    """列名・列数・UTF-8の不正を行番号とともに拒否する。"""
    for raw, line in [
        (b"wrong,header\n", 1),
        (b"\xff", 1),
        (csv_bytes([csv_row()[:-1]]), 2),
        (csv_bytes([csv_row() + ["x"]]), 2),
    ]:
        with pytest.raises(CsvError, match=f"{line}行目"):
            parse_csv(raw)


def test_csv_multiline_field_keeps_physical_line_numbers() -> None:
    """複数行の本文の後にある不正行の開始行を示す。"""
    first = csv_row()
    first[2] = "一行目\n二行目"
    with pytest.raises(CsvError, match="4行目"):
        parse_csv(csv_bytes([first, csv_row("0")]))


def test_hash_like_escape_and_unicode_whitespace() -> None:
    """結合本文の外側だけを除去し、検索の特殊文字を無効にする。"""
    assert passage_text(" title", "content ") == "title\ncontent"
    assert content_hash(" title", "content ") == content_hash("title", "content")
    assert content_hash("title", " content") != content_hash("title", "content")
    assert len(content_hash("title", "content")) == 64
    assert escape_like(r"a\b%_") == r"a\\b\%\_"
    assert keyword_terms("Docker　React\tHooks") == ["Docker", "React", "Hooks"]
    assert SearchParams(q="　 ").q is None
    assert SearchParams(q=" " * 500).q is None
    assert SearchParams(q="  " + "x" * 200 + "  ").q == "x" * 200
    assert SearchParams(q=" x ").q == "x"


def test_fake_embedder_is_deterministic_normalized_and_prefix_specific() -> None:
    """偽モデルは384次元の単位ベクトルを安定して返す。"""
    first, second = FakeEmbedder(), FakeEmbedder()
    vector = first.embed_query("日本語")
    assert vector == second.embed_query("日本語")
    assert len(vector) == 384
    assert math.isclose(sum(value * value for value in vector), 1)
    assert vector != first.embed_passages(["日本語"])[0]
    assert first.embed_passages([]) == []


def test_synthetic_articles_are_unique_and_reproducible() -> None:
    """負荷用記事の本文は全件異なり、固定シードで再現する。"""
    first, second = synthetic_articles(100), synthetic_articles(100)
    assert first == second
    assert len({data.content for data in first}) == 100
    following = synthetic_articles(100, offset=100)
    assert {data.content for data in first}.isdisjoint(data.content for data in following)


@pytest.fixture()
def unit_client() -> TestClient:
    """接続を必要としない API の検証用クライアントを作る。"""
    application = create_app(
        embedder=FakeEmbedder(), sessions=session_factory(create_engine("sqlite://"))
    )
    return TestClient(application)


@pytest.mark.parametrize(
    "method,path,body,status,code",
    [
        ("GET", "/absent", None, 404, "not_found"),
        ("POST", "/health/live", None, 405, "method_not_allowed"),
        ("POST", "/api/v1/articles", {}, 422, "validation_error"),
        (
            "POST",
            "/api/v1/articles",
            {**article_input(), "content": "a\x00"},
            422,
            "validation_error",
        ),
        ("GET", "/api/v1/articles?q=%00", None, 422, "validation_error"),
        ("GET", "/api/v1/articles?author=%00", None, 422, "validation_error"),
        ("GET", "/api/v1/articles?page=999999999999999999999", None, 422, "validation_error"),
        ("GET", "/api/v1/articles/999999999999999999999", None, 422, "validation_error"),
        ("GET", "/api/v1/articles/0", None, 422, "validation_error"),
        ("GET", "/api/v1/articles/invalid", None, 422, "validation_error"),
    ],
)
def test_error_envelope_and_request_id(
    unit_client: TestClient, method: str, path: str, body: Any, status: int, code: str
) -> None:
    """不正入力・未知パス・405を共通形式で返し、リクエストIDを引き継ぐ。"""
    with unit_client as client:
        response = client.request(method, path, json=body, headers={"X-Request-ID": "test-123"})
    assert response.status_code == status
    assert response.headers["X-Request-ID"] == "test-123"
    error = response.json()["error"]
    assert set(error) == {"code", "message", "fields"}
    assert error["code"] == code
    assert all(any(ord(char) > 127 for char in field["message"]) for field in error["fields"])


def test_request_id_invalid_value_is_replaced_and_logs_exclude_query(
    unit_client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    """不正なIDを生成し直し、アクセスログに検索語を含めない。"""
    with caplog.at_level("INFO", logger="techinsight.access"), unit_client as client:
        response = client.get("/health/live?q=secret-search", headers={"X-Request-ID": "x" * 65})
    assert response.status_code == 200
    assert response.headers["X-Request-ID"] != "x" * 65
    access = [record.message for record in caplog.records if record.name == "techinsight.access"]
    assert len(access) == 1 and "method=GET" in access[0] and "status=200" in access[0]
    assert "secret-search" not in access[0]


def test_internal_error_is_hidden(
    unit_client: TestClient,
) -> None:
    """500の詳細を応答に出さず、失敗応答にもIDを付ける。"""

    def broken_service() -> ArticleService:
        """予期しない内部障害を再現する。"""
        raise RuntimeError("private diagnostic")

    cast(FastAPI, unit_client.app).dependency_overrides[get_service] = broken_service
    with unit_client as client:
        response = client.get("/api/v1/articles")
    assert response.status_code == 500
    assert "private diagnostic" not in response.text
    assert response.json()["error"]["code"] == "internal_error"
    assert response.headers["X-Request-ID"]


@pytest.mark.parametrize("model_missing", [False, True])
def test_dependency_failures_return_503_with_request_id(
    unit_client: TestClient,
    model_missing: bool,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """DB接続障害とモデル未準備は500にせず503の共通形式で返す。"""

    def failed_database() -> ArticleService:
        """接続エラーだけをモデルとDBなしで再現する。"""
        raise OperationalError(
            "SELECT private-query",
            {"body": "private-content"},
            ConnectionError("private connection details"),
            hide_parameters=True,
        )

    application = cast(FastAPI, unit_client.app)
    with unit_client as client:
        if model_missing:
            application.state.embedder = None
        else:
            application.dependency_overrides[get_service] = failed_database
        response = client.get("/api/v1/articles", headers={"X-Request-ID": "db-failure-123"})
        if model_missing:
            assert client.get("/health/ready").status_code == 503
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "unavailable"
    assert response.headers["X-Request-ID"]
    if not model_missing:
        assert "request_id=db-failure-123" in caplog.text
        assert "exception=OperationalError cause=ConnectionError" in caplog.text
        assert "private" not in caplog.text


def test_connection_failure_log_keeps_the_reason(
    unit_client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    """接続段階の失敗は、原因の文言をログに残して区別できるようにする。"""

    def refused() -> ArticleService:
        """接続拒否を DB なしで再現する。"""
        raise OperationalError("SELECT 1", None, psycopg.OperationalError("connection refused"))

    cast(FastAPI, unit_client.app).dependency_overrides[get_service] = refused
    with unit_client as client:
        assert client.get("/api/v1/articles").status_code == 503
    assert "detail='connection refused'" in caplog.text


@pytest.mark.parametrize(
    "timestamp",
    [
        1735000000,
        1735000000.5,
        True,
        None,
        "1735000000",
        "1735000000.5",
        "2026-12-22",
        "2026-12-22 10:00:00+09:00",
    ],
)
def test_api_timestamp_requires_iso_string(unit_client: TestClient, timestamp: Any) -> None:
    """数値・数字だけの文字列・ISO形式以外の日付はAPIで422にする。"""
    with unit_client as client:
        response = client.post(
            "/api/v1/articles", json={**article_input(), "published_at": timestamp}
        )
    assert response.status_code == 422
    assert response.json()["error"]["fields"][0] == {
        "name": "published_at",
        "message": "タイムゾーン付きの ISO 8601 文字列で入力してください。",
    }


def test_csv_datetime_and_api_iso_timestamp_remain_supported() -> None:
    """CSV由来のdatetimeとUTC付きISO文字列は同じ日本時間に変換する。"""
    timestamp = datetime(2026, 12, 22, 10, tzinfo=JST)
    for value in [timestamp, "2026-12-22T01:00:00Z"]:
        data = ArticleCreate.model_validate({**article_input(), "published_at": value})
        assert data.published_at == timestamp
        assert data.published_at.tzinfo == JST


@pytest.mark.parametrize(
    "raw",
    [
        b"\xff",
        b'{"title":',
        b"[" * (sys.getrecursionlimit() + 100) + b"]" * (sys.getrecursionlimit() + 100),
    ],
)
def test_bad_json_is_422_without_exposing_character_offset(
    unit_client: TestClient, raw: bytes
) -> None:
    """UTF-8不正・壊れたJSON・深すぎるJSONを項目bodyの422として返す。"""
    with unit_client as client:
        response = client.post(
            "/api/v1/articles",
            content=raw,
            headers={"Content-Type": "application/json", "X-Request-ID": "bad-json-123"},
        )
    assert response.status_code == 422
    assert response.headers["X-Request-ID"] == "bad-json-123"
    assert response.json()["error"]["code"] == "validation_error"
    assert [field["name"] for field in response.json()["error"]["fields"]] == ["body"]


@pytest.mark.parametrize(
    "field,limit", [("title", 200), ("content", 20000), ("author", 100), ("category", 50)]
)
@pytest.mark.parametrize("too_long", [False, True])
def test_text_length_errors_show_both_limits(
    unit_client: TestClient, field: str, limit: int, too_long: bool
) -> None:
    """文字列項目の上限超過・空文字には項目ごとの最小最大文字数を示す。"""
    with unit_client as client:
        response = client.post(
            "/api/v1/articles",
            json={**article_input(), field: "x" * (limit + 1) if too_long else ""},
        )
    assert response.status_code == 422
    assert response.json()["error"]["fields"] == [
        {"name": field, "message": f"1〜{limit} 文字で入力してください。"}
    ]


@pytest.mark.parametrize(
    "query,field,message",
    [
        ("q=" + "x" * 201, "q", "0〜200 文字で入力してください。"),
        ("per_page=101", "per_page", "1〜100 の整数で入力してください。"),
        ("page=0", "page", "1〜2147483647 の整数で入力してください。"),
        ("author=%00", "author", "使用できない文字が含まれています。"),
    ],
)
def test_query_errors_show_limits_or_original_japanese_reason(
    unit_client: TestClient, query: str, field: str, message: str
) -> None:
    """検索条件の上下限と独自バリデータの日本語の理由を失わない。"""
    with unit_client as client:
        response = client.get("/api/v1/articles?" + query)
    assert response.status_code == 422
    assert response.json()["error"]["fields"] == [{"name": field, "message": message}]


def test_access_log_escapes_path_control_characters(
    unit_client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    """改行・NUL・ESCを含むパスでもアクセスログは一行のままにする。"""
    with caplog.at_level("INFO", logger="techinsight.access"), unit_client as client:
        response = client.get("/missing%0Aforged%0D%00%1B")
    assert response.status_code == 404
    records = [record.message for record in caplog.records if record.name == "techinsight.access"]
    assert len(records) == 1
    assert not any(ord(char) < 32 or ord(char) == 127 for char in records[0])
    assert "\\nforged\\r\\u0000\\u001b" in records[0]


@pytest.mark.parametrize(
    "rows,line,reason",
    [
        ([], 2, "1件以上"),
        ([[]], 2, "空行"),
        ([csv_row(), []], 3, "空行"),
        ([[], csv_row("0")], 2, "空行"),
    ],
)
def test_csv_rejects_blank_rows_and_empty_dataset(
    rows: List[List[str]], line: int, reason: str
) -> None:
    """空行を読み飛ばさず、ヘッダーのみのCSVも投入前に拒否する。"""
    with pytest.raises(CsvError, match=f"{line}行目:.*{reason}"):
        parse_csv(csv_bytes(rows))


def test_csv_blank_line_after_multiline_content_keeps_physical_number() -> None:
    """引用符内の空行は本文として保持し、後続の空行を正しい行番号で拒否する。"""
    row = csv_row()
    row[2] = "一行目\n\n三行目"
    assert parse_csv(csv_bytes([row]))[0].data.content == row[2]
    with pytest.raises(CsvError, match="5行目:.*空行"):
        parse_csv(csv_bytes([row, [], csv_row("2")]))


def test_engine_hides_parameter_values_from_database_errors() -> None:
    """SQLAlchemyの診断文字列へ本文のバインド値を出さない。"""
    engine = build_engine("sqlite://")
    try:
        with engine.connect() as connection, pytest.raises(OperationalError) as caught:
            connection.execute(text("SELECT :body FROM missing"), {"body": "private-content"})
        assert engine.hide_parameters
        assert "private-content" not in str(caught.value)
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    "state,failures,expected_calls",
    [
        ("40P01", 1, 2),
        ("40P01", 2, 3),
        ("40P01", 3, 3),
        ("40001", 1, 1),
        ("08006", 1, 1),
    ],
)
def test_only_deadlocks_retry_up_to_three_transactions(
    state: str, failures: int, expected_calls: int
) -> None:
    """デッドロックだけを最大3回試し、それ以外のDB障害は一度で返す。"""

    class DatabaseFailure(Exception):
        """再試行を判断するSQLSTATEを持つDB例外。"""

        sqlstate = state

    calls = 0

    @retry_deadlocks
    def operation() -> int:
        """指定回数だけDBエラーを再現する。"""
        nonlocal calls
        calls += 1
        if calls <= failures:
            raise OperationalError("", {}, DatabaseFailure())
        return calls

    if state == "40P01" and failures < 3:
        assert operation() == expected_calls
    else:
        with pytest.raises(OperationalError):
            operation()
    assert calls == expected_calls
