FROM python:3.12-slim AS base
COPY --from=ghcr.io/astral-sh/uv:0.12.15 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never \
    PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"
WORKDIR /app
COPY backend/pyproject.toml backend/uv.lock ./

FROM base AS production-dependencies
RUN uv sync --frozen --no-dev --no-cache

FROM production-dependencies AS model
RUN .venv/bin/python -c "from huggingface_hub import snapshot_download; snapshot_download(repo_id='intfloat/multilingual-e5-small', revision='614241f622f53c4eeff9890bdc4f31cfecc418b3', allow_patterns=['onnx/model.onnx', 'onnx/tokenizer.json'], local_dir='/opt/model')"
RUN rm -rf /opt/model/.cache /root/.cache/huggingface

FROM base AS development-dependencies
RUN uv sync --frozen --no-cache

FROM python:3.12-slim AS runtime
ENV PATH="/app/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    MODEL_DIR=/opt/model HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1
RUN useradd --create-home --uid 10001 app
WORKDIR /app
COPY --from=model --chown=app:app /opt/model /opt/model
COPY --chown=app:app backend/alembic.ini ./
COPY --chown=app:app backend/migrations ./migrations
COPY --chown=app:app backend/app ./app
USER app

FROM runtime AS test
COPY --from=development-dependencies --chown=app:app /app/.venv /app/.venv
COPY --chown=app:app backend/pyproject.toml ./
COPY --chown=app:app backend/tests ./tests
CMD ["pytest", "-q"]

FROM runtime AS production
COPY --from=production-dependencies --chown=app:app /app/.venv /app/.venv
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
