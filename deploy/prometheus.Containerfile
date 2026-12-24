FROM docker.io/prom/prometheus:v3.8.0
COPY --chmod=0644 deploy/prometheus/prometheus.yml deploy/prometheus/rules.yml /etc/prometheus/
