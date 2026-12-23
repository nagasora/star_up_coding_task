"""性能測定用の合成記事を追加するコマンド。"""

import argparse
import logging

from app.core.database import build_engine, session_factory
from app.core.settings import Settings
from app.embedding.onnx import OnnxEmbedder
from app.services.maintenance import generate_load


def main() -> None:
    """指定件数の一意な本文を持つ記事を追加する。"""
    parser = argparse.ArgumentParser(description="性能測定用の記事を追加します。")
    parser.add_argument("--count", type=int, default=10000)
    args = parser.parse_args()
    if args.count < 1:
        parser.error("--count は1以上にしてください。")
    settings = Settings()
    logging.basicConfig(level=settings.log_level)
    engine = build_engine(settings.database_url)
    try:
        generate_load(
            session_factory(engine),
            OnnxEmbedder(settings.model_dir, settings.embedding_batch_size),
            args.count,
            settings.embedding_batch_size,
        )
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
