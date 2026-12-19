#!/usr/bin/env bash
cd "$(dirname "$0")/.."
rm -f audit/logs/.coverage*
.venv/bin/pytest -q -p no:cacheprovider --cov=kural --cov-report= > audit/logs/cov-unit.log 2>&1
redis-cli flushall >/dev/null
.venv/bin/pytest -q -m integration tests/integration -p no:cacheprovider --cov=kural --cov-append --cov-report=term > audit/logs/cov-int.log 2>&1
echo COVDONE > audit/logs/cov.done
