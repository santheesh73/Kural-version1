#!/usr/bin/env bash
# Starts API + executor worker (without the Guard private key) for the E2E slice.
# Assumes: postgres/redis up, `make keys migrate seed` done. Local-only; not a deploy script.
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; [ -f .env ] && . ./.env; [ -f .env.local ] && . ./.env.local; set +a
(env -u GUARD_SIGNING_KEYS -u SKILL_SIGNING_KEY uv run celery -A kural.executor.tasks worker \
  --loglevel=WARNING --concurrency=2 &)
exec uv run uvicorn --factory kural.api.app:create_app --port 8000
