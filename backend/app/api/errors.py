"""エラー応答と検証メッセージを統一する。"""

import logging
from typing import Any, Dict

import psycopg
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DisconnectionError, InterfaceError, OperationalError
from sqlalchemy.exc import TimeoutError as DatabaseTimeoutError
from starlette.exceptions import HTTPException

from app.core.errors import AppError, error_response, unavailable

logger = logging.getLogger(__name__)
TEXT_LIMITS = {"title": 200, "content": 20000, "author": 100, "category": 50, "q": 200}
NUMBER_LIMITS = {"page": (1, 2147483647), "per_page": (1, 100), "id": (1, 9223372036854775807)}


def validation_message(error: Dict[str, Any]) -> str:
    """ライブラリ由来の英語を入力者向けの日本語へ変換する。"""
    kind = error["type"]
    context = error.get("ctx", {})
    name = str(error.get("loc", [""])[-1])
    if kind == "missing":
        return "必須項目です。"
    if kind in {"string_too_short", "string_too_long"}:
        minimum = 0 if name == "q" else 1
        maximum = TEXT_LIMITS.get(name, context.get("max_length", context.get("min_length")))
        return f"{minimum}〜{maximum} 文字で入力してください。"
    if kind == "timezone_aware":
        return "タイムゾーン付きの日時を入力してください。"
    if kind == "literal_error":
        return "指定できる値から選んでください。"
    if kind.startswith("int_"):
        return "整数で入力してください。"
    if kind in {"greater_than_equal", "less_than_equal", "greater_than", "less_than"}:
        if name in NUMBER_LIMITS:
            minimum, maximum = NUMBER_LIMITS[name]
            return f"{minimum}〜{maximum} の整数で入力してください。"
        return "指定できる数値の範囲を確認してください。"
    if kind == "value_error":
        return str(context.get("error", "入力内容を確認してください。"))
    if kind.startswith("datetime"):
        return "タイムゾーン付きの正しい日時を入力してください。"
    if kind == "extra_forbidden":
        return "指定できない項目です。"
    if kind == "json_invalid":
        return "正しいJSONを送信してください。"
    return "入力形式を確認してください。"


def install_handlers(app: FastAPI) -> None:
    """想定内の失敗を共通形式に変換する。"""

    @app.exception_handler(AppError)
    async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
        """業務上のエラーをそのまま公開する。"""
        return error_response(exc)

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        """入力値そのものをエラー本文へ反射しない。"""
        fields = [
            {
                "name": "body"
                if error["type"] == "json_invalid"
                else ".".join(
                    str(part) for part in error["loc"] if part not in {"body", "query", "path"}
                )
                or "body",
                "message": validation_message(error),
            }
            for error in exc.errors()
        ]
        return error_response(
            AppError(422, "validation_error", "入力内容を確認してください。", fields)
        )

    @app.exception_handler(HTTPException)
    async def http_error_handler(request: Request, exc: HTTPException) -> JSONResponse:
        """未知のパスや許可されないメソッドにも同じ形式を使う。"""
        if exc.status_code == 400:
            error = AppError(
                422,
                "validation_error",
                "入力内容を確認してください。",
                [{"name": "body", "message": "正しい UTF-8 の JSON を送信してください。"}],
            )
        elif exc.status_code == 404:
            error = AppError(404, "not_found", "指定されたパスが見つかりません。")
        elif exc.status_code == 405:
            error = AppError(405, "method_not_allowed", "使用できない操作です。")
        else:
            error = AppError(exc.status_code, "internal_error", "処理中にエラーが発生しました。")
        response = error_response(error)
        if exc.headers:
            response.headers.update(exc.headers)
        return response

    @app.exception_handler(OperationalError)
    @app.exception_handler(InterfaceError)
    @app.exception_handler(DisconnectionError)
    @app.exception_handler(DatabaseTimeoutError)
    async def database_error_handler(request: Request, exc: Exception) -> JSONResponse:
        """接続先や認証情報を応答へ含めない。"""
        cause = getattr(exc, "orig", None) or exc.__cause__
        sqlstate = getattr(cause, "sqlstate", None)
        # 文の実行時エラーの本文は記事や検索語を含みうるため、接続段階の失敗に限って出す。
        detail = (
            str(cause)[:300]
            if isinstance(cause, psycopg.OperationalError) and sqlstate is None
            else ""
        )
        logger.error(
            "DB 接続障害 request_id=%s exception=%s cause=%s sqlstate=%s errno=%s detail=%r",
            request.state.request_id,
            type(exc).__name__,
            type(cause).__name__ if cause is not None else "none",
            sqlstate,
            getattr(cause, "errno", None),
            detail,
        )
        return error_response(unavailable())
