# health scheme model of api health check, involves: liveness, readiness, and startup probes
from pydantic import BaseModel
from datetime import datetime
from enum import Enum
# from typing import Literal

# shared status for liveness and readiness probes
# this approach is slightly overkill for a simple health check, but it allows for future expansion if needed
# other alternative is to use literal string data type
class HealthStatus(str, Enum):
    OK = "ok"
    DEGRADED = "degraded"
    UNAVAILABLE = "unavailable"

class LivenessResponse(BaseModel):
    status: HealthStatus = HealthStatus.OK
    version: str
    uptime_seconds: float
    timestamp: datetime

    model_config = {
        "json_schema_extra": {
            "example": {
                "status": "ok",
                "version": "1.0.0",
                "uptime_seconds": 123.45,
                "timestamp": "2026-11-20T13:35:00Z"
            }
        }
    }

class DependencyChecks(BaseModel):
    config: HealthStatus
    catalog_cache: HealthStatus

    # --- FUTURE: add more dependencies below as the service grows
    # LLM_api: HealthStatus
    # Backend_read: HealthStatus (ping backend internal read catalog endpoint)

class ReadinessResponse(BaseModel):
    status: HealthStatus
    version: str
    uptime_seconds: float
    timestamp: datetime
    dependencies: DependencyChecks

    model_config = {
        "json_schema_extra": {
            "example": {
                "status": "ok",
                "version": "1.0.0",
                "uptime_seconds": 123.45,
                "timestamp": "2026-11-20T13:35:00Z",
                "dependencies": {
                    "config": "ok",
                    "catalog_cache": "ok"
                }
            }
        }
    }