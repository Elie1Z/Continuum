# Continuum Cloud Run Production Container
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PORT=8080 \
    CONTINUUM_MODE=live

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Copy project specification & dependencies
COPY pyproject.toml .
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir .

# Copy application source tree ONLY (No secrets, no token files)
COPY src/ /app/src/

ENV PYTHONPATH=/app/src

EXPOSE 8080

CMD ["sh", "-c", "python -m uvicorn continuum.server:app --host 0.0.0.0 --port ${PORT:-8080}"]
