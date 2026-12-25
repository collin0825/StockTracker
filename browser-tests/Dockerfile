# Chromium and the browser tests; built and run by scripts/test-ui.sh, never published.
FROM docker.io/library/node:24-trixie-slim
RUN apt-get update && apt-get install -y --no-install-recommends chromium fonts-noto-cjk && rm -rf /var/lib/apt/lists/*
WORKDIR /browser-tests
COPY browser-tests/package*.json ./
RUN npm ci
COPY browser-tests/ ./
USER node
