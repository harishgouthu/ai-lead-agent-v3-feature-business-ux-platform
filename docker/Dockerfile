#FROM python:3.11-slim
#
#ENV PYTHONDONTWRITEBYTECODE=1 \
#    PYTHONUNBUFFERED=1
#
#WORKDIR /app
#
#RUN addgroup --system app && adduser --system --ingroup app app
#
#COPY requirements.lock requirements.txt ./
#RUN pip install --no-cache-dir -r requirements.lock
#
#COPY . .
#
#RUN chown -R app:app /app
#USER app
#
#EXPOSE 8000
#HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
#  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)" || exit 1
#
#CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]




FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y \
    build-essential \
    libpq-dev \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Create non-root user
RUN addgroup --system app && adduser --system --ingroup app app

# Install dependencies
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Copy app
COPY . .

# Set permissions
RUN chown -R app:app /app
USER app

EXPOSE 8000

# Healthcheck
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD curl -f http://127.0.0.1:8000/health || exit 1

# Run app
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]