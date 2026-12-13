#!/usr/bin/env bash
# Starts the API on Render: the database roles and settings, migrations and the demo seed (both safe to repeat),
# then the worker (free plans have no separate worker service) and the API on Render's port. If either stops, the
# service exits so Render restarts it.
set -euo pipefail
cd /app/backend

python /app/deploy/render/prepare.py > /tmp/jg-database.env
. /tmp/jg-database.env
rm -f /tmp/jg-database.env
export MOCK_HOSPITAL_BASE_URL="http://127.0.0.1:${PORT:-10000}/mock-hospital/v1"

[ -n "${CONSOLE_ACCESS_CODE:-}" ] || echo "WARNING: CONSOLE_ACCESS_CODE is not set, so the hosted console cannot sign in." >&2
[ -n "${CORS_ORIGINS:-}" ] || echo "WARNING: CORS_ORIGINS is not set, so the hosted console cannot call the API." >&2

echo "Applying migrations and the demo seed"
python -m alembic upgrade head
python -m app.mock_hospital.seed

echo "Starting the worker and the API on port ${PORT:-10000}"
python -m arq app.journeyguard.workers.settings.WorkerSettings &
python -m uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-10000}" &

wait -n
echo "A process stopped; exiting so Render restarts the service." >&2
exit 1
