"""検索語や本文を記録しないリクエストの計測。"""

import json
import logging
import re
from time import perf_counter
from uuid import uuid4

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.errors import AppError, error_response

logger = logging.getLogger("techinsight.access")


class RequestLogMiddleware:
    """全応答に識別子を付け、異常時もアクセスログを残す。"""

    def __init__(self, app: ASGIApp) -> None:
        """ASGI アプリを保持する。"""
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """クエリ文字列を除いたパスだけを計測する。"""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        supplied = Headers(scope=scope).get("x-request-id", "")
        request_id = supplied if re.fullmatch(r"[A-Za-z0-9-]{1,64}", supplied) else str(uuid4())
        scope.setdefault("state", {})["request_id"] = request_id
        started = perf_counter()
        status = 500
        response_started = False

        async def send_response(message: Message) -> None:
            """成功・失敗とも同じヘッダーを付ける。"""
            nonlocal status, response_started
            if message["type"] == "http.response.start":
                response_started = True
                status = message["status"]
                MutableHeaders(scope=message)["X-Request-ID"] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_response)
        except Exception:
            logger.exception("予期しないエラー request_id=%s", request_id)
            if response_started:
                raise
            await error_response(AppError(500, "internal_error", "処理中にエラーが発生しました。"))(
                scope, receive, send_response
            )
        finally:
            logger.info(
                "request_id=%s method=%s path=%s status=%d elapsed_ms=%.2f",
                request_id,
                json.dumps(scope["method"], ensure_ascii=True)[1:-1],
                json.dumps(scope["path"], ensure_ascii=True),
                status,
                (perf_counter() - started) * 1000,
            )
