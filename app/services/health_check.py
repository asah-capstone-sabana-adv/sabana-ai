"""
Health check service functions.

Each function returns a HealthStatus string: "ok" | "degraded" | "unavailable".
Keep these functions side-effect-free — they read state, never write it.
"""

from app.logger import logger
import time
from typing import TYPE_CHECKING
from app.schemas.health import HealthStatus
from app.config import get_settings

if TYPE_CHECKING:
    from app.config import Settings

# module lelve start time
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
        if len (key) >= 32:
            return HealthStatus.OK
    except Exception:
        # return HealthStatus.UNAVAILABLE
        # catches missing key, invalid length, pr missing .env
        logger.error("Error checking config health")
        # pass
    return HealthStatus.UNAVAILABLE

def check_catalog_cache() -> HealthStatus:
    """
    Check whether the catalog cache is loaded in memory.

    The catalog is fetched from the FS backend and stored in a module-level
    cache object (to be implemented in the catalog service). This function
    reads that cache's status flag.

    Returns:
        "ok"        — cache is loaded and fresh
        "degraded"  — cache is empty or stale (backend was unreachable)
        (never returns "unavailable" on its own — config check handles that)

    NOTE: The catalog cache module does not exist yet. Replace the placeholder
    below with the real import once `app/services/catalog_service.py` is built.
    See: ai_service_read_backend.md section 4 (cache mechanism).
    """
    # --- PLACEHOLDER: replace with real catalog cache check ---
    # from app.services.catalog_service import catalog_cache
    # if catalog_cache.is_loaded():
    #     return "ok"
    # return "degraded"
    # ----------------------------------------------------------

    # Until the catalog service exists, treat cache as degraded (empty).
    # This is accurate: on a fresh start, cache IS empty.
    return HealthStatus.DEGRADED

def aggregate_status(*statuses: HealthStatus) -> HealthStatus:
    """
    Aggregate multiple HealthStatus values into a single overall status.

    The aggregation rules are:
        - If any status is "unavailable", the overall status is "unavailable".
        - If any status is "degraded" (and none are "unavailable"), the overall status is "degraded".
        - If all statuses are "ok", the overall status is "ok".

    Args:
        *statuses (HealthStatus): Variable number of HealthStatus values to aggregate.

    Returns:
        HealthStatus: The aggregated overall health status.
    """
    if HealthStatus.UNAVAILABLE in statuses:
        return HealthStatus.UNAVAILABLE
    if HealthStatus.DEGRADED in statuses:
        return HealthStatus.DEGRADED
    return HealthStatus.OK
