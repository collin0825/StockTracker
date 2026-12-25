#!/bin/sh
# Prepares a fresh Ubuntu (WSL2 distribution or Hyper-V VM) to run Wealth OS: Docker Engine from
# Ubuntu's own packages, then scripts/deploy.py as a system timer. Safe to run again.
#   sudo sh setup.sh            only prepare the machine
#   sudo sh setup.sh FOLDER     also take over the data packed by scripts/export.sh
set -eu
[ "$(id -u)" = 0 ] || { echo '請用 root 或 sudo 執行' >&2; exit 1; }
[ -d /run/systemd/system ] || { echo 'systemd 沒有在執行' >&2; exit 1; }
if ! docker compose version >/dev/null 2>&1; then
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -q
  apt-get install -yq --no-install-recommends docker.io docker-compose-v2 python3 ca-certificates
fi
systemctl enable --now docker
docker info >/dev/null
echo "Docker $(docker version --format '{{.Server.Version}}') 已就緒"
if [ -n "${1:-}" ]; then
  if systemctl is-enabled wealth-os-deploy.timer >/dev/null 2>&1; then echo '已經安裝過，略過匯入'; else
    python3 "$1/deploy.py" install --channel latest --interval 300 --from "$1"
  fi
fi
