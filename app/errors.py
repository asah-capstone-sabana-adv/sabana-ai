# app/errors.py
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.logger import logger
from app.schemas.errors import ErrorCode, ErrorDetail, ErrorResponse

# Pydantic error type -> ErrorDetail.code
_DETAIL_CODES: dict[str, str] = {
    "string_too_short": "MIN_LENGTH",
    "string_too_long": "MAX_LENGTH",
    "missing": "REQUIRED",
    "too_short": "MIN_ITEMS",
    "too_long": "MAX_ITEMS",
}

_DETAIL_MESSAGES = {
    "MIN_LENGTH": "Panjang karakter kurang dari batas minimum",
    "MAX_LENGTH": "Panjang karakter melebihi batas maksimum",
    "REQUIRED": "Field wajib diisi",
    "MIN_ITEMS": "Jumlah item kurang dari batas minimum",
    "MAX_ITEMS": "Jumlah item melebihi batas maksimum",
}

UNAUTHORIZED_MESSAGE = (
    "Akses ditolak: API Key tidak valid atau tidak disediakan pada header X-API-Key"
)

_HTTP_ERRORS: dict[int, tuple[ErrorCode, str]] = { 
        401: (ErrorCode.UNAUTHORIZED, UNAUTHORIZED_MESSAGE),
        429: (ErrorCode.RATE_LIMITED, "Terlalu banyak permintaan, silakan coba lagi nanti"),
    }

class AppError(Exception):
    """Raised by services for known failures (502, 503, 504)."""

    def __init__(
        self,
        status_code: int,
        code: ErrorCode,
        message: str,
        details: list[ErrorDetail] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details


def error_response(
    status_code: int,
    code: ErrorCode,
    message: str,
    details: list[ErrorDetail] | None = None,
) -> JSONResponse:
    """ 
    Build a JSONResponse for an error, using the ErrorResponse schema.
    """
    body = ErrorResponse(
        code=code,
        message=message,
        details=details,
    )
    return JSONResponse(
        status_code=status_code,
        content=body.model_dump(mode="json", exclude_none=True)
    )


def _to_field(loc: tuple) -> str | None:
    loc = loc[1:] if loc and loc[0] == "body" else loc
    return ".".join(str(x) for x in loc) if loc else None


async def validation_error_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    errors = exc.errors()

    if any(err["type"] == "json_invalid" for err in errors):
        return error_response(
            status_code=400,
            code=ErrorCode.BAD_REQUEST,
            message="Permintaan JSON tidak dapat diuraikan",
        )
    error_details: list[ErrorDetail] = []
    for err in errors:
        field = _to_field(err.get("loc", ()))
        code = _DETAIL_CODES.get(err.get("type", ""), "INVALID")
        message = _DETAIL_MESSAGES.get(code, "Nilai tidak valid")
        error_details.append(ErrorDetail(field=field, code=code, message=message))

    return error_response(
        status_code=422,
        code=ErrorCode.VALIDATION_ERROR,
        message="Data permintaan tidak valid",
        details=error_details,
    )


async def http_error_handler(
    request: Request, exc: StarletteHTTPException
) -> JSONResponse:
    
    if exc.status_code in _HTTP_ERRORS:
        code, message = _HTTP_ERRORS[exc.status_code]
    elif 400 <= exc.status_code < 500:
        code, message = ErrorCode.BAD_REQUEST, "Permintaan tidak valid"
    else:
        code, message = ErrorCode.INTERNAL_SERVER_ERROR, "Terjadi kesalahan pada server"
    return error_response(
        status_code=exc.status_code,
        code=code,
        message=message,
    )

async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    return error_response(
        status_code=exc.status_code,
        code=exc.code,
        message=exc.message,
        details=exc.details,
    )


async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled exception {} on {} {}", type(exc).__name__, request.method, request.url.path)
    return error_response(
        status_code=500,
        code=ErrorCode.INTERNAL_SERVER_ERROR,
        message="Terjadi kesalahan pada server",
    )


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(StarletteHTTPException, http_error_handler)
    app.add_exception_handler(AppError, app_error_handler)
    app.add_exception_handler(Exception, unhandled_error_handler)
