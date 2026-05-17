# Image for the API process AND the Celery worker — same wheel, two
# entrypoints. The compose file picks which one each service runs.
#
# Two stages:
#  - `builder` produces wheels for the project and all deps. Uses
#    `build-essential` for source-only deps; everything we use has
#    pre-built wheels today, but the option is here if a transitive
#    pkg ever drops them.
#  - `runtime` is a slim image with just the wheels + alembic config.
#    No compilers, no source — small attack surface.

FROM python:3.12-slim-bookworm AS builder

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build
COPY pyproject.toml ./
COPY src ./src

RUN pip install --no-cache-dir --upgrade pip \
    && pip wheel --no-cache-dir --wheel-dir /wheels .

# ----------------------------------------------------------------------
FROM python:3.12-slim-bookworm AS runtime

ENV PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app/src

# `curl` is for healthchecks. The Docker Python SDK talks to the host
# socket directly — no docker CLI needed in the image.
RUN apt-get update && apt-get install -y --no-install-recommends \
        curl \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --shell /bin/bash --uid 1000 app

WORKDIR /app

COPY --from=builder /wheels /tmp/wheels
RUN pip install --no-cache-dir /tmp/wheels/*.whl \
    && rm -rf /tmp/wheels

# Migrations live outside the wheel — alembic discovers them from this
# directory at runtime. The `migrate` compose service runs against this.
COPY alembic ./alembic
COPY alembic.ini ./alembic.ini

USER app

EXPOSE 8000

# Default: API. The worker service in docker-compose overrides `command`.
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]
