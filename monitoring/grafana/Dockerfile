# The dashboards are generated here, so changing build_dashboards.py only needs an image build.
FROM --platform=$BUILDPLATFORM docker.io/library/python:3.13-slim AS dashboards
COPY monitoring/grafana/build_dashboards.py /build/
RUN python3 /build/build_dashboards.py

FROM docker.io/grafana/grafana:12.3.0
COPY --chmod=0755 monitoring/grafana/provisioning /etc/grafana/provisioning
COPY --from=dashboards --chmod=0755 /build/dashboards /etc/grafana/dashboards
