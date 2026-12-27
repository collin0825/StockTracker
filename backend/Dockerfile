# Backups need pg_dump and pg_restore of the server's version, so they come from the very image compose.yaml runs.
FROM docker.io/pgvector/pgvector:1.0.0-pg18-trixie AS postgres
RUN mkdir -p /client/lib && cp /usr/lib/postgresql/18/bin/pg_dump /usr/lib/postgresql/18/bin/pg_restore /client/ \
 && ldd /client/pg_dump /client/pg_restore | awk '$3 ~ /^\// {print $3}' | sort -u | grep -vE '/lib(c|m|resolv)\.so' | xargs cp -Lt /client/lib

FROM docker.io/library/python:3.13-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY backend/requirements.lock ./requirements.lock
RUN pip install --no-cache-dir -r requirements.lock
RUN apt-get update && apt-get install -y --no-install-recommends age && rm -rf /var/lib/apt/lists/*
COPY --from=postgres /client /opt/postgres
COPY --chown=10001:10001 backend/ ./
# The compose file travels with the release so a deploy host never mixes versions (docs/deploy.md).
# The folder first: BuildKit would give a folder it makes for the copy the mode of the file, and nobody could enter it.
RUN mkdir release
COPY --chmod=0644 compose.yaml ./release/compose.yaml
RUN useradd --create-home --uid 10001 research
# Limit glibc per-thread malloc arenas so sync FastAPI threads (scrypt/matplotlib/Pillow) return freed memory cleanly.
ENV MALLOC_ARENA_MAX=2
USER research
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
