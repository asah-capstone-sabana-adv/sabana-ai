# app/schemas/errors.py
from enum import StrEnum

from pydantic import BaseModel


class ErrorCode(StrEnum):
    BAD_REQUEST = "BAD_REQUEST"
    UNAUTHORIZED = "UNAUTHORIZED"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    RATE_LIMITED = "RATE_LIMITED"
    INTERNAL_SERVER_ERROR = "INTERNAL_SERVER_ERROR"
    OUTPUT_INVALID = "OUTPUT_INVALID"
    AI_UNAVAILABLE = "AI_UNAVAILABLE"
    AI_TIMEOUT = "AI_TIMEOUT"

class ErrorDetail(BaseModel):
    field: str | None = None
    code: str
    message: str

class ErrorResponse(BaseModel):
    code: ErrorCode
    message: str
    details: list[ErrorDetail] | None = None