#!/bin/sh
# Tests the source as it is now, in containers; no image build and no local Python needed.
# The tests get a database server of their own that is thrown away: the application is neither needed nor touched.
#   sh scripts/test.sh                      everything
#   sh scripts/test.sh tests/test_auth.py   only these backend tests (any pytest option works)
set -eu
cd "$(dirname "$0")/.."
export COPYFILE_DISABLE=1
engine=${ENGINE:-$(command -v podman || command -v docker)}   # GitHub's machines have both; the images are in one of them
backend=${BACKEND_IMAGE:-localhost/twstock-backend:0.2}
unpack='mkdir -p /tmp/w && cd /tmp/w && tar xf -'
"$engine" image inspect "$backend" >/dev/null 2>&1 || { echo "Build the image first: $(basename "$engine") compose build api" >&2; exit 1; }
if [ $# = 0 ]; then
  scripts_image=localhost/twstock-script-tests
  "$engine" image inspect "$scripts_image" >/dev/null 2>&1 ||
    "$engine" build -q -t "$scripts_image" -f scripts/tests/Dockerfile scripts/tests >/dev/null
  tar --no-xattrs --exclude '._*' --exclude __pycache__ -cf - scripts |
    "$engine" run -i --rm --network none "$scripts_image" sh -c "$unpack && python3 -m unittest discover -s scripts/tests"
fi
db=wealth-os-test-db-$$
password=throwaway-$$
trap '"$engine" rm -f -v "$db" >/dev/null 2>&1 || true' EXIT
trap 'exit 130' INT TERM
# No network at all: a test that tries to reach a real service fails instead of doing it.
"$engine" run -d --init --name "$db" --network none -e POSTGRES_USER=twstock -e POSTGRES_PASSWORD="$password" -e POSTGRES_DB=twstock \
  "$(sed -n 's/^ *image: \(.*pgvector.*\)/\1/p' compose.yaml)" -c fsync=off -c synchronous_commit=off -c full_page_writes=off -c shared_buffers=48MB >/dev/null
for _ in $(seq 60); do "$engine" exec "$db" pg_isready -q -h 127.0.0.1 -U twstock -d twstock && break; sleep 0.5; done
key=$(head -c 32 /dev/urandom | base64 | tr '+/' '-_')
tar --no-xattrs --exclude '._*' --exclude __pycache__ -cf - backend |
  "$engine" run -i --rm --network "container:$db" -e DATABASE_URL="postgresql+psycopg://twstock:$password@127.0.0.1:5432/twstock" -e CREDENTIAL_ENCRYPTION_KEY="$key" \
    -e SCHEDULER_ENABLED=false -e METRICS_PORT=0 -e COVERAGE_FILE=/tmp/.coverage --entrypoint sh "$backend" -c "$unpack && cd backend && exec python -m app.testing \"\$@\"" sh "$@"
