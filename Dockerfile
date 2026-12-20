FROM python:3.12-slim-bookworm AS server
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv/horizon
COPY requirements.txt ./
RUN python -m pip install --disable-pip-version-check --no-cache-dir -r requirements.txt
COPY app/ app/
COPY tools/ tools/
COPY data/ data/

FROM server AS snapshot
RUN python -m tools.export_demo

FROM node:22-bookworm-slim AS frontend
WORKDIR /ui
COPY web/package*.json ./
RUN npm ci --no-audit --no-fund
COPY web/index.html web/tsconfig*.json web/vite.config.ts ./
COPY web/src/ src/
COPY --from=snapshot /srv/horizon/web/src/demo.json src/demo.json
RUN npm run build

FROM server AS runtime
COPY --from=frontend /ui/dist/ web/dist/
RUN mkdir -p /var/lib/horizon && chown 10001:10001 /var/lib/horizon
ENV SQLITE_PATH=/var/lib/horizon/horizon.sqlite3
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=4s --start-period=30s --retries=12 \
  CMD ["python", "-c", "from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/api/health',timeout=3).close()"]
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
