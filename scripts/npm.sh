#!/bin/sh
# Run npm for the frontend inside Docker (no Node on the host).
# Usage: scripts/npm.sh install | run test -- --run | run build ...
set -eu
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TTY=""
[ -t 0 ] && TTY="-it"
mkdir -p "$ROOT/.docker/npm-cache"
exec docker run --rm $TTY -u "$(id -u):$(id -g)" \
  -e npm_config_cache=/npm-cache -e VITE_API_TARGET \
  --add-host=host.docker.internal:host-gateway \
  -v "$ROOT/.docker/npm-cache":/npm-cache \
  -v "$ROOT/frontend":/app -w /app -p 5173:5173 \
  node:22-alpine npm "$@"
