"""依存を差し替えられる FastAPI の起動点。"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI
from sqlalchemy.orm import Session, sessionmaker

from app.api.errors import install_handlers
from app.api.routes import router
from app.core.database import build_engine, session_factory
from app.core.logging import RequestLogMiddleware
from app.core.settings import Settings
from app.embedding.base import Embedder

logger = logging.getLogger(__name__)


def create_app(
    settings: Optional[Settings] = None,
    embedder: Optional[Embedder] = None,
    sessions: Optional[sessionmaker[Session]] = None,
) -> FastAPI:
    """テスト時はモデルと DB を明示的に注入できる。"""
    config = settings or Settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        """モデルを一度だけ読み込み、所有する接続を終了時に片付ける。"""
        logging.basicConfig(level=config.log_level)
        engine = None
        if sessions is None:
            engine = build_engine(config.database_url)
            application.state.sessions = session_factory(engine)
        else:
            application.state.sessions = sessions
        application.state.embedder = embedder
        if embedder is None:
            try:
                from app.embedding.onnx import OnnxEmbedder

                application.state.embedder = OnnxEmbedder(
                    config.model_dir, config.embedding_batch_size
                )
            except Exception:
                logger.exception("モデルを読み込めませんでした。")
        try:
            yield
        finally:
            if engine is not None:
                engine.dispose()

    application = FastAPI(title="TechInsight API", version="0.1.0", lifespan=lifespan)
    application.add_middleware(RequestLogMiddleware)
    install_handlers(application)
    application.include_router(router)
    return application


app = create_app()
