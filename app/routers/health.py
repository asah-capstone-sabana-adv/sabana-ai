"""
Health router.

Endpoints:
    GET /health        — liveness probe (no auth)
    GET /health/ready  — readiness probe (no auth, checks dependencies)
"""

import time
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from app.config import get_settings, Settings
from app.schemas.health import DependencyChecks, LivenessResponse, ReadinessResponse, HealthStatus
from app.services.health_check import (
    get_uptime,
    check_config,
    check_catalog_cache,
    aggregate_status
)

# version check from pyproject.toml
import tomllib
from pathlib import Path
def get_app_version() -> str:
    """
    get the application version from pyproject.toml
    """
    try:
        pyproject_path = Path(__file__).resolve().parents[2] / "pyproject.toml"
        with open(pyproject_path, "rb") as f:
            pyproject_data = tomllib.load(f)
            return pyproject_data.get("project", {}).get("version", "0.1.0")
    except Exception:
        return "0.1.0"  # fallback version if pyproject.toml is not found or cannot be read

APP_VERSION = get_app_version()

router = APIRouter(
    prefix="/health",
    tags=["health"],
    responses={404: {"description": "Not found"}},
)

@router.get(
    "",
    response_model=LivenessResponse,
    summary="Liveness probe",
    description=(
    "This endpoint is used to check the liveness of the service."
    "Returns 200 if the server process is running. "
    "NO authentication is required. "
    ),
)
def liveness() -> LivenessResponse:
    """
    Liveness probe: is the process alive?

    Always returns 200 with status "ok" as long as FastAPI can serve requests.
    Does NOT check external dependencies — that is readiness's job.
    """
    return LivenessResponse(
        # pull version from pyproject.toml
        version= APP_VERSION,
        uptime_seconds=get_uptime(),
        timestamp=datetime.now(timezone.utc),
    )

@router.get(
    "/ready",
    response_model=ReadinessResponse,
    summary="Readiness probe",
    description=(
        "This endpoint is used to check the readiness of the service."
        "Returns 200 (ok/degraded) or 503 (unavailable) based on dependency checks. "
        "Checks: config validity, catalog cache status."
    ),
    responses={
        200: {"description": "Service is ok or degraded but still operational"},
        503: {"description": "Service is unavailable — cannot handle requests"},
    },
)
def readiness() -> JSONResponse:
    """
    Readiness probe: can the service do its job right now?

    Checks:
    - config: is AI_API_KEY present and valid format?
    - catalog_cache: is the item catalog loaded in memory?

    Dependencies checked:
        - Config validity (API key length)
        - Catalog cache status (loaded or not)

    Aggregate status determines HTTP code:
    - "ok" or "degraded" → 200
    - "unavailable"       → 503
"""
    # check dependencies
    config_status = check_config()
    catalog_cache_status = check_catalog_cache()

    # aggregate overall status
    overall_status = aggregate_status(config_status, catalog_cache_status)

    # build response model
    response_model = ReadinessResponse(
        status=overall_status,
        version=APP_VERSION,
        uptime_seconds=get_uptime(),
        timestamp=datetime.now(timezone.utc),
        dependencies= DependencyChecks(
            config= config_status,
            catalog_cache= catalog_cache_status,
        )

    )

    # determine HTTP status code based on overall status
    http_status_code = 503 if overall_status == HealthStatus.UNAVAILABLE else 200

    return JSONResponse(
        content=response_model.model_dump(mode="json"),
        status_code=http_status_code
    )
