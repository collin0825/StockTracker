FROM docker.io/library/nginx:1.29-alpine
COPY --chmod=0644 deploy/webhook-gateway.conf /etc/nginx/webhook-gateway.conf.template
COPY deploy/15-api-resolver.sh /docker-entrypoint.d/15-api-resolver.sh
RUN chmod 755 /docker-entrypoint.d/15-api-resolver.sh
ENV PROXY_TEMPLATE=/etc/nginx/webhook-gateway.conf.template
EXPOSE 8081
