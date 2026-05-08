#FROM python:3.11-slim
#
#ENV PYTHONDONTWRITEBYTECODE=1 \
#    PYTHONUNBUFFERED=1
#
#WORKDIR /app
#
## System deps
#RUN apt-get update && apt-get install -y \
#    build-essential \
#    libpq-dev \
#    curl \
#    && rm -rf /var/lib/apt/lists/*
#
## Create user
#RUN addgroup --system app && adduser --system --ingroup app app
#
## Install deps
#COPY requirements.txt ./
#RUN pip install --no-cache-dir -r requirements.txt
#
#RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('intfloat/multilingual-e5-small')"
#
## Copy code
#COPY . .
#
## Permissions
#RUN chown -R app:app /app
#USER app
#
## Expose port (optional)
#EXPOSE 10000
#
## Healthcheck
#HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
#  CMD curl -f http://127.0.0.1:10000/health || exit 1
#
## Start app
#CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-10000}"]


FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

RUN apt-get update && apt-get install -y \
    build-essential \
    libpq-dev \
    curl \
    && rm -rf /var/lib/apt/lists/*

RUN addgroup --system app && adduser --system --ingroup app app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Pre-download embedding model
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('intfloat/multilingual-e5-small')"

COPY . .

RUN chown -R app:app /app
USER app

EXPOSE 7860

HEALTHCHECK --interval=30s --timeout=10s --start-period=90s --retries=5 \
  CMD curl -f http://127.0.0.1:${PORT:-7860}/health || exit 1

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-7860} --workers 1"]