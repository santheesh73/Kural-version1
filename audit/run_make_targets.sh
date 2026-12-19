#!/usr/bin/env bash
# Runs the repo's own quality gates and records exit codes. Read-only w.r.t. app code.
cd "$(dirname "$0")/.."
L=audit/logs; : > $L/exitcodes.txt
run() { name=$1; shift; echo "== $name" >> $L/exitcodes.txt; "$@" > $L/$name.log 2>&1; echo "$name exit=$?" >> $L/exitcodes.txt; }
run ruff-check .venv/bin/ruff check .
run ruff-format .venv/bin/ruff format --check .
run import-linter .venv/bin/lint-imports
run mypy .venv/bin/mypy kural evals
run pnpm-lint pnpm lint
run pnpm-format pnpm format:check
run pnpm-typecheck pnpm typecheck
run unit-py .venv/bin/pytest -q -p no:cacheprovider -p no:logging
run unit-fe pnpm --filter "./apps/*" test
redis-cli flushall >/dev/null
run integration .venv/bin/pytest -q -m integration tests/integration -p no:cacheprovider -p no:logging
echo ALLDONE >> $L/exitcodes.txt
