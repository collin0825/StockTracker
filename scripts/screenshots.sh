#!/bin/sh
# Captures fresh documentation screenshots (docs/screenshots/*.jpg) in an isolated throwaway copy
# with fictional data only (never touches the running application or wealth-os-dev).
# Uses the built images: run `podman compose build api web` (or docker) first.
#   sh scripts/screenshots.sh
set -eu
cd "$(dirname "$0")/.."
engine=${ENGINE:-$(command -v podman || command -v docker)}
name=wealth-os-shots
backend=${BACKEND_IMAGE:-localhost/twstock-backend:0.2}
web=${WEB_IMAGE:-localhost/twstock-web:0.2}
password=throwaway-$$
tmp=$(mktemp -d)
out_tmp=$(mktemp -d)

clean() {
  "$engine" rm -f $name-run $name-web $name-worker $name-research $name-api $name-db >/dev/null 2>&1 || true
  "$engine" network rm $name >/dev/null 2>&1 || true
  rm -rf "$tmp" "$out_tmp"
}
finish() {
  status=$?; trap - EXIT
  if [ $status != 0 ]; then
    for x in api worker research; do echo "--- $x"; "$engine" logs --tail 25 $name-$x 2>&1 || true; done
  fi
  clean
  exit $status
}
small="--memory 400m --memory-swap 400m --oom-score-adj 900"
app() { "$engine" run $small --network $name -e DATABASE_URL="postgresql+psycopg://twstock:$password@postgres:5432/twstock" -e CREDENTIAL_ENCRYPTION_KEY="$key" -e INITIAL_ADMIN_PASSWORD="$password" -e METRICS_PORT=9100 "$@"; }

"$engine" build -q -t localhost/twstock-browser-tests -f browser-tests/Dockerfile . >/dev/null
clean
tmp=$(mktemp -d); out_tmp=$(mktemp -d); chmod 777 "$tmp" "$out_tmp"
trap finish EXIT
trap 'exit 130' INT TERM
key=$(head -c 32 /dev/urandom | base64 | tr '+/' '-_')
"$engine" network create $name >/dev/null
"$engine" run -d $small --name $name-db --network $name --network-alias postgres -e POSTGRES_USER=twstock -e POSTGRES_PASSWORD="$password" -e POSTGRES_DB=twstock "$(sed -n 's/^ *image: \(.*pgvector.*\)/\1/p' compose.yaml)" >/dev/null
for _ in $(seq 60); do "$engine" exec $name-db pg_isready -q -h 127.0.0.1 -U twstock -d twstock && break; sleep 1; done
app --rm "$backend" python -m app.bootstrap 2>&1 | tail -1
app -d --name $name-api --network-alias api "$backend" uvicorn app.main:app --host 0.0.0.0 --port 8000 >/dev/null
app -d --name $name-worker "$backend" python -m app.worker --queue ledger >/dev/null
app -d --name $name-research "$backend" python -c 'import time
from app.worker import run_one
while True:
    if not any([run_one(q) for q in ("research","backtest","monitor")]):time.sleep(1)' >/dev/null
"$engine" run -d $small --name $name-web --network $name --network-alias web "$web" >/dev/null
printf '%s\n' "$password" | app --rm -i "$backend" python -m app.core.users create-admin helper --password-stdin >/dev/null
for _ in $(seq 60); do "$engine" exec $name-api python -c "import urllib.request;urllib.request.urlopen('http://web:8080/api/v1/auth/status')" 2>/dev/null && break; sleep 1; done
app --rm -i "$backend" python - <browser-tests/market.py
"$engine" run --rm -i --network none -v "$tmp:/shots" "$backend" python - <browser-tests/receipts.py
mkdir -p docs/screenshots
"$engine" run --memory 1200m --memory-swap 1200m --oom-score-adj 1000 --name $name-run --network $name \
  -e BASE_URL=http://web:8080 -e INITIAL_ADMIN_PASSWORD="$password" -e SHOTS=/shots -e OUT=/out \
  -v "$tmp:/shots" -v "$out_tmp:/out" localhost/twstock-browser-tests node screenshots.js
cp "$out_tmp"/*.jpg docs/screenshots/
chmod 644 docs/screenshots/*.jpg
ls -lh docs/screenshots/*.jpg
