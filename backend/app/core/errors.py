from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


class AppError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 400,
        retry_after: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        self.code = code
        self.message = message
        self.status_code = status_code
        self.retry_after = retry_after
        self.details = details or {}
        super().__init__(message)


class ConsentRequired(AppError):
    def __init__(self, purpose: str) -> None:
        super().__init__(
            code="consent_required",
            message=f"Consent required for {purpose}",
            status_code=403,
            details={"purpose": purpose},
        )


class NotFound(AppError):
    def __init__(self, code: str = "not_found", message: str = "Not found") -> None:
        super().__init__(code=code, message=message, status_code=404)


class Unauthorized(AppError):
    def __init__(self, message: str = "Unauthorized") -> None:
        super().__init__(code="unauthorized", message=message, status_code=401)


class Forbidden(AppError):
    def __init__(self, code: str = "forbidden", message: str = "Forbidden") -> None:
        super().__init__(code=code, message=message, status_code=403)


class BusyError(AppError):
    def __init__(self, code: str, message: str, retry_after: int) -> None:
        super().__init__(
            code=code,
            message=message,
            status_code=503,
            retry_after=retry_after,
        )


def error_body(exc: AppError) -> dict[str, Any]:
    body: dict[str, Any] = {
        "error": {
            "code": exc.code,
            "message": exc.message,
        }
    }
    if exc.retry_after is not None:
        body["error"]["retry_after"] = exc.retry_after
    if exc.details:
        body["error"].update(exc.details)
    return body


async def app_error_handler(_request: Request, exc: AppError) -> JSONResponse:
    headers = {}
    if exc.retry_after is not None:
        headers["Retry-After"] = str(exc.retry_after)
    return JSONResponse(status_code=exc.status_code, content=error_body(exc), headers=headers)


async def http_exception_handler(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
    code = "http_error"
    if exc.status_code == 401:
        code = "unauthorized"
    elif exc.status_code == 403:
        code = "forbidden"
    elif exc.status_code == 404:
        code = "not_found"
    elif exc.status_code == 429:
        code = "rate_limited"
    detail = exc.detail if isinstance(exc.detail, str) else "Request failed"
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": {"code": code, "message": detail}},
    )
