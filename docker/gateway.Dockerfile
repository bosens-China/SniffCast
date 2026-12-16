# syntax=docker/dockerfile:1.7

FROM node:24-slim AS node-runtime


FROM python:3.13-slim-bookworm AS runtime

COPY --from=ghcr.io/astral-sh/uv:0.7.12 /uv /uvx /usr/local/bin/
COPY --from=node-runtime /usr/local/bin/node /usr/local/bin/node

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    SNIFFCAST_CHROME_NO_SANDBOX=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    curl \
    ffmpeg \
    libatomic1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app/apps/gateway

COPY apps/gateway/pyproject.toml apps/gateway/uv.lock apps/gateway/.python-version ./

RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-project \
    && uv run --no-sync playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/*

COPY apps/gateway/backend ./backend
COPY apps/gateway/scripts ./scripts

RUN mkdir -p /app/apps/gateway/data /app/apps/gateway/bin

ENV PATH="/app/apps/gateway/.venv/bin:$PATH"

EXPOSE 8000 8090

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/api/health || exit 1

CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
