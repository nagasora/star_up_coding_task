"""すべての本文の埋め込みを作り直すコマンド。"""

import argparse
import logging

from app.core.database import build_engine, session_factory
from app.core.settings import Settings
from app.embedding.onnx import OnnxEmbedder
from app.services.maintenance import reembed_all


def main() -> None:
    """未更新の本文を更新し、指定時だけ同じモデルでも再生成する。"""
    parser = argparse.ArgumentParser(description="現在のモデルへ埋め込みを更新します。")
    parser.add_argument("--force", action="store_true", help="同じモデルの本文も再生成する")
    args = parser.parse_args()
    settings = Settings()
    logging.basicConfig(level=settings.log_level)
    engine = build_engine(settings.database_url)
    try:
        reembed_all(
            session_factory(engine),
            OnnxEmbedder(settings.model_dir, settings.embedding_batch_size),
            settings.embedding_batch_size,
            force=args.force,
        )
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
