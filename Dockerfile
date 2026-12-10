# Multi-stage build: one Dockerfile, three stages.
#   base    -> Python + the app's libraries (shared by the other two)
#   test    -> base + test tools + all code; Jenkins runs lint and tests in it
#   runtime -> base + only the app code; this is the small image we deploy
#
#   docker build -t rag-assistant .                 # builds runtime (the last stage)
#   docker build --target test -t rag-test .        # builds the test image

# ---------- base ----------
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
# Copy only the requirements first: Docker caches this layer, so libraries are
# re-installed only when requirements.txt changes, not on every code change.
COPY requirements.txt .
RUN pip install -r requirements.txt

# ---------- test ----------
FROM base AS test
COPY requirements-dev.txt .
RUN pip install -r requirements-dev.txt
COPY . .
CMD ["sh", "-c", "ruff check . && pytest --junitxml=reports/junit.xml"]

# ---------- runtime ----------
FROM base AS runtime
# Don't run as root inside the container.
RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /app/data \
    && chown appuser:appuser /app/data
COPY app ./app
USER appuser
ENV DATA_DIR=/app/data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)" || exit 1
# Jenkins passes the build number here, so /health shows which build is running.
# (Kept near the end so changing it doesn't invalidate the cached layers above.)
ARG APP_VERSION=dev
ENV APP_VERSION=${APP_VERSION}
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
