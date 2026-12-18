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

# Run as an unprivileged user by default. Override with `docker run -u <uid>:<gid>`
# if you need a specific UID/GID for the NAS volume mounts.
RUN useradd --system --create-home --shell /usr/sbin/nologin fertilizer || true

# Unraid-style config location: state lives under /config (mount appdata there).
# Pre-create it so the unprivileged user can write without a mount too.
RUN mkdir -p /config && chown fertilizer:fertilizer /config
ENV STATE_FILE=/config/fertilizer-state.json

USER fertilizer

# Default command runs the daemon. Override for one-shot: `docker run ... fertilizer once`
ENTRYPOINT ["fertilizer"]
CMD ["run"]
