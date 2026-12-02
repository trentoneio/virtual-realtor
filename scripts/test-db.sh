#!/usr/bin/env bash
# Start (or reuse) the throwaway Postgres used by backend tests.
set -euo pipefail

NAME=vr-testdb

if docker ps -a --format '{{.Names}}' | grep -qx "$NAME"; then
  docker start "$NAME" >/dev/null
else
  docker run -d --name "$NAME" -p 127.0.0.1:55432:5432 \
    -e POSTGRES_USER=realtor -e POSTGRES_PASSWORD=realtor \
    -e POSTGRES_DB=realtor_test postgres:17-alpine >/dev/null
fi

for _ in $(seq 1 60); do
  if docker exec "$NAME" pg_isready -U realtor -d realtor_test >/dev/null 2>&1; then
    echo "test database ready on 127.0.0.1:55432"
    exit 0
  fi
  sleep 1
done
echo "test database did not become ready" >&2
exit 1
