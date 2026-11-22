import secrets
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from fastapi.security import APIKeyHeader
from .config import Settings, get_settings

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)

def require_api_key(
    settings: Annotated[Settings, Depends(get_settings)],
    x_api_key: Annotated[str | None, Depends(api_key_header)] = None
) -> None:
    """
    Dependency function to require an API key for access to certain endpoints.
    """
    if x_api_key is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="API key is missing or invalid",
        )
    if not secrets.compare_digest(x_api_key.encode("utf-8"), settings.ai_api_key.get_secret_value().encode("utf-8")):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid API key",
        )
