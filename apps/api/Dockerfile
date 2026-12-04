# syntax=docker/dockerfile:1
# Used for the api, worker and migrate services (different commands, same image).

FROM python:3.12-slim AS builder
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
WORKDIR /build
COPY requirements.lock .
RUN pip install -r requirements.lock
# The embedding model (all-MiniLM-L6-v2, ONNX, ~90 MB) is downloaded at build time, so
# containers never fetch it at runtime (HF_HUB_OFFLINE below).
RUN python -c "from fastembed import TextEmbedding; TextEmbedding('sentence-transformers/all-MiniLM-L6-v2', cache_dir='/opt/models')"

FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PATH="/opt/venv/bin:$PATH"
RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*
RUN groupadd --system app && useradd --system --gid app --home-dir /app --no-create-home app
COPY --from=builder /opt/venv /opt/venv
COPY --from=builder /opt/models /opt/models
# The model cache is written as root at build time; the app user only needs to read it.
RUN chmod -R a+rX /opt/models
ENV EMBEDDING_CACHE_DIR=/opt/models HF_HUB_OFFLINE=1
WORKDIR /app
COPY --chown=app:app alembic.ini ./
COPY --chown=app:app alembic ./alembic
COPY --chown=app:app app ./app
USER app
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
  CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health/live', timeout=2).status == 200 else 1)"]
# Proxy-header trust is configured per environment in P13 (behind the load balancer only).
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
