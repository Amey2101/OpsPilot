"""Declarative base for all SQLAlchemy models.

SQLAlchemy 2.x style: models inherit from :class:`DeclarativeBase` and use
``Mapped[...]`` / ``mapped_column(...)`` annotations. There are no models yet
by design -- we design the OpsPilot domain model before writing it.
"""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Base class that Alembic autogenerate reads metadata from."""
