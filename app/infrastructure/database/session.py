"""Engine, session factory, and the FastAPI session dependency.

The engine is created lazily and cached for the lifetime of the process.
``create_engine`` is itself lazy (it does not open a socket), but deferring
construction until first use means importing this module never touches
configuration, which keeps unit tests and CLI tools simple.
"""

from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings

_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def get_engine() -> Engine:
    """Return the process-wide engine, creating it on first use."""
    global _engine

    if _engine is None:
        _engine = create_engine(
            get_settings().database_url,
            # Connections can be dropped by the server or a proxy while the
            # container is idle. `pool_pre_ping` validates a pooled connection
            # before handing it out, which avoids "server closed the connection"
            # errors in long-lived services.
            pool_pre_ping=True,
        )

    return _engine


def get_session_factory() -> sessionmaker[Session]:
    """Return the session factory bound to the shared engine."""
    global _session_factory

    if _session_factory is None:
        _session_factory = sessionmaker(
            bind=get_engine(),
            autocommit=False,
            autoflush=False,
            expire_on_commit=False,
        )

    return _session_factory


def get_db() -> Iterator[Session]:
    """FastAPI dependency that yields one session per request.

    Usage in a route (routes stay thin; this is the only place a session is
    acquired for them):

        @router.get("/things")
        def list_things(db: Session = Depends(get_db)):
            ...
    """
    session = get_session_factory()()

    try:
        yield session
    finally:
        session.close()


def dispose_engine() -> None:
    """Close pooled connections. Called on application shutdown."""
    global _engine, _session_factory

    if _engine is not None:
        _engine.dispose()

    _engine = None
    _session_factory = None
