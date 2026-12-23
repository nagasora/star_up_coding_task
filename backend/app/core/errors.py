"""利用者へ返す業務エラーの定義。"""

from typing import Dict, List, Optional

from starlette.responses import JSONResponse


class AppError(Exception):
    """公開可能なエラーと項目別の説明を保持する。"""

    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        fields: Optional[List[Dict[str, str]]] = None,
    ) -> None:
        """HTTP 状態と安全な説明を設定する。"""
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.fields = fields or []


def not_found() -> AppError:
    """記事が存在しないことを表す。"""
    return AppError(404, "not_found", "記事が見つかりません。")


def unavailable() -> AppError:
    """接続やモデルが利用できないことを表す。"""
    return AppError(503, "unavailable", "現在サービスを利用できません。")


def error_response(error: AppError) -> JSONResponse:
    """例外の公開可能な情報だけを JSON にする。"""
    return JSONResponse(
        status_code=error.status,
        content={
            "error": {
                "code": error.code,
                "message": error.message,
                "fields": error.fields,
            }
        },
    )
