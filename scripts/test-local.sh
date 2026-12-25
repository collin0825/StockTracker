#!/bin/sh
# The two copies for trying things out (scripts/local.sh) must not be able to act as the real application.
# In a database of its own that is thrown away; needs the backend image, like scripts/test.sh.
set -eu
cd "$(dirname "$0")/.."
engine=${ENGINE:-$(command -v podman || command -v docker)}
backend=${BACKEND_IMAGE:-localhost/twstock-backend:0.2}
name=wealth-os-local-test-$$; folder=$(mktemp -d); failed=0
trap '"$engine" rm -f -v $name >/dev/null 2>&1 || true; rm -rf "$folder"' EXIT
trap 'exit 130' INT TERM
ok() { echo "ok   $1"; }
bad() { echo "BAD  $1"; failed=1; }

# --- the settings that reach the containers
printf 'POSTGRES_PASSWORD=real\nTELEGRAM_ENABLED=true\nTELEGRAM_BOT_TOKEN=realtoken\nSCHEDULER_ENABLED=true\nCREDENTIAL_ENCRYPTION_KEY=realkey\nGRAFANA_ADMIN_PASSWORD=x\n' > "$folder/prod.env"
printf 'POSTGRES_PASSWORD=copy\nTELEGRAM_ENABLED=false\nTELEGRAM_BOT_TOKEN=\nSCHEDULER_ENABLED=false\nCREDENTIAL_ENCRYPTION_KEY=copykey\n' > "$folder/safe.env"
SETTINGS=$folder/prod.env SAFE=$folder/safe.env WEB_PORT=8188 "$engine" compose -p wealth-os-dev -f compose.yaml -f scripts/local/compose.yaml --project-directory "$folder" --env-file "$folder/prod.env" --env-file "$folder/safe.env" config > "$folder/out" 2>"$folder/err" || { cat "$folder/err"; exit 1; }
grep -qE 'realtoken|realkey|: real$|twstock:real@' "$folder/out" && bad 'a secret of the real one reaches a container' || ok 'the real bot token, key and password reach no container'
grep -qE '(TELEGRAM|SCHEDULER)_ENABLED: "true"' "$folder/out" && bad 'Telegram or schedules are on' || ok 'Telegram and schedules are off'
grep -qE '^  (scheduler|backup|mcp|webhook-gateway|prometheus|grafana):' "$folder/out" && bad 'a service that acts by itself would start' || ok 'no scheduler, backup or alerts'
[ "$(grep -c 'published:' "$folder/out")" = 1 ] && grep -q 'published: "8188"' "$folder/out" && grep -q 'host_ip: 127.0.0.1' "$folder/out" && ok 'only the web page is reachable, only from this computer' || bad 'other ports are open'
[ "$(grep -c '^    mem_limit:' "$folder/out")" = "$(grep -c '^    image:' "$folder/out")" ] && ok 'every container has a memory limit' || bad 'a container without a memory limit'
grep -q 'name: twstock-research' "$folder/out" && bad 'it would use the data of the real one' || ok 'its data has another name than the real one'

# --- a copy of the real database is clean before anything starts on it
password=throwaway-$$
"$engine" run -d --init --name $name -e POSTGRES_USER=twstock -e POSTGRES_PASSWORD=$password -e POSTGRES_DB=twstock "$(sed -n 's/^ *image: \(.*pgvector.*\)/\1/p' compose.yaml)" -c fsync=off >/dev/null
for _ in $(seq 60); do "$engine" exec $name pg_isready -q -h 127.0.0.1 -U twstock -d twstock && break; sleep 0.5; done
"$engine" run --rm --network container:$name -e DATABASE_URL="postgresql+psycopg://twstock:$password@127.0.0.1:5432/twstock" -e CREDENTIAL_ENCRYPTION_KEY="$(head -c 32 /dev/urandom | base64 | tr '+/' '-_')" -e INITIAL_ADMIN_PASSWORD=$password -e METRICS_PORT=0 "$backend" python -m app.bootstrap >/dev/null 2>&1
sql() { "$engine" exec -i $name psql -q -U twstock -d twstock -v ON_ERROR_STOP=1 "$@"; }
sql <<'S'
insert into app_settings(key,value) values ('credential:X','{"v":"gAAAAAreal"}'),('telegram_manager','{"token":"gAAAAAreal"}'),('telegram:someone','{"token":"gAAAAAreal"}'),('scheduler','{"enabled":true,"catch_up":6}') on conflict (key) do update set value=excluded.value;
insert into core.sessions(id,user_id,token_hash,created_at,last_seen_at,expires_at,ip,user_agent,remember) select 's',id,'h',now(),now(),now(),'','',false from core.users limit 1;
insert into jobs(id,kind,queue,payload,result,error,status,priority,attempts,max_attempts,scheduled_at,created_at,updated_at) values ('j','send_report','data','{}','{}','','pending',50,0,3,now(),now(),now());
S
sql < scripts/local/clean.sql
left=$(sql -At -c "select (select count(*) from app_settings where value::text like '%gAAAAA%')+(select count(*) from core.sessions)+(select count(*) from jobs where status in ('pending','running'))" </dev/null)
[ "$left" = 0 ] && ok 'secrets, sessions and waiting jobs are gone' || bad "$left secrets, sessions or jobs are left"
[ "$(sql -At -c "select value->>'enabled'||(value->>'catch_up') from app_settings where key='scheduler'" </dev/null)" = false6 ] && ok 'the schedules are switched off' || bad 'the schedules are on'
sql -c "insert into app_settings(key,value) values ('something_new','{\"key\":\"gAAAAAreal\"}')" </dev/null
if sql < scripts/local/clean.sql >/dev/null 2>&1; then bad 'a secret in an unknown place went unnoticed'; else ok 'a secret in a place nobody listed stops it'; fi

# --- sh on the Mac takes a full-width character for a part of the name before it
if LC_ALL=C grep -nE '\$[A-Za-z_][A-Za-z_0-9]*[^ -~	]' scripts/*.sh scripts/windows/*.sh; then bad 'a variable right before a full-width character: write ${name}'; else ok 'no variable right before a full-width character'; fi
exit $failed
