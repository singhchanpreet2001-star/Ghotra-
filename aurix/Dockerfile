# AURIX Core + console in one image. Build from the aurix/ directory: docker compose build
# Official images; set IMAGE_REGISTRY=public.ecr.aws/docker/library if Docker Hub rate-limits you.
ARG IMAGE_REGISTRY=docker.io/library
FROM ${IMAGE_REGISTRY}/node:22-slim AS console
WORKDIR /console
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM ${IMAGE_REGISTRY}/python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN useradd --create-home --uid 10001 aurix
WORKDIR /app
COPY backend/pyproject.toml ./
COPY backend/src ./src
RUN pip install --no-cache-dir .
COPY --from=console /console/dist /app/console
USER aurix
ENV AURIX_HOST=0.0.0.0 AURIX_STATIC_DIR=/app/console AURIX_WORKSPACE_DIR=/data/workspace
EXPOSE 8400
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8400/health')"
CMD ["aurix-server"]
