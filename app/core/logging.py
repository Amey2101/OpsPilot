"""Logging configuration.

Deliberately plain stdlib logging: one line per event, written to stdout.

Container platforms (Docker, Kubernetes, Cloud Run) collect stdout, so printing
logs is the right default. Structured/JSON logging can be introduced later if a
log aggregator needs it.
"""

import logging
import sys

LOG_FORMAT = "%(asctime)s %(levelname)-8s %(name)s :: %(message)s"


def configure_logging(level: str = "INFO") -> None:
    """Install a single stdout log handler for the whole process.

    Calling this more than once is harmless: ``basicConfig`` is a no-op when
    root handlers already exist, and uvicorn configures its own loggers.
    """
    logging.basicConfig(
        level=level.upper(),
        format=LOG_FORMAT,
        stream=sys.stdout,
    )
    # These libraries are extremely chatty at INFO level.
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)
