# Ontology Studio, standalone. One image runs the api (which serves the web app) or a worker.
# Build from the repository root:  docker build -f docker/Dockerfile -t ontostudio .

FROM node:22-alpine AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM python:3.12-slim AS app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    ONTOSTUDIO_WEB_DIST=/app/web/dist ONTOSTUDIO_STORE=git:/data/models
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 studio
WORKDIR /app
COPY pyproject.toml LICENSE NOTICE ./
COPY docs/standalone/README.md docs/standalone/README.md
COPY modules/ modules/
COPY ontostudio/ ontostudio/
RUN pip install ".[service,databricks]"
COPY --from=web /web/dist /app/web/dist
RUN mkdir -p /data && chown studio /data
USER studio
VOLUME ["/data"]
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://localhost:8000/api/health').status == 200 else 1)"
CMD ["ontostudio", "serve", "--port", "8000"]
