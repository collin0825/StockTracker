#!/bin/sh
set -eu
# Container DNS differs between Podman and Docker. Refresh API addresses at runtime.
resolver_address="$(awk '$1 == "nameserver" { print $2; exit }' /etc/resolv.conf)"
test -n "$resolver_address"
case "$resolver_address" in *:*) resolver_address="[$resolver_address]" ;; esac
sed "s|__UPSTREAM_DNS__|$resolver_address|g" "${PROXY_TEMPLATE:-/etc/nginx/stock-proxy.conf.template}" > /etc/nginx/conf.d/default.conf
