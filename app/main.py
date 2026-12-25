"""Application entry point.

This module wires the layers together and nothing else:

    HTTP request -> app/api (routes)            -> thin, no business rules
                  -> app/application (services)  -> use cases  [coming later]
                  -> app/domain                 -> entities   [coming later]
                  -> app/infrastructure          -> Postgres   [exists]

Routes never talk to the database or to an agent directly, and the
LangGraph orchestration layer will be plugged in under ``app/application``.
"""

from contextlib import asynccontextmanager
from collections.abc import AsyncIterator

import uvicorn
from fastapi import FastAPI

from app.api.router import api_router
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.infrastructure.database.session import dispose_engine


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings.log_level)

    from app.infrastructure.database.checkpointer import create_checkpointer
    from app.application.investigation.graph import build_investigation_graph

    connection, checkpointer = await create_checkpointer()

    application.state.checkpointer_connection = connection
    application.state.checkpointer = checkpointer
    application.state.investigation_graph = build_investigation_graph(
        checkpointer=checkpointer
    )

    try:
        yield
    finally:
        await connection.close()
        dispose_engine()

def create_app() -> FastAPI:
    configure_logging(get_settings().log_level)

    application = FastAPI(
        title=get_settings().app_name,
        version="0.1.0",
        description="AI-powered incident response and SRE agent.",
        lifespan=lifespan,
    )
    application.include_router(api_router)

    return application


app = create_app()


def run() -> None:
    """Start uvicorn using the configured host/port (local dev convenience).

    In Docker the container is started directly with uvicorn, because the
    exec-form CMD is what signals the process to the container runtime.
    """
    settings = get_settings()
    uvicorn.run(
        "app.main:app",
        host=settings.api_host,
        port=settings.api_port,
        reload=settings.debug,
    )


if __name__ == "__main__":
    run()
