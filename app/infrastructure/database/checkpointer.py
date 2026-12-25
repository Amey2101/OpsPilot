import psycopg
from psycopg.rows import dict_row
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from sqlalchemy.engine import make_url

from app.core.config import get_settings


async def create_checkpointer():
    settings = get_settings()

    # Convert SQLAlchemy's URL into a standard PostgreSQL URL.
    db_url = make_url(settings.database_url)
    db_url = db_url.set(drivername="postgresql").render_as_string(
        hide_password=False
    )

    # Create an asynchronous PostgreSQL connection.
    connection = await psycopg.AsyncConnection.connect(
        db_url,
        autocommit=True,
        row_factory=dict_row,
    )

    # Initialize the asynchronous LangGraph checkpointer.
    checkpointer = AsyncPostgresSaver(connection)
    await checkpointer.setup()

    return connection, checkpointer