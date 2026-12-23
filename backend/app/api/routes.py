"""業務処理へ入力を渡す同期 HTTP エンドポイント。"""

from typing import Annotated, Dict, List, Optional, cast

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from sqlalchemy.orm import Session, sessionmaker

from app.core.errors import unavailable
from app.core.schemas import (
    MAX_ID,
    ArticleCreate,
    ArticleDetail,
    ArticlePage,
    ArticleUpdate,
    DuplicatePage,
    ErrorResponse,
    NamedItem,
    SearchParams,
)
from app.embedding.base import Embedder
from app.services.articles import ArticleService
from app.services.health import check_ready

router = APIRouter(
    responses={
        404: {"model": ErrorResponse},
        405: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
        500: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    }
)
ArticleId = Annotated[int, Path(ge=1, le=MAX_ID)]


def get_service(request: Request) -> ArticleService:
    """起動時に確定した DB とモデルを注入する。"""
    embedder = cast(Optional[Embedder], request.app.state.embedder)
    if embedder is None:
        raise unavailable()
    return ArticleService(request.app.state.sessions, embedder)


Service = Annotated[ArticleService, Depends(get_service)]


@router.get("/health/live")
def live() -> Dict[str, str]:
    """モデルや DB に依存せず生存を返す。"""
    return {"status": "ok"}


@router.get("/health/ready")
def ready(request: Request) -> Dict[str, str]:
    """起動時のモデル読み込みと DB の疎通を確認する。"""
    check_ready(
        cast(sessionmaker[Session], request.app.state.sessions),
        cast(Optional[Embedder], request.app.state.embedder),
    )
    return {"status": "ready"}


@router.get("/api/v1/articles", response_model=ArticlePage)
def list_articles(params: Annotated[SearchParams, Query()], service: Service) -> ArticlePage:
    """絞り込みと検索結果のページを返す。"""
    return service.listing(params)


@router.get("/api/v1/articles/{id}", response_model=ArticleDetail)
def get_article(id: ArticleId, service: Service) -> ArticleDetail:
    """記事の全文を返す。"""
    return service.detail(id)


@router.get("/api/v1/articles/{id}/duplicates", response_model=DuplicatePage)
def get_duplicates(id: ArticleId, service: Service) -> DuplicatePage:
    """同じ内容の別記事を新しい順で返す。"""
    return service.duplicates(id)


@router.post("/api/v1/articles", response_model=ArticleDetail, status_code=201)
def create_article(data: ArticleCreate, service: Service) -> ArticleDetail:
    """検索へ即座に反映される記事を作る。"""
    return service.save(data)


@router.put("/api/v1/articles/{id}", response_model=ArticleDetail)
def update_article(id: ArticleId, data: ArticleUpdate, service: Service) -> ArticleDetail:
    """記事の全入力項目を更新する。"""
    return service.update(id, data)


@router.delete("/api/v1/articles/{id}", status_code=204)
def delete_article(id: ArticleId, service: Service) -> Response:
    """記事を物理削除する。"""
    service.delete(id)
    return Response(status_code=204)


@router.get("/api/v1/categories", response_model=List[NamedItem])
def get_categories(service: Service) -> List[NamedItem]:
    """登録済みのカテゴリを返す。"""
    return service.names("categories")


@router.get("/api/v1/authors", response_model=List[NamedItem])
def get_authors(service: Service) -> List[NamedItem]:
    """記事のある著者を返す。"""
    return service.names("authors")
