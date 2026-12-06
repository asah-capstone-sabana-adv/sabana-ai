"""
Health check service functions.

Each function returns a HealthStatus string: "UP" | "DEGRADED" | "DOWN".
Keep these functions side-effect-free — they read state, never write it.
"""

import time

from app.config import get_settings
from app.intent.router import router_loaded
from app.logger import logger
from app.matching.ranker import ranker_loaded
from app.schemas.health import HealthStatus

# module level start time
# reference point for uptime_seconds

_SERVER_START: float = time.time()


def get_uptime() -> float:
    """
    Get the uptime of the service in seconds.

    Returns:
        float: Uptime in seconds.
    """
    return time.time() - _SERVER_START


def check_config() -> HealthStatus:
    """
    Check if configuration loads cleanly and AI_API_KEY meets requirements.
    Catches Pydantic ValidationError if .env or AI_API_KEY is missing.
    """
    try:
        settings = get_settings()
        key = settings.ai_api_key.get_secret_value()
        if len(key) >= 32:
            return HealthStatus.UP
    except Exception: # noqa: BLE001
        # catches missing key, invalid length, or missing .env
        logger.error("Error checking config health")
    return HealthStatus.DOWN


def check_model() -> HealthStatus:
    """
    Check whether the ranker and the intent router are loaded in memory.

    Both are loaded once at startup (`lifespan` in app/main.py). If either fails to load,
    the service keeps running: this check reports DOWN, readiness returns 503, and
    /v1/extract-order returns 503 AI_UNAVAILABLE. The catalog is sent by the backend
    in every request, so the models are the only dependency to check here.

    `ranker_loaded()` and `router_loaded()` only read the load caches; they never trigger a
    load and do not touch settings, so a broken config cannot make this check fail.

    Returns:
        "UP"   — ranker and router loaded successfully at startup
        "DOWN" — one of them failed to load
    """
    return HealthStatus.UP if ranker_loaded() and router_loaded() else HealthStatus.DOWN


def aggregate_status(*statuses: HealthStatus) -> HealthStatus:
    """
    Aggregate multiple HealthStatus values into a single overall status.

    The aggregation rules are:
        - If any status is "DOWN", the overall status is "DOWN".
        - If any status is "DEGRADED" (and none are "DOWN"), the overall status is "DEGRADED".
        - If all statuses are "UP", the overall status is "UP".

    Args:
        *statuses (HealthStatus): Variable number of HealthStatus values to aggregate.

    Returns:
        HealthStatus: The aggregated overall health status.
    """
    if HealthStatus.DOWN in statuses:
        return HealthStatus.DOWN
    if HealthStatus.DEGRADED in statuses:
        return HealthStatus.DEGRADED
    return HealthStatus.UP
