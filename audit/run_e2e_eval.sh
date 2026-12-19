#!/usr/bin/env bash
# E2E (Playwright vs real API+worker+practice site) then the repo's full eval run. Logs only under audit/logs.
cd "$(dirname "$0")/.."
export CHROMIUM_PATH=/opt/pw-browsers/chromium BROWSER_HOST_RULES="MAP practice.kural.local 127.0.0.1"
L=audit/logs
su postgres -c "psql -q -d kural_test -c 'DROP DATABASE IF EXISTS kural' -c 'CREATE DATABASE kural OWNER kural'" >/dev/null 2>&1
redis-cli flushdb >/dev/null
set -a; . ./.env; . ./.env.local; set +a
.venv/bin/alembic upgrade head > $L/e2e-migrate.log 2>&1
.venv/bin/python scripts/sign_skill.py > $L/e2e-sign.log 2>&1
.venv/bin/python scripts/seed.py > $L/e2e-seed.log 2>&1
pnpm --filter @kural/e2e test > $L/e2e.log 2>&1; echo "e2e exit=$?" > $L/e2e.exit
pkill -f uvicorn; pkill -f celery; pkill -f vite; sleep 2
redis-cli flushdb >/dev/null
.venv/bin/python -m evals > $L/evals.log 2>&1; echo "evals exit=$?" > $L/evals.exit
echo done > $L/e2e_eval.done
