# XA Tracker web app (Cloud Run service). Secrets are mounted at runtime, never baked in:
#   /secrets/google/token.json         Google token for reading Classroom and the tracker
#   /app/.streamlit/secrets.toml       Google sign-in ([auth]); see docs/APP.md
#   /app/secrets/access.yaml           who may use the app (coordinators, facilitators)
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.13.1 /uv /usr/local/bin/uv

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never

COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --extra app --no-install-project

COPY src ./src
COPY config ./config
COPY .streamlit/config.toml ./.streamlit/config.toml
RUN uv sync --frozen --no-dev --extra app

RUN useradd --create-home --uid 10001 certver && mkdir -p /data && chown certver /data
USER certver

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    GOOGLE_TOKEN_FILE=/secrets/google/token.json \
    APP_DB=/data/app.db \
    STATE_DIR=/data

EXPOSE 8080
CMD ["streamlit", "run", "src/certver/app/main.py", "--server.port=8080", \
     "--server.address=0.0.0.0", "--server.headless=true"]
