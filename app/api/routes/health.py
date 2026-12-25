"""Liveness endpoint.

Kept intentionally free of business and database logic: a liveness probe only
answers "is this process running?". A readiness probe that actually pings
PostgreSQL will be added in a later phase, and it will call an application
service rather than opening a session inside the route.
"""

from fastapi import APIRouter
from pydantic import BaseModel

from app.core.config import get_settings

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: str
    service: str
    environment: str


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    settings = get_settings()
    return HealthResponse(
        status="ok",
        service=settings.app_name,
        environment=settings.app_environment,
    )
