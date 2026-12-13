#!/usr/bin/env bash
# Boots the whole demo in one container: a fresh Postgres and Redis, the migrations and demo seed, then the API,
# the worker, the console and nginx (the only public port). If any of them stops, the container stops, so the
# platform restarts it. Every start is a clean demo database: nothing callers say outlives a restart.
set -euo pipefail

PGBIN="$(ls -d /usr/lib/postgresql/*/bin | sort -V | tail -1)"
export PGDATA="${PGDATA:-$HOME/pgdata}"
mkdir -p /tmp/nginx

# Token and webhook signing keys are made fresh for each start unless the Space sets them: the published defaults
# would let anyone sign a staff token. Sessions only need to last as long as this container does.
new_secret() { python -c "import secrets; print(secrets.token_urlsafe(48))"; }
if [ -z "${JG_JWT_SECRET:-}" ] || [ "${JG_JWT_SECRET}" = "dev-only-change-me" ]; then export JG_JWT_SECRET="$(new_secret)"; fi
if [ -z "${JG_WEBHOOK_HMAC_SECRET:-}" ] || [ "${JG_WEBHOOK_HMAC_SECRET}" = "dev-only-change-me" ]; then
  export JG_WEBHOOK_HMAC_SECRET="$(new_secret)"
fi
[ -n "${CONSOLE_ACCESS_CODE:-}" ] || echo "WARNING: CONSOLE_ACCESS_CODE is not set, so the console cannot be opened." >&2
[ -n "${WEB_CALL_KEY:-}" ] || echo "WARNING: WEB_CALL_KEY is not set, so the /call page cannot take calls." >&2
[ -n "${OPENAI_API_KEY:-}" ] || echo "WARNING: OPENAI_API_KEY is not set, so Vaani cannot answer." >&2
[ -n "${SMALLEST_API_KEY:-}" ] || echo "WARNING: SMALLEST_API_KEY is not set, so Vaani cannot hear or speak." >&2

echo "Starting Postgres and Redis"
if [ ! -s "$PGDATA/PG_VERSION" ]; then
  "$PGBIN/initdb" -D "$PGDATA" -U postgres --auth=trust -E UTF8 >/dev/null
fi
"$PGBIN/pg_ctl" -D "$PGDATA" -l "$HOME/postgres.log" -w \
  -o "-c listen_addresses=127.0.0.1 -c unix_socket_directories=/tmp" start >/dev/null
"$PGBIN/psql" -h 127.0.0.1 -U postgres -tAc "SELECT 1 FROM pg_database WHERE datname = 'hospital'" | grep -q 1 \
  || "$PGBIN/createdb" -h 127.0.0.1 -U postgres hospital
"$PGBIN/psql" -h 127.0.0.1 -U postgres -d hospital -q -v ON_ERROR_STOP=1 -f /app/infra/postgres-init.sql
redis-server --bind 127.0.0.1 --port 6379 --save "" --appendonly no --daemonize yes >/dev/null

echo "Applying migrations and the demo seed"
cd /app/backend
python -m alembic upgrade head
python -m app.mock_hospital.seed

echo "Starting the API, the worker, the console and nginx on port 7860"
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --proxy-headers --forwarded-allow-ips 127.0.0.1 &
python -m arq app.journeyguard.workers.settings.WorkerSettings &
(cd /app/frontend && exec node node_modules/next/dist/bin/next start -H 127.0.0.1 -p 3000) &
nginx -e /dev/stderr -c /app/deploy/hf/nginx.conf -g "daemon off;" &

wait -n
echo "A service stopped; exiting so the platform restarts the container." >&2
exit 1
