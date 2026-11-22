"""
Health check service functions.

Each function returns a HealthStatus string: "UP" | "DEGRADED" | "DOWN".
Keep these functions side-effect-free — they read state, never write it.
"""

import time

from app.config import get_settings
from app.logger import logger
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
    except Exception:
        # catches missing key, invalid length, or missing .env
        logger.error("Error checking config health")
    return HealthStatus.DOWN


def check_model() -> HealthStatus:
    """
    Check whether the extraction model is ready to serve requests.

    The catalog is sent by the backend in every request, so there is no
    catalog cache to check. What can be missing is the trained model.

    Returns:
        "UP"   — model is loaded (or the service runs the mock extraction)
        "DOWN" — model failed to load

    NOTE: The extraction endpoint is a mock for now, so this always returns UP.
    Replace it with a real check (is the model file loaded in memory) once a
    trained model is served.
    """
    return HealthStatus.UP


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
