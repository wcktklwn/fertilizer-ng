# syntax=docker/dockerfile:1
FROM python:3.12-slim-bookworm

# Never write .pyc into the image layer; keep it lean.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Install dependencies first for better layer caching.
COPY pyproject.toml README.md ./
COPY src/ src/
RUN pip install --no-cache-dir .

# Container identity comes from PUID/PGID/UMASK at runtime (defaults below:
# Unraid's nobody:users with group-writable permissions, so linked data and
# new directories keep the ownership/permissions the array expects). The
# entrypoint drops privileges to PUID:PGID when started as root; starting with
# `docker run -u <uid>:<gid>` also works (PUID/PGID are then not enforced).
RUN mkdir -p /config && chown 99:100 /config
ENV PUID=99 \
    PGID=100 \
    UMASK=002 \
    STATE_FILE=/config/fertilizer-state.json

# Default command runs the daemon. Override for one-shot: `docker run ... <image> once`
ENTRYPOINT ["fertilizer-entrypoint"]
CMD ["run"]
