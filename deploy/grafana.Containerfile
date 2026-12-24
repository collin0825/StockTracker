FROM docker.io/grafana/grafana:12.3.0
COPY --chmod=0755 deploy/grafana/provisioning /etc/grafana/provisioning
COPY --chmod=0755 deploy/grafana/dashboards /etc/grafana/dashboards
