FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY pyproject.toml ./
COPY realtor ./realtor
RUN pip install .

COPY alembic.ini ./
COPY alembic ./alembic

# /data/auth holds the login file. compose bind-mounts ./data/auth over
# it (the init service fixes the host directory's owner); this copy just
# keeps the path valid when the image runs on its own.
RUN useradd --system --uid 10001 --no-create-home realtor \
    && chown -R realtor /app \
    && mkdir -p /data/auth \
    && chown realtor:realtor /data/auth \
    && chmod 700 /data/auth
USER realtor

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=30s --retries=5 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3)"

CMD ["sh", "-c", "alembic upgrade head && uvicorn realtor.api.app:create_app --factory --host 0.0.0.0 --port 8000"]
