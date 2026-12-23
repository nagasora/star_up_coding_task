"""固定版 E5 の出力と提供 CSV の日本語検索品質を確認する。"""

import os
from collections.abc import Iterator
from pathlib import Path
from typing import List

import numpy as np
import pytest
from sqlalchemy import Engine, text

from app.core.database import session_factory
from app.core.schemas import SearchParams
from app.embedding.onnx import OnnxEmbedder
from app.services.articles import ArticleService
from app.services.importing import seed_database

pytestmark = pytest.mark.model


@pytest.fixture(scope="module")
def onnx_embedder() -> OnnxEmbedder:
    """明示されたローカルファイルだけで推論する。"""
    directory = os.environ.get("MODEL_DIR")
    if not directory:
        pytest.skip("MODEL_DIR が未設定です。")
    return OnnxEmbedder(directory)


def test_real_model_dimension_norm_and_batch_padding(onnx_embedder: OnnxEmbedder) -> None:
    """実モデルが384次元の単位ベクトルを返し、パディングの影響を受けない。"""
    assert onnx_embedder.model_name.endswith("@614241f622f53c4eeff9890bdc4f31cfecc418b3")
    texts = ["Dockerの監視", "ReactのコンポーネントとHooksについて説明してください。"]
    vectors = np.asarray(onnx_embedder.embed_passages(texts))
    assert vectors.shape == (2, 384)
    np.testing.assert_allclose(np.linalg.norm(vectors, axis=1), [1, 1], atol=1e-5)
    alone = onnx_embedder.embed_passages([texts[0]])[0]
    np.testing.assert_allclose(alone, vectors[0], atol=1e-5)
    query = onnx_embedder.embed_query("コンテナの監視")
    assert len(query) == 384 and np.isfinite(query).all()
    assert np.linalg.norm(query) == pytest.approx(1.0, abs=1e-5)
    assert onnx_embedder.embed_passages([]) == []


@pytest.fixture(scope="module")
def model_dataset(
    onnx_embedder: OnnxEmbedder,
    test_engine: Engine,
    csv_path: Path,
) -> Iterator[ArticleService]:
    """専用DBへ提供CSV全件を実モデルで投入し、質問間で再利用する。"""

    def clear() -> None:
        """実モデル試験のデータを他の結合試験へ残さない。"""
        with test_engine.begin() as connection:
            connection.execute(
                text(
                    "TRUNCATE articles, search_documents, authors, categories, data_imports "
                    "RESTART IDENTITY CASCADE"
                )
            )

    clear()
    sessions = session_factory(test_engine)
    try:
        assert seed_database(sessions, onnx_embedder, csv_path) == 1000
        with test_engine.connect() as connection:
            assert connection.execute(text("SELECT count(*) FROM search_documents")).scalar() == 449
        yield ArticleService(sessions, onnx_embedder)
    finally:
        clear()


@pytest.mark.integration
@pytest.mark.parametrize(
    "question,technologies,theme",
    [
        ("コンテナの監視", ["Docker", "Kubernetes"], None),
        ("ReactのコンポーネントとHooks", ["React"], "Component architecture and hooks efficiency"),
        ("検索拡張生成のパイプライン", [], "Retrieval augmented generation (rag) pipelines"),
        ("認証と認可の仕組み", [], "Robust authentication and authorization flows"),
        (
            "PostgreSQLのデータベース設計とクエリの最適化",
            ["PostgreSQL"],
            "Database schema design and query optimization",
        ),
        (
            "Redisでアクセス集中時の分散キャッシュを作る",
            ["Redis"],
            "Distributed caching strategies for high traffic",
        ),
        (
            "Terraformによるクラウドインフラのコード化",
            ["Terraform"],
            "Infrastructure as code for scalable cloud resources",
        ),
        (
            "Next.jsでサーバーサイドレンダリングと静的サイト生成",
            ["Next.js"],
            "Server-side rendering and static site generation",
        ),
    ],
)
def test_japanese_questions_find_expected_technology_and_theme_in_top_five(
    model_dataset: ArticleService,
    question: str,
    technologies: List[str],
    theme: str | None,
) -> None:
    """日本語8問の上位5件に指定の技術とテーマを同時に含む記事が入る。"""
    result = model_dataset.listing(SearchParams(q=question, mode="semantic", per_page=5))
    titles = [item.title for item in result.items]
    assert any(
        (not technologies or any(f" {technology}:" in title for technology in technologies))
        and (theme is None or title.endswith(": " + theme))
        for title in titles
    ), f"質問={question!r}, 上位5件={titles!r}"
