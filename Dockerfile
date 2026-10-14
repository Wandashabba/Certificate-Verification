# Cert Ver scan job (Cloud Run Job). Secrets are injected at runtime, never baked in:
#   GEMINI_API_KEY        env var from Secret Manager
#   GOOGLE_TOKEN_FILE     token.json mounted from Secret Manager (read-only)
#   TRACKER_SPREADSHEET_ID plain env var
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.13.1 /uv /usr/local/bin/uv

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

# Dependencies first, for layer caching.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project

COPY src ./src
COPY config ./config
RUN uv sync --frozen --no-dev

RUN useradd --create-home --uid 10001 certver
USER certver

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    STATE_DIR=/tmp/certver \
    GOOGLE_TOKEN_FILE=/secrets/google/token.json \
    COLUMNS=160

ENTRYPOINT ["certver"]
CMD ["scan"]
