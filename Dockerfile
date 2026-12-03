# Build stage - compile dependencies with build tools
FROM python:3.12-slim-bookworm AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Install only build dependencies
RUN apt-get update && apt-get install -y --fix-missing --no-install-recommends \
    build-essential \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Copy only production requirements and install
COPY requirements-prod.txt .
RUN pip install --upgrade pip && \
    pip wheel --no-cache-dir --wheel-dir /wheels -r requirements-prod.txt

# Runtime stage - lean production image
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PORT=8000

WORKDIR /app

# Install only runtime dependencies (no build tools, no curl since no healthcheck)
RUN apt-get update && apt-get install -y --fix-missing --no-install-recommends \
    libpq5 \
    && rm -rf /var/lib/apt/lists/*

# Copy wheels from builder and install
COPY --from=builder /wheels /wheels
COPY requirements-prod.txt .
RUN pip install --upgrade pip && \
    pip install --no-cache /wheels/*

# Copy application code
COPY . .

# Make entrypoints executable
RUN chmod +x entrypoint.sh && \
    chmod +x entrypoint-beat-debug.sh

EXPOSE 8000

# Use shell script as entrypoint
CMD ["/bin/sh", "entrypoint.sh"]