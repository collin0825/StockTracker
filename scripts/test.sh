#!/bin/sh
# Tests the source as it is now, in containers; no image build and no local Python needed.
# The application must be running: the tests use its PostgreSQL server, but only the database twstock_test.
#   sh scripts/test.sh                      everything
#   sh scripts/test.sh tests/test_auth.py   only these backend tests (any pytest option works)
set -eu
cd "$(dirname "$0")/.."
export COPYFILE_DISABLE=1
engine=$(command -v podman || command -v docker)
unpack='mkdir -p /tmp/w && cd /tmp/w && tar xf -'
if [ $# = 0 ]; then
  tar --no-xattrs --exclude '._*' --exclude __pycache__ -cf - scripts deploy/windows |
    "$engine" run -i --rm --network none docker.io/library/python:3.13-slim sh -c "$unpack && python3 -m unittest discover -s scripts/tests"
fi
tar --no-xattrs --exclude '._*' --exclude __pycache__ -cf - backend |
  "$engine" compose run --rm -T --no-deps -e SCHEDULER_ENABLED=false -e METRICS_PORT=0 -e TEST_SLOT="${TEST_SLOT:-}" -e COVERAGE_FILE=/tmp/.coverage --entrypoint sh api -c "$unpack && cd backend && exec python -m app.testing \"\$@\"" sh "$@"
