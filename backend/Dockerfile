FROM docker.io/library/python:3.13-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY backend/requirements.lock ./requirements.lock
RUN pip install --no-cache-dir -r requirements.lock
COPY --chown=10001:10001 backend/ ./
# The compose file travels with the release so a deploy host never mixes versions (docs/deploy.md).
COPY --chmod=0644 compose.yaml ./release/compose.yaml
RUN useradd --create-home --uid 10001 research
USER research
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
