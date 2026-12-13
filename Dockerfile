FROM node:22-alpine AS dashboard
WORKDIR /ui
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.11-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

RUN pip install --no-cache-dir uv

COPY requirements.txt .
RUN uv pip install --system --no-cache -r requirements.txt

RUN mkdir -p /app/data

COPY . .
COPY --from=dashboard /ui/dist/frontend/browser ./frontend/dist/frontend/browser

EXPOSE 8002

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "from urllib.request import urlopen; urlopen('http://127.0.0.1:8002/health', timeout=3).close()"]

CMD ["sh", "-ec", "alembic upgrade head; exec uvicorn app:app --host 0.0.0.0 --port 8002"]
