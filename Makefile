# Kural v1 developer targets. Local only — no deployment targets by design.
SHELL := /bin/bash
UV ?= uv
PY := $(UV) run python

.PHONY: setup keys up down migrate seed lint type test test-int e2e fmt sign-skills gen-acl gen-types check

setup:            ## install python + node deps
	$(UV) sync
	pnpm install
	[ -f .env ] || cp .env.example .env

keys:             ## generate dev keys into .env.local (gitignored), then sign skills + ACL
	$(PY) scripts/gen_keys.py
	$(MAKE) sign-skills gen-acl

up:               ## start the full local stack
	docker compose up -d --build

down:
	docker compose down

migrate:
	$(UV) run alembic upgrade head

seed:             ## dev user, consent, encrypted profile, published signed practice skills
	$(PY) scripts/seed.py

sign-skills:
	$(PY) scripts/sign_skill.py

gen-acl:
	$(PY) scripts/gen_proxy_acl.py

gen-types:
	$(PY) scripts/gen_ts_types.py
	pnpm exec prettier --write "apps/*/src/generated/*.ts"

fmt:
	$(UV) run ruff format .
	$(UV) run ruff check --fix .
	pnpm format

lint:
	$(UV) run ruff check .
	$(UV) run ruff format --check .
	$(UV) run lint-imports
	pnpm lint
	pnpm format:check

type:
	$(UV) run mypy kural
	pnpm typecheck

test:             ## unit tests (python + frontend)
	$(UV) run pytest
	pnpm --filter "./apps/*" test

test-int:         ## needs postgres + redis + chromium (docker compose -f docker-compose.test.yml up -d)
	$(UV) run pytest -m integration tests/integration

e2e:              ## browser E2E of the PWA against the local stack (needs migrate + seed)
	pnpm --filter @kural/e2e test

check: lint type test test-int
