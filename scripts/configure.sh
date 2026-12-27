#!/bin/sh
# Creates .env, or fills in generated secrets that are still empty (scripts/configure.py), in a
# container: this computer needs no Python.
#   sh scripts/configure.sh [FILE [feature|dev|prod]]   default: .env from config/prod.env.example; feature.* / dev.* match their own template
set -eu
root=$(cd "$(dirname "$0")/.." && pwd)
target=${1:-$root/.env}; kind=${2:-}
mkdir -p "$(dirname "$target")"; folder=$(cd "$(dirname "$target")" && pwd)
# Where compose.yaml puts daily backups unless BACKUP_DIR says otherwise (docs/backup.md); Podman does not create it.
(umask 077; mkdir -p "$HOME/.wealth-os/backups/daily")
if command -v podman >/dev/null; then set -- podman run; else set -- docker run --user "$(id -u):$(id -g)"; fi
exec "$@" --rm --network none -v "$root:/work" -v "$folder:/out" -w /work docker.io/library/python:3.13-slim python3 -B scripts/configure.py "/out/$(basename "$target")" ${kind:+"$kind"}
