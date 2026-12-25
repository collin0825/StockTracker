#!/bin/sh
# Moves Wealth OS to another host: stops the application here and packs the database, its row counts
# and the settings into FOLDER. Only container commands; nothing on this computer is deleted.
#   sh scripts/export.sh FOLDER
# On Windows Server run setup.ps1 from that folder; on Ubuntu `sudo sh setup.sh FOLDER`. See docs/windows-server.md.
set -eu
umask 077
project=twstock-research
image=ghcr.io/collin0825/stocktracker/backend
root=$(cd "$(dirname "$0")/.." && pwd)
engine=$(command -v podman || command -v docker) || { echo '找不到 podman 或 docker' >&2; exit 1; }
fail() { echo "$1" >&2; exit 1; }
[ $# = 1 ] || fail '用法：sh scripts/export.sh 資料夾'
folder=$1
[ -f "$root/.env" ] || fail "找不到 $root/.env"
[ ! -e "$folder" ] || [ -z "$(ls -A "$folder")" ] || fail "$folder 不是空的"
database=$project-postgres-1
"$engine" exec "$database" pg_isready -q -U twstock || fail '資料庫沒有在執行，請先啟動系統'
"$engine" manifest inspect "$image:latest" >/dev/null 2>&1 || fail 'GitHub 還沒有發佈 latest 映像。先合併到 main 並等 GitHub Actions 完成，新主機才有版本可以執行'
mkdir -p "$folder"
# ExFAT and similar disks ignore permissions, so everybody on this computer could read the keys.
chmod 755 "$folder"; before=$(ls -ld "$folder" | cut -c1-10); chmod 700 "$folder"
[ "$before" = drwxr-xr-x ] && [ "$(ls -ld "$folder" | cut -c1-10)" = drwx------ ] || { rmdir "$folder"; fail '這個磁碟無法限制誰能讀取，請改放在電腦的內建硬碟'; }

# Two running copies would send every report twice and their ledgers would drift apart.
services=$("$engine" ps --format '{{.Names}}' | grep "^$project-" | grep -vx "$database" || true)
echo "停止 $(echo $services | wc -w | tr -d ' ') 個服務"
back() { status=$?; trap - EXIT; [ $status = 0 ] || { echo '匯出失敗，重新啟動原本的服務' >&2; rm -f "$folder/database.dump"; [ -z "$services" ] || "$engine" start $services >/dev/null; }; exit $status; }
trap back EXIT
trap 'exit 130' INT TERM
[ -z "$services" ] || "$engine" stop $services >/dev/null
"$engine" exec "$database" pg_dump -Fc --no-privileges -U twstock twstock > "$folder/database.dump"
"$engine" exec -i "$database" pg_restore --list < "$folder/database.dump" >/dev/null
"$engine" exec "$database" psql -U twstock -d twstock -At -v ON_ERROR_STOP=1 -c "select json_object_agg(schemaname||'.'||tablename,(xpath('/row/c/text()',query_to_xml(format('select count(*) as c from %I.%I',schemaname,tablename),false,true,'')))[1]::text::bigint) from pg_tables where schemaname not in ('pg_catalog','information_schema')" > "$folder/counts.json"
cp "$root/.env" "$folder/wealth-os.env"
cp "$root/scripts/deploy.py" "$root/scripts/windows/setup.ps1" "$root/scripts/windows/setup.sh" "$folder/"
trap - EXIT INT TERM

# The timer on this Mac would only report that the services stopped.
if command -v launchctl >/dev/null; then
  launchctl bootout "gui/$(id -u)/com.wealth-os.deploy" 2>/dev/null || true
  rm -f "$HOME/Library/LaunchAgents/com.wealth-os.deploy.plist"
fi
echo "已打包到 ${folder}（$(du -h "$folder/database.dump" | cut -f1)）。裡面有全部帳務資料與金鑰，搬完請刪除"
echo "這台電腦的資料沒有刪除；要改回這裡執行：$(basename "$engine") start" $services
