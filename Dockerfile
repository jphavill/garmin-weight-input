FROM python:3.11-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

RUN pip install --no-cache-dir uv

COPY requirements.txt .
RUN uv pip install --system --no-cache -r requirements.txt

RUN mkdir -p /app/data

COPY . .

EXPOSE 8002

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "from urllib.request import urlopen; urlopen('http://127.0.0.1:8002/health', timeout=3).close()"]

CMD ["sh", "-ec", "if [ -n \"$BOULDERING_API_KEY\" ]; then alembic upgrade head; fi; exec uvicorn app:app --host 0.0.0.0 --port 8002"]
