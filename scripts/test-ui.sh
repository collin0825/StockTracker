#!/bin/sh
# Uses the application in a real browser (browser-tests/): two people with a shared ledger, a phone without a
# network, then the look of every page, the research pages and the flows at work, and people who make their own account, then photographed receipts and card
# statements. Against a copy with an empty database, its own network and a throwaway password; the running
# application is not touched. Two run at the same time, and the one that opens every page alone: a small machine that
# also runs the application would be left without memory. For the same reason every container here has a limit, and the
# system ends these first.
# It tests the images as built: run `podman compose build api web` (or docker) first.
#   sh scripts/test-ui.sh            screenshots of a failure go to browser-tests/shots
#   sh scripts/test-ui.sh look    only this part (household, offline, look, practice, flows, signup, receipt, statement)
#   SEE=1 sh scripts/test-ui.sh look   keeps a picture of every page in browser-tests/shots
#   KEEP=1 sh scripts/test-ui.sh     leaves the copy running to look at; the next run removes it
set -eu
cd "$(dirname "$0")/.."
engine=${ENGINE:-$(command -v podman || command -v docker)}   # GitHub's machines have both; the images are in one of them
name=wealth-os-ui-test
backend=${BACKEND_IMAGE:-localhost/twstock-backend:0.2}
web=${WEB_IMAGE:-localhost/twstock-web:0.2}
password=throwaway-$$

clean() { "$engine" rm -f $name-household $name-offline $name-look $name-signup $name-receipt $name-statement $name-practice $name-flows $name-web $name-worker $name-research $name-api $name-db >/dev/null 2>&1 || true; "$engine" network rm $name >/dev/null 2>&1 || true; }
finish() {
  status=$?; trap - EXIT
  if [ $status != 0 ]; then
    for x in db api worker research web ${parts:-}; do
      st=$("$engine" inspect --format 'status={{.State.Status}} exit={{.State.ExitCode}} oom={{.State.OOMKilled}}' "$name-$x" 2>/dev/null || true)
      [ -n "$st" ] && echo "state $x: $st"
    done
    for x in api worker research; do echo "--- $x"; "$engine" logs --tail 30 $name-$x 2>&1 || true; done
  fi
  [ -n "${KEEP:-}" ] || clean
  exit $status
}
api_mem() {
  out=$("$engine" exec $name-api sh -c '
    if [ -r /sys/fs/cgroup/memory.current ]; then
      read c < /sys/fs/cgroup/memory.current; p=0; [ -r /sys/fs/cgroup/memory.peak ] && read p < /sys/fs/cgroup/memory.peak
    elif [ -r /sys/fs/cgroup/memory/memory.usage_in_bytes ]; then
      read c < /sys/fs/cgroup/memory/memory.usage_in_bytes; p=0; [ -r /sys/fs/cgroup/memory/memory.max_usage_in_bytes ] && read p < /sys/fs/cgroup/memory/memory.max_usage_in_bytes
    else exit 1; fi
    cm=$((c * 10 / 1048576)); pm=$((p * 10 / 1048576))
    printf "current=%d.%dMiB peak=%d.%dMiB" $((cm / 10)) $((cm % 10)) $((pm / 10)) $((pm % 10))
  ' 2>/dev/null || true)
  if [ -n "$out" ]; then echo "mem  api ($1): $out"
  else echo "mem  api ($1): $("$engine" inspect --format 'status={{.State.Status}} exit={{.State.ExitCode}} oom={{.State.OOMKilled}}' $name-api 2>/dev/null || echo unavailable)"; fi
}
small="--memory 400m --memory-swap 400m --oom-score-adj 900"
app() { "$engine" run $small --network $name -e DATABASE_URL="postgresql+psycopg://twstock:$password@postgres:5432/twstock" -e CREDENTIAL_ENCRYPTION_KEY="$key" -e INITIAL_ADMIN_PASSWORD="$password" -e METRICS_PORT=9100 "$@"; }

"$engine" build -q -t localhost/twstock-browser-tests -f browser-tests/Dockerfile . >/dev/null
clean
trap finish EXIT
trap 'exit 130' INT TERM
key=$(head -c 32 /dev/urandom | base64 | tr '+/' '-_')
"$engine" network create $name >/dev/null
"$engine" run -d $small --name $name-db --network $name --network-alias postgres -e POSTGRES_USER=twstock -e POSTGRES_PASSWORD="$password" -e POSTGRES_DB=twstock "$(sed -n 's/^ *image: \(.*pgvector.*\)/\1/p' compose.yaml)" >/dev/null
for _ in $(seq 60); do "$engine" exec $name-db pg_isready -q -h 127.0.0.1 -U twstock -d twstock && break; sleep 1; done
app --rm "$backend" python -m app.bootstrap 2>&1 | tail -1
app -d --name $name-api --network-alias api "$backend" uvicorn app.main:app --host 0.0.0.0 --port 8000 >/dev/null
app -d --name $name-worker "$backend" python -m app.worker --queue ledger >/dev/null
# Everything else that is asked for on the pages, in one process; what would fetch from the exchanges ("data") stays waiting.
app -d --name $name-research "$backend" python -c 'import time
from app.worker import run_one
while True:
    if not any([run_one(q) for q in ("research","backtest","monitor")]):time.sleep(1)' >/dev/null
"$engine" run -d $small --name $name-web --network $name --network-alias web "$web" >/dev/null
printf '%s\n' "$password" | app --rm -i "$backend" python -m app.core.users create-admin helper --password-stdin >/dev/null
for _ in $(seq 60); do "$engine" exec $name-api python -c "import urllib.request;urllib.request.urlopen('http://web:8080/api/v1/auth/status')" 2>/dev/null && break; sleep 1; done
app --rm -i "$backend" python - <browser-tests/market.py
mkdir -p browser-tests/shots; chmod 777 browser-tests/shots
"$engine" run --rm -i --network none -v "$PWD/browser-tests/shots:/shots" "$backend" python - <browser-tests/receipts.py
"$engine" run --rm -i --network none -v "$PWD/browser-tests/shots:/shots" "$backend" python - <browser-tests/statements.py
browser() { "$engine" run --memory ${2:-850m} --memory-swap ${2:-850m} --oom-score-adj 1000 --name $name-$1 --network $name -e SEE -e BASE_URL=http://web:8080 -e INITIAL_ADMIN_PASSWORD="$password" -e SHOTS=/shots -v "$PWD/browser-tests/shots:/shots" localhost/twstock-browser-tests node $1.js >browser-tests/shots/$1.log 2>&1; }
failed=0; parts=${*:-household offline look practice flows signup receipt statement}
api_mem startup
if [ $# = 0 ]; then
  browser household & one=$!; browser offline & two=$!
  wait $one || failed=1; wait $two || failed=1
  api_mem household+offline
  for x in look practice flows signup receipt statement; do browser $x 1200m || failed=1; api_mem "$x"; done   # these open many pages, and the last two both set up the model that reads
else for x in $parts; do browser "$x" 1200m || failed=1; api_mem "$x"; done; fi
for x in $parts; do cat browser-tests/shots/$x.log; done
# Receipts and statements are never on a disk, not even for the moment of an upload.
if "$engine" logs $name-web 2>&1 | grep -q 'buffered to a temporary file'; then echo 'BAD  an upload was written to a temporary file by the web server'; failed=1; else echo 'ok   no upload was written to a temporary file'; fi
exit $failed
