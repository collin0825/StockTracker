#!/bin/sh
# Two copies of Wealth OS on the Mac to try things out. The real one runs on the Windows host (docs/local-dev.md).
# They have their own database, ports and settings, no schedules and no Telegram, and never share anything with it.
#
#   sh scripts/local.sh feature up        this checkout, with a few made-up stocks      (WEB_PORT in feature.env, default 8288)
#   sh scripts/local.sh dev up            what was merged into dev, with a copy of the real data   (WEB_PORT in dev.env, default 8188)
#   sh scripts/local.sh dev load < DUMP   replace that copy; every secret in it is removed first
#   sh scripts/local.sh dev install       take over new versions of dev by itself, every five minutes; `uninstall` stops that
#   sh scripts/local.sh feature|dev status | logs [SERVICE] | down | reset      `reset` also throws the data away
set -eu
unset WEB_PORT
here=$(cd "$(dirname "$0")" && pwd)
home=${WOS_LOCAL_HOME:-$HOME/.wealth-os}
engine=${ENGINE:-$(command -v podman || command -v docker)}
label=com.wealth-os.dev
plist=$HOME/Library/LaunchAgents/$label.plist
services='web worker-data worker-research worker-ledger worker-backtest worker-monitor'
fail() { echo "$1" >&2; exit 1; }
usage() { sed -n '5,9s/^# *//p' "$0" >&2; exit 2; }
[ $# -ge 2 ] || usage
which=$1; what=$2; shift 2
project=wealth-os-$which; folder=$home/local/$which
mkdir -p "$folder"; chmod 700 "$home" "$home/local"

random() { head -c 32 /dev/urandom | base64 | tr '+/' '-_'; }
sync_installed_copy() {
  [ "$here" != "$home/local" ] && [ -f "$home/local/local.sh" ] || return 0
  [ -f "$here/local/compose.yaml" ] && [ -f "$here/local/clean.sql" ] || return 0
  mkdir -p "$home/local/local"
  cp "$here/local/compose.yaml" "$home/local/local/compose.yaml.new" && mv "$home/local/local/compose.yaml.new" "$home/local/local/compose.yaml"
  cp "$here/local/clean.sql" "$home/local/local/clean.sql.new" && mv "$home/local/local/clean.sql.new" "$home/local/local/clean.sql"
  cp "$here/local.sh" "$home/local/local.sh.new" && mv "$home/local/local.sh.new" "$home/local/local.sh"
}
migrate_env() {
  # Legacy layout on Mac: dev.env was feature, prod.env was dev.
  # Sync the installed launchd copy first so a timer tick during migration runs the new script and waits on the lock.
  sync_installed_copy
  [ -f "$home/prod.env" ] || return 0
  # Only migrate when prod.env exists and feature.env is not there yet (or resume step 2 when prod.env exists without dev.env).
  # Never overwrite any existing file; keep exact contents and 0600 permissions.
  lock=$home/local/.migrate.lock
  n=0
  while ! mkdir "$lock" 2>/dev/null; do
    n=$((n + 1)); [ "$n" -le 30 ] || fail '設定檔搬移鎖定逾時，請稍後再試'
    sleep 0.2
  done
  # If a previous timer run is actively updating dev, wait briefly for it to finish before moving prod.env.
  b=0
  while [ -d "$home/local/dev/busy" ] && [ -z "$(find "$home/local/dev/busy" -mmin +5 2>/dev/null)" ] && [ "$b" -lt 30 ]; do
    b=$((b + 1)); sleep 0.5
  done
  if [ -f "$home/prod.env" ] && [ ! -e "$home/feature.env" ] && [ -f "$home/dev.env" ]; then
    mv -n "$home/dev.env" "$home/feature.env"
    [ ! -e "$home/dev.env" ] && [ -f "$home/feature.env" ] || { rmdir "$lock" 2>/dev/null || true; fail '搬移 dev.env 到 feature.env 失敗'; }
    chmod 600 "$home/feature.env"
  fi
  if [ -f "$home/prod.env" ] && [ ! -e "$home/dev.env" ]; then
    mv -n "$home/prod.env" "$home/dev.env"
    [ ! -e "$home/prod.env" ] && [ -f "$home/dev.env" ] || { rmdir "$lock" 2>/dev/null || true; fail '搬移 prod.env 到 dev.env 失敗'; }
    chmod 600 "$home/dev.env"
  fi
  if [ -f "$home/prod.env" ]; then
    rmdir "$lock" 2>/dev/null || true
    fail "${home} 同時存在 feature.env、dev.env 與 prod.env，為避免讀錯設定已停止，請人工確認後移除不需要的檔案"
  fi
  rmdir "$lock" 2>/dev/null || true
}
ensure_links() {
  cfg=${WOS_CONFIG_DIR:-}
  if [ -z "$cfg" ]; then
    [ "$here" != "$home/local" ] && [ -d "$here/../config" ] || return 0
    cfg=$(cd "$here/../config" && pwd)
  fi
  [ -d "$cfg" ] || return 0
  for name in feature.env dev.env; do
    target=$home/$name; link=$cfg/$name
    [ -f "$target" ] || continue
    if [ -L "$link" ]; then
      [ "$(readlink "$link")" = "$target" ] || ln -sfn "$target" "$link"
    elif [ ! -e "$link" ]; then
      ln -s "$target" "$link"
    fi
  done
}
migrate_env
case $which in
  feature)
    root=$(cd "$here/.." && pwd); default_port=8288; tag=feature; prefix=localhost/twstock-; file=$root/compose.yaml
    settings=$home/feature.env; safe=$settings ;;
  dev)
    default_port=8188; tag=dev; prefix=${IMAGES:-ghcr.io/collin0825/stocktracker/}; file=$folder/compose.yaml
    settings=$home/dev.env; safe=$home/local/safe.env ;;
  *) usage ;;
esac

read_port() {
  p=
  if [ -f "$settings" ]; then
    p=$(awk '/^WEB_PORT=/{sub(/^WEB_PORT=/, ""); v=$0} END{gsub(/^[ \t]+|[ \t\r]+$/, "", v); print v}' "$settings")
  fi
  echo "${p:-$default_port}"
}
ensure_port() {
  if ! grep -q '^WEB_PORT=' "$settings"; then
    # Append only WEB_PORT without altering any other line, permissions, or printing the file.
    if [ -s "$settings" ] && [ -n "$(tail -c 1 "$settings")" ]; then printf '\n' >> "$settings"; fi
    printf 'WEB_PORT=%s\n' "$default_port" >> "$settings"
  fi
  port=$(awk '/^WEB_PORT=/{sub(/^WEB_PORT=/, ""); v=$0} END{gsub(/^[ \t]+|[ \t\r]+$/, "", v); print v}' "$settings")
  case $port in ''|*[!0-9]*) fail "${settings} 的 WEB_PORT 不是有效的連接埠數字" ;; esac
  [ "$port" -ge 1 ] && [ "$port" -le 65535 ] || fail "${settings} 的 WEB_PORT 超出連接埠範圍（1-65535）"
}

prepare() {
  if [ $which = feature ]; then
    [ -f "$settings" ] || sh "$root/scripts/configure.sh" "$settings" feature
  else
    [ -f "$settings" ] || fail "找不到 ${settings}。把正式版的設定檔複製成這個檔名，並限制成只有自己能讀（chmod 600）"
    # The settings of the real one, except what would let this copy act as the real one.
    [ -f "$safe" ] || (umask 077; { echo "POSTGRES_PASSWORD=$(random | tr -d '=_-')"; echo "CREDENTIAL_ENCRYPTION_KEY=$(random)"; echo SCHEDULER_ENABLED=false; echo TELEGRAM_ENABLED=false; echo ALLOW_PAID_LLM=false
      for x in TELEGRAM_BOT_TOKEN TELEGRAM_CHAT_ID OPENAI_API_KEY GEMINI_API_KEY ANTHROPIC_API_KEY APP_TOKEN MCP_TOKEN MARKET_INGEST_TOKEN BACKUP_ENCRYPTION_KEY BACKUP_DIR; do echo "$x="; done; } > "$safe")
  fi
  ensure_port
  ensure_links
}
compose() {
  IMAGE_PREFIX=$prefix IMAGE_TAG=$tag SETTINGS=$settings SAFE=$safe \
    "$engine" compose -p "$project" --project-directory "$folder" -f "$file" -f "$here/local/compose.yaml" --env-file "$settings" --env-file "$safe" "$@"
}
quietly() { "$@" >"$folder/last.log" 2>&1 || { tail -n 25 "$folder/last.log" >&2; return 1; }; }   # compose is noisy
sql() { "$engine" exec -i "$project-postgres-1" psql -q -U twstock -v ON_ERROR_STOP=1 "$@"; }
running() { [ "$("$engine" inspect --format '{{.State.Running}}' "$project-api-1" 2>/dev/null)" = true ]; }
revision() { "$engine" image inspect --format '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$prefix$1:$tag" 2>/dev/null | cut -c1-7; }
now() { "$engine" inspect --format '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$project-api-1" 2>/dev/null | cut -c1-7; }   # what runs, not what was downloaded
image() { "$engine" image inspect --format '{{.Id}}' "$prefix$1:$tag" 2>/dev/null; }

start() {
  quietly compose up -d --no-build --remove-orphans $services || fail '沒有啟動成功，以上是紀錄'
  for _ in $(seq 60); do curl -fsS -m 3 "http://127.0.0.1:$port/api/v1/auth/status" 2>/dev/null | grep -q setup_required && return; sleep 2; done
  compose logs --no-color --tail 25 migrate api >&2 || true; fail '啟動了，但網頁沒有回應，以上是紀錄'
}
# The compose file of the version itself, as on the real host.
take() { "$engine" run --rm --network none --user 0 --entrypoint cat "${prefix}backend:dev" /app/release/compose.yaml > "$file.new" && mv "$file.new" "$file"; }
pull() { for x in backend web; do "$engine" pull -q "$prefix$x:dev" >/dev/null || return 1; done; }

up_feature() {
  echo '建置這個資料夾的程式…'
  for x in backend:backend web:frontend; do "$engine" build -q --label "org.opencontainers.image.revision=$(git -C "$root" rev-parse HEAD)" -t "$prefix${x%%:*}:$tag" -f "$root/${x##*:}/Dockerfile" "$root" >/dev/null || fail '建置失敗'; done
  start
  stocks=$(sql -d twstock -At -c 'select count(*) from instruments' </dev/null) || fail '讀不到資料庫'
  [ "$stocks" != 0 ] || "$engine" exec -i "$project-api-1" python - < "$root/browser-tests/market.py" >/dev/null || fail '測試資料沒有放進去'
  echo "已啟動：http://localhost:$port"
  echo "第一次登入：帳號 admin，密碼在 $settings 的 INITIAL_ADMIN_PASSWORD"
}
up_dev() {
  [ -f "$folder/loaded" ] || fail '還沒有資料。先執行：sh scripts/local.sh dev load < 正式資料庫的匯出檔'
  pull || fail '下載 dev 的映像失敗'
  take; start; touch "$folder/on"
  echo "已啟動 dev 版本 $(revision backend)：http://localhost:${port}（帳號密碼和正式版相同）"
}
load() {
  [ ! -t 0 ] || fail '用法：sh scripts/local.sh dev load < 正式資料庫的匯出檔'
  exec 3<&0 </dev/null   # the dump is for pg_restore only; every command before it would read some of it
  [ -f "$file" ] || { pull || fail '下載 dev 的映像失敗'; take; }
  rm -f "$folder/loaded"
  quietly compose down --remove-orphans; quietly compose up -d --no-build --wait postgres || fail '資料庫沒有啟動'
  gone() { sql -d postgres -c 'set client_min_messages=warning' -c 'drop database if exists twstock with (force)'; }
  # A copy that is not completely clean must not stay, let alone be started.
  trap 'status=$?; trap - EXIT; [ $status = 0 ] || { gone; compose down >/dev/null 2>&1; echo "沒有載入，副本已刪除" >&2; }; exit $status' EXIT
  gone; sql -d postgres -c 'create database twstock'
  "$engine" exec -i "$project-postgres-1" pg_restore -U twstock -d twstock --no-privileges --single-transaction --exit-on-error <&3
  sql -d twstock < "$here/local/clean.sql"
  trap - EXIT; touch "$folder/loaded"
  echo "已載入 $(sql -d twstock -At -c 'select pg_size_pretty(pg_database_size(current_database()))')，憑證與登入紀錄都已清除"
}
update() {
  # For the timer: only while dev is switched on, and quiet unless something happens.
  [ -f "$folder/on" ] && "$engine" info >/dev/null 2>&1 || exit 0
  mkdir "$folder/busy" 2>/dev/null || { [ -z "$(find "$folder/busy" -mmin +30)" ] || rmdir "$folder/busy"; exit 0; }
  trap 'rmdir "$folder/busy"' EXIT
  before="$(image backend) $(image web)"; pull 2>/dev/null || exit 0
  new=$(revision backend); [ "$new" = "$(revision web)" ] || exit 0   # the images of one version come one after the other
  old=$("$engine" inspect --format '{{.Image}}' "$project-api-1" 2>/dev/null || true)
  if running && [ "$old" = "$(image backend)" ] || [ "$new" = "$(cat "$folder/failed" 2>/dev/null)" ]; then exit 0; fi
  echo "$(date '+%F %T') 更新到 $new"
  if (take && start); then rm -f "$folder/failed"; echo "$(date '+%F %T') 完成"; 
    for x in $before; do case " $(image backend) $(image web) " in *" $x "*) ;; *) "$engine" image rm "$x" >/dev/null 2>&1 || true ;; esac; done   # only what this replaced
  else echo "$new" > "$folder/failed"; osascript -e "display notification \"版本 $new 沒有啟動成功\" with title \"Wealth OS dev\"" 2>/dev/null || true; exit 1; fi
}
install() {
  [ "$(uname)" = Darwin ] || fail '計時器只支援 macOS'
  [ ! -f "$settings" ] || ensure_port
  ensure_links
  [ "$here" = "$home/local" ] || { mkdir -p "$home/local/local"; cp "$here/local.sh" "$home/local/local.sh.new" && mv "$home/local/local.sh.new" "$home/local/local.sh"; cp "$here/local/compose.yaml" "$home/local/local/compose.yaml.new" && mv "$home/local/local/compose.yaml.new" "$home/local/local/compose.yaml"; cp "$here/local/clean.sql" "$home/local/local/clean.sql.new" && mv "$home/local/local/clean.sql.new" "$home/local/local/clean.sql"; }
  mkdir -p "$(dirname "$plist")"
  cat > "$plist" <<X
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$label</string>
  <key>ProgramArguments</key><array><string>/bin/sh</string><string>$home/local/local.sh</string><string>dev</string><string>update</string></array>
  <key>EnvironmentVariables</key><dict><key>PATH</key><string>$(dirname "$engine"):/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin</string></dict>
  <key>StartInterval</key><integer>300</integer>
  <key>StandardOutPath</key><string>$folder/update.log</string><key>StandardErrorPath</key><string>$folder/update.log</string>
</dict></plist>
X
  launchctl bootout "gui/$(id -u)/$label" 2>/dev/null || true
  launchctl bootstrap "gui/$(id -u)" "$plist"
  echo "已安裝：dev 啟動時，每 5 分鐘檢查一次新版；紀錄在 $folder/update.log"
}

case $what in
  up) prepare; up_$which ;;
  load) [ $which = dev ] || usage; prepare; load ;;
  update) [ $which = dev ] || usage; prepare; update ;;
  install) [ $which = dev ] || usage; install ;;
  uninstall) launchctl bootout "gui/$(id -u)/$label" 2>/dev/null || true; rm -f "$plist"; echo '已停止自動更新 dev' ;;
  down) prepare; rm -f "$folder/on"; [ ! -f "$file" ] || quietly compose down --remove-orphans; echo '已停止，資料保留' ;;
  reset) prepare; rm -f "$folder/on" "$folder/loaded"; [ ! -f "$file" ] || quietly compose down --remove-orphans -v; echo '已停止，資料已刪除' ;;
  status) port=$(read_port)
    running && echo "執行中：http://localhost:${port}，版本 $(now)" || echo '沒有在執行'
    "$engine" ps --filter "name=^$project-" --format '{{.Names}}  {{.Status}}' ;;
  logs) prepare; compose logs --no-color --tail 100 "$@" ;;
  *) usage ;;
esac
