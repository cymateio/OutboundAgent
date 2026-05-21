FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml ./
COPY outbound ./outbound
COPY brief ./brief
COPY scripts ./scripts
COPY Procfile ./

RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -e .

RUN chmod +x scripts/start.sh

ENV PYTHONUNBUFFERED=1
ENV OUTBOUND_DB_PATH=/data/outbound.db
ENV BRIEF_DIR=/app/brief
ENV WEBHOOK_HOST=0.0.0.0
ENV WEBHOOK_PORT=8080

EXPOSE 8080

CMD ["/app/scripts/start.sh"]
