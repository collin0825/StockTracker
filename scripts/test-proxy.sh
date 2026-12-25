#!/bin/sh
# Checks what nginx passes on to the API: who may claim an identity or an address (scripts/tests/proxy_check.py).
# It tests the images as built: run `podman compose --profile funnel build web webhook-gateway` (or docker) first.
set -eu
cd "$(dirname "$0")/.."
engine=${ENGINE:-$(command -v podman || command -v docker)}   # GitHub's machines have both; the images are in one of them
name=wealth-os-proxy-test-$$
clean() { "$engine" rm -f $name-web $name-gateway $name-api >/dev/null 2>&1 || true; "$engine" network rm $name >/dev/null 2>&1 || true; }
trap clean EXIT
trap 'exit 130' INT TERM
"$engine" network create $name >/dev/null
"$engine" run -d --name $name-web --network $name --network-alias web "${WEB_IMAGE:-localhost/twstock-web:0.2}" >/dev/null
"$engine" run -d --name $name-gateway --network $name --network-alias gateway "${GATEWAY_IMAGE:-localhost/twstock-webhook-gateway:0.2}" >/dev/null
"$engine" run -i --rm --name $name-api --network $name --network-alias api docker.io/library/python:3.13-slim python3 -c \
  'import socket,sys,time
source=sys.stdin.read()
for host in (("web",8080),("gateway",8081)):
    for _ in range(100):
        try:socket.create_connection(host,1).close();break
        except OSError:time.sleep(.2)
exec(compile(source,"proxy_check.py","exec"))' <scripts/tests/proxy_check.py
