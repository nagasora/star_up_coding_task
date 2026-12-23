"""初回 CSV 投入コマンド。"""

import logging
from pathlib import Path

from app.core.database import build_engine, session_factory
from app.core.settings import Settings
from app.embedding.onnx import OnnxEmbedder
from app.services.importing import seed_database


def main() -> None:
    """設定された CSV を一度だけ投入する。"""
    settings = Settings()
    logging.basicConfig(level=settings.log_level)
    engine = build_engine(settings.database_url)
    try:
        seed_database(
            session_factory(engine),
            lambda: OnnxEmbedder(settings.model_dir, settings.embedding_batch_size),
            Path(settings.csv_path),
            settings.embedding_batch_size,
        )
    except Exception as exc:
        logging.getLogger(__name__).error("初回投入に失敗しました: %s", exc)
        raise SystemExit(1) from exc
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
