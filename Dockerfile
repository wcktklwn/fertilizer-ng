FROM python:3.11-slim-bookworm as builder

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src/ src/

RUN pip install --no-cache-dir build && \
    python -m build --wheel && \
    pip install --no-cache-dir dist/*.whl

FROM python:3.11-slim-bookworm

WORKDIR /app
COPY --from=builder /usr/local/lib/python3.11/site-packages /usr/local/lib/python3.11/site-packages
COPY --from=builder /usr/local/bin/fertilizer /usr/local/bin/fertilizer

# Non-root user for security
RUN useradd -r -s /bin/false fertilizer
USER fertilizer

ENTRYPOINT ["fertilizer"]
CMD ["--help"]