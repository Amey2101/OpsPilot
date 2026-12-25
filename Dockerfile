# 1. Base image: the official, actively maintained Python 3.12 "slim" image.
#    "slim" keeps it much smaller than the full image while still being Debian
#    based, which is the most predictable choice for a portfolio project.
FROM python:3.12-slim

# 2. Environment variables that apply to every later instruction and to the
#    running process.
#    PYTHONDONTWRITEBYTECODE - do not litter the image with __pycache__ files
#    PYTHONUNBUFFERED       - stream stdout/stderr immediately, so `docker logs`
#                            shows output live instead of in 4 KB chunks
#    PIP_NO_CACHE_DIR       - do not keep pip's download cache inside the image
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DEFAULT_TIMEOUT=120 \
    PIP_RETRIES=10

# 3. Working directory for all subsequent commands.
WORKDIR /code

# 4. Dependencies first, application code second. Docker caches each instruction
#    separately, so this layer is only rebuilt when pyproject.toml changes and
#    is reused across every source-code change.
#    The `mkdir`/`touch` dance exists because a Python build backend must be
#    able to find the `app` package to build the project; creating an empty
#    placeholder lets us install the dependencies before copying the real code.
#    The placeholder is removed again so it cannot be shadowed by the real one.
COPY wheelhouse /wheelhouse

RUN pip install --no-index --find-links=/wheelhouse opspilot \
    && rm -rf /wheelhouse
# 5. Application code and the migration tooling.
COPY app ./app
COPY migrations ./migrations
COPY alembic.ini ./alembic.ini

# 6. Run as a non-root user. A container does not need root privileges, and
#    running as root is one of the most common Docker hardening mistakes.
RUN adduser --disabled-password --gecos "" --uid 10001 appuser \
    && chown -R appuser:appuser /code
USER appuser

# 7. Document which port the server listens on (metadata only, not a publish).
EXPOSE 8000

# 8. Exec form: uvicorn becomes PID 1 and receives SIGTERM directly, so
#    `docker compose stop` shuts down gracefully. No shell is involved.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
