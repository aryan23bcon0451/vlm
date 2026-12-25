# Used by Render. On your own computer, start.cmd is all you need.
FROM node:24-slim AS site
WORKDIR /site
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 SEEDGROUND_DATA=/var/data SEEDGROUND_THREADS=1 OPENBLAS_NUM_THREADS=1 MALLOC_ARENA_MAX=2
WORKDIR /app/backend
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/seedground ./seedground
COPY --from=site /site/dist /app/frontend/dist
# One worker: sessions, limits and the background photo copy live in this process.
CMD ["sh", "-c", "exec uvicorn seedground.main:app --host 0.0.0.0 --port ${PORT:-10000} --workers 1 --no-server-header"]
