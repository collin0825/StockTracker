# Chromium and the browser tests; built and run by scripts/test-ui.sh, never published.
FROM docker.io/library/node:24-trixie-slim
RUN apt-get update && apt-get install -y --no-install-recommends chromium fonts-noto-cjk && rm -rf /var/lib/apt/lists/*
WORKDIR /e2e
COPY e2e/package*.json ./
RUN npm ci
COPY e2e/ ./
USER node
CMD ["node", "household.js"]
