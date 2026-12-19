# Kural v1 developer targets. Local only — no deployment targets by design.
SHELL := /bin/bash
UV ?= uv
PY := $(UV) run python

.PHONY: setup keys up down migrate seed compose-smoke lint type test test-int e2e fmt sign-skills gen-acl gen-acl-db forge-record gen-types bench-voice bench-local record-planner check eval eval-docs

setup:            ## install python + node deps
	$(UV) sync
	pnpm install
	[ -f .env ] || cp .env.example .env

keys:             ## generate dev keys into .env.local (gitignored), then sign skills + ACL
	$(PY) scripts/gen_keys.py --add-missing
	$(MAKE) sign-skills gen-acl

up:               ## start the full local stack
	docker compose up -d --build --wait

down:
	docker compose down

# Inside the api container when the compose stack is up (the DB is on an internal-only
# network); otherwise on the host (native postgres/redis dev setup).
IN_API = docker compose ps --status running -q api 2>/dev/null | grep -q .

# The schema and the roles are created with the schema OWNER's login (K-07), which only this step
# has: a one-shot `migrate` container in compose (it reads .env.postgres), or on the host the
# same file. The API itself connects as the non-owner `kural_api`.
migrate:          ## schema, then the least-privilege roles of the API/worker/sandbox/maintenance (K-01, K-07)
	@if $(IN_API); then docker compose --profile tools run --rm migrate; \
	else $(UV) run alembic upgrade head && $(PY) scripts/db_roles.py; fi

seed:             ## dev user, consent, encrypted profile, published signed practice skills
	@if $(IN_API); then docker compose exec -T api python scripts/seed.py; \
	else $(PY) scripts/seed.py; fi

compose-smoke:    ## after `make up migrate seed`: end-to-end + sandbox checks against the containers
	./scripts/compose_smoke.sh

sign-skills:
	$(PY) scripts/sign_skill.py

gen-acl:
	$(PY) scripts/gen_proxy_acl.py

gen-acl-db:       ## ACL incl. skills published / in review via the admin app; reload proxy after
	$(PY) scripts/gen_proxy_acl.py --from-db

forge-record:     ## Skill Forge: make forge-record URL=https://site/start OUT=rec.json (headed)
	$(PY) scripts/forge_record.py $(URL) -o $(or $(OUT),recording.json)

bench-voice:      ## voice latency (configured providers; fake by default)
	$(PY) scripts/bench_voice.py -n 20

bench-local:      ## local-mode latency per stage (planner, voice, OCR) with the configured providers
	$(PY) scripts/bench_local.py -n 10

record-planner:   ## re-record planner suite against the configured LLM (needs a key)
	$(PY) scripts/record_planner.py

eval:             ## evals (injection, drift, dialect, latency, leak, languages, telephony, documents, reminders, forms, forge, explore, local) -> eval_runs (needs migrate)
	$(PY) -m evals --record

eval-docs:        ## run the evals and rewrite the results block of docs/evals.md
	$(PY) -m evals --update-docs

gen-types:
	$(PY) scripts/gen_ts_types.py
	$(PY) scripts/gen_ts_client.py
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
	$(UV) run mypy kural evals
	pnpm typecheck

test:             ## unit tests (python + frontend)
	$(UV) run pytest
	pnpm --filter "./apps/*" test

test-int:         ## needs postgres + redis + chromium (docker compose -f docker-compose.test.yml up -d)
	$(UV) run pytest -m integration tests/integration

e2e:              ## browser E2E of the PWA against the local stack (needs migrate + seed)
	pnpm --filter @kural/e2e test

check: lint type test test-int
