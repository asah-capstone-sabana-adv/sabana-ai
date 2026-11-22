# health scheme model of api health check, involves: liveness, readiness, and startup probes
from datetime import datetime
from enum import Enum

from pydantic import BaseModel

# from typing import Literal


# shared status for liveness and readiness probes
# UP and DOWN follow the backend contract (GET /health), DEGRADED is used by readiness only
# this approach is slightly overkill for a simple health check, but it allows for future expansion if needed
# other alternative is to use literal string data type
class HealthStatus(str, Enum):
    UP = "UP"
    DEGRADED = "DEGRADED"
    DOWN = "DOWN"


class LivenessResponse(BaseModel):
    status: HealthStatus = HealthStatus.UP
    model_loaded: bool
    version: str
    uptime_seconds: float
    timestamp: datetime

    model_config = {
        "json_schema_extra": {
            "example": {
                "status": "UP",
                "model_loaded": True,
                "version": "1.0.0",
                "uptime_seconds": 123.45,
                "timestamp": "2026-11-20T13:35:00Z"
            }
        }
    }


class DependencyChecks(BaseModel):
    config: HealthStatus
    model: HealthStatus

    # --- FUTURE: add more dependencies below as the service grows
    # LLM_api: HealthStatus
    # Backend_read: HealthStatus (ping backend internal read endpoint, for the assistant feature)


class ReadinessResponse(BaseModel):
    status: HealthStatus
    version: str
    uptime_seconds: float
    timestamp: datetime
    dependencies: DependencyChecks

    model_config = {
        "json_schema_extra": {
            "example": {
                "status": "UP",
                "version": "1.0.0",
                "uptime_seconds": 123.45,
                "timestamp": "2026-11-20T13:35:00Z",
                "dependencies": {
                    "config": "UP",
                    "model": "UP"
                }
            }
        }
    }
