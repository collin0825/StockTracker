FROM docker.io/library/node:24-alpine AS build
WORKDIR /app
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build
FROM docker.io/library/nginx:alpine
COPY frontend/nginx/proxy.conf /etc/nginx/stock-proxy.conf.template
COPY frontend/nginx/15-api-resolver.sh /docker-entrypoint.d/15-api-resolver.sh
RUN chmod 755 /docker-entrypoint.d/15-api-resolver.sh
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 8080
