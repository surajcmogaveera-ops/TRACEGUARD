"""FastAPI application entrypoint for TRACEGUARD."""

from contextlib import asynccontextmanager
from collections.abc import AsyncIterator

from fastapi import FastAPI

from app.config import settings
from app.database import init_db
from app.routers.health import router as health_router
from app.routers.traces import router as traces_router


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Initialize database tables on application startup."""
    init_db()
    yield


def create_app() -> FastAPI:
    """Build and configure the FastAPI application instance."""
    application = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description=(
            "Autonomous AI Agent Security, Behaviour Monitoring & Causal Attribution Platform."
        ),
        lifespan=lifespan,
    )
    application.include_router(health_router)
    application.include_router(traces_router)
    return application


app = create_app()
