"""Shared test configuration.

The environment is forced here, before any application module is imported, so
the suite behaves identically on a laptop, in CI, and inside a container where
`APP_ENVIRONMENT` is already set to `docker` by Compose. Plain assignment (not
`setdefault`) is deliberate: `setdefault` would silently inherit the ambient
value and the assertions would depend on where the tests run.
"""

import os

import pytest
from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.infrastructure.database.base import Base

# `.env` is the single place credentials live, so read it rather than repeating
# them here.
load_dotenv()

os.environ["APP_ENVIRONMENT"] = "test"
# Never connected to: the health endpoint does not touch the database.
os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+psycopg://opspilot:opspilot@localhost:5432/opspilot_test",
)


def _create_test_database(url: str) -> None:
    """Create the test database if it does not exist yet.

    `CREATE DATABASE` cannot run inside a transaction, hence AUTOCOMMIT. This
    runs against the maintenance `postgres` database because you cannot connect
    to a database that does not exist yet.
    """
    database_name = url.rsplit("/", 1)[-1].split("?", 1)[0]
    maintenance_url = url.rsplit("/", 1)[0] + "/postgres"

    engine = create_engine(maintenance_url, isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as connection:
            exists = connection.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :name"),
                {"name": database_name},
            ).scalar()
            if not exists:
                connection.execute(text(f'CREATE DATABASE "{database_name}"'))
    finally:
        engine.dispose()


@pytest.fixture(scope="session")
def engine() -> Engine:
    """A schema-wide engine, created once for the whole test session."""
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set; see .env.example")

    try:
        _create_test_database(url)
    except Exception as exc:  # noqa: BLE001 - reported verbatim to the user
        pytest.skip(f"cannot reach the test database ({url}): {exc}")

    engine = create_engine(url, pool_pre_ping=True)
    Base.metadata.create_all(engine)

    yield engine

    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture
def session(engine: Engine) -> Session:
    """A session wrapped in a transaction that is always rolled back.

    Every test therefore sees the schema but none of its neighbours' rows, and
    there is no teardown logic to get wrong.

    `join_transaction_mode="create_savepoint"` matters: a test that deliberately
    triggers a constraint violation would otherwise abort the whole outer
    transaction, leaving the fixture with nothing to roll back. With a
    savepoint, the failure is contained and the session stays usable.
    """
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(
        bind=connection,
        join_transaction_mode="create_savepoint",
        expire_on_commit=False,
    )

    yield session

    session.close()
    transaction.rollback()
