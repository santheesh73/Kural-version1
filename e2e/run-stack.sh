#!/usr/bin/env bash
# Starts API + executor workers for the E2E slice. The API gets the full local config; each
# executor process gets ONLY what its compose service gets (its own database role, no JWT
# secret, no private keys; audit K-01) and runs from an empty directory so it cannot read
# .env.local. Assumes: postgres/redis up, `make keys migrate seed` done (migrate also
# creates the database roles). Local-only; not a deploy script.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$PWD"
set -a; [ -f .env ] && . ./.env; [ -f .env.local ] && . ./.env.local; set +a
EMPTY="$(mktemp -d)"
exec_proc() { # component queue concurrency
  # One KEY=value per line (values may hold spaces, e.g. BROWSER_HOST_RULES).
  local -a vars
  mapfile -t vars < <(cd "$ROOT" && uv run python -m scripts.executor_env "$1")
  (cd "$EMPTY" && env -i PATH="$PATH" HOME="$EMPTY" "${vars[@]}" \
    "$ROOT/.venv/bin/celery" -A kural.executor.tasks worker -Q "$2" \
    --loglevel=WARNING --concurrency="$3" -n "$1@%h" &)
}
exec_proc worker celery 2
exec_proc maintenance maintenance 1
exec uv run uvicorn --factory kural.api.app:create_app --port 8000
