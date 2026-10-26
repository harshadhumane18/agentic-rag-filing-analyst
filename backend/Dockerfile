# syntax=docker/dockerfile:1
FROM python:3.12.15-slim-bookworm AS builder
COPY --from=ghcr.io/astral-sh/uv:0.11.0 /uv /bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN uv sync --frozen --no-dev --no-editable
# GPU worker image (docker-compose.gpu.yml): swap in onnxruntime-gpu with its CUDA/cuDNN wheels.
ARG EMBED_DEVICE=cpu
RUN if [ "$EMBED_DEVICE" = "cuda" ]; then \
      uv pip uninstall onnxruntime && uv pip install "onnxruntime-gpu[cuda,cudnn]==1.31.0"; \
    fi

FROM python:3.12.15-slim-bookworm
RUN useradd --create-home --uid 10001 app && mkdir -p /data/notes && chown -R app:app /data
WORKDIR /app
COPY --from=builder /app/.venv /app/.venv
COPY alembic.ini ./
COPY migrations ./migrations
COPY config ./config
COPY evals ./evals
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1
USER app
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health/live', timeout=2)"]
CMD ["uvicorn", "filing_analyst.api.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--timeout-graceful-shutdown", "20"]
