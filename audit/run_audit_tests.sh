#!/usr/bin/env bash
# One command for every adversarial audit test. FAILURES ARE EXPECTED: each failing test is a
# confirmed finding (see audit/REPORT.md) and becomes a regression test once fixed.
# Needs Postgres + Redis running (as for `make test-int`). Do not run alongside other DB suites.
set -u
cd "$(dirname "$0")/.."
export CHROMIUM_PATH="${CHROMIUM_PATH:-/opt/pw-browsers/chromium}"
export BROWSER_HOST_RULES="MAP practice.kural.local 127.0.0.1"
python -m pytest -o addopts="" -q audit/tests --ignore=audit/tests/integration -p no:cacheprovider
python audit/route_map.py > audit/logs/route_map.json   # needed by the integration sweep
python -m pytest -o addopts="" -q audit/tests/integration -p no:cacheprovider
