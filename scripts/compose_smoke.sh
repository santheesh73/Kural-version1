#!/usr/bin/env bash
# Smoke test of the real docker compose stack (local only; not a deploy script).
# Prereq: make keys && make up && make migrate && make seed
set -euo pipefail
API=http://localhost:5173/api   # through the PWA's nginx, like the browser
pass() { echo "ok   - $*"; }
fail() { echo "FAIL - $*" >&2; docker compose logs --tail 80 api worker proxy >&2; exit 1; }
wx() { docker compose exec -T worker "$@"; }

for _ in $(seq 60); do curl -sf "$API/readyz" >/dev/null && break; sleep 2; done
curl -sf "$API/readyz" | grep -q '"ready":true' || fail "readyz"
pass "api ready (db, redis, proxy, keys, verified skills)"

TOKEN=$(curl -sf -XPOST "$API/auth/dev-login" -H 'content-type: application/json' \
  -d '{"display_name":"dev"}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["access_token"])')
AUTH="Authorization: Bearer $TOKEN"
# Kural offers the saved service number by its last 4 first; answer "yes".
DIALOG=$(curl -sf -XPOST "$API/runs" -H "$AUTH" -H 'content-type: application/json' \
  -d '{"utterance":"my bill","lang":"en"}' | python3 -c '
import sys, json
r = json.load(sys.stdin)
assert r["status"] == "needs_input" and r["expect"] == "profile_offer", r
print(r["dialog_id"])') || fail "no saved-number offer"
RUN=$(curl -sf -XPOST "$API/runs" -H "$AUTH" -H 'content-type: application/json' \
  -d "{\"utterance\":\"yes\",\"lang\":\"en\",\"dialog_id\":\"$DIALOG\"}" \
  | python3 -c 'import sys,json;print(json.load(sys.stdin)["run_id"])')
STATUS=""
for _ in $(seq 60); do
  STATUS=$(curl -sf "$API/runs/$RUN" -H "$AUTH" | python3 -c 'import sys,json;print(json.load(sys.stdin)["status"])')
  [[ "$STATUS" =~ ^(succeeded|blocked|failed)$ ]] && break; sleep 2
done
[ "$STATUS" = succeeded ] || fail "my bill run ended as '$STATUS'"
curl -sf "$API/runs/$RUN" -H "$AUTH" | grep -q '1234.50' || fail "bill amount missing"
curl -sf "$API/receipts/$RUN/replay" -H "$AUTH" | grep -q 'opened the website' || fail "replay"
pass "my bill: pwa nginx -> api -> worker -> squid -> practice site; receipt + replay"

[ "$(wx id -u)" = 10001 ] || fail "worker not running as uid 10001"
pass "worker runs as non-root"
wx sh -c 'touch /app/x' 2>/dev/null && fail "worker root FS is writable"
pass "worker root filesystem is read-only"
[ "$(wx sh -c 'grep CapEff /proc/self/status' | awk '{print $2}')" = 0000000000000000 ] \
  || fail "worker has capabilities"
pass "worker has no Linux capabilities"
wx env | grep -q '^GUARD_SIGNING_KEYS=$' || fail "worker has the Guard private key"
wx env | grep -q '^LLM_API_KEY=$' || fail "worker has the LLM key"
pass "worker has no Guard signing key"
for k in GUARDIAN_LINK_KEYS VAPID_PRIVATE_KEY SKILL_SIGNING_KEY; do
  wx env | grep -q "^$k=$" || fail "worker has $k"
done
pass "worker has no guardian-link, VAPID or skill signing key"
# K-01: no session-minting secret, and its own least-privilege database login.
for k in JWT_SECRET JWT_PREVIOUS_SECRETS WHATSAPP_TOKEN WHATSAPP_APP_SECRET SARVAM_API_KEY; do
  wx env | grep -q "^$k=$" || fail "worker has $k"
done
pass "worker has no JWT secret and no provider keys"
wx env | grep -q '^DATABASE_URL=.*//kural_worker@' || fail "worker is not using its own database role"
wx env | grep -q '^DATABASE_URL=.*//kural:kural@' && fail "worker has the owner database login"
pass "worker uses the least-privilege database role"
# K-23: the worker side and the API side share no network, so the worker cannot even
# resolve the API, let alone open its port. The document parser does share one network
# with the API (the API calls it), so there the lock is the API itself: it answers 403.
docker compose exec -T worker python -c '
import socket, sys
try:
    socket.create_connection(("api", 8000), timeout=3)
except OSError:
    sys.exit(0)
sys.exit(1)' || fail "worker can reach the API on port 8000"
docker compose exec -T doc-parser python -c '
import sys, urllib.error, urllib.request
try:
    urllib.request.urlopen("http://api:8000/healthz", timeout=3)
except urllib.error.HTTPError as e:
    sys.exit(0 if e.code == 403 else 1)
except OSError:
    sys.exit(0)
sys.exit(1)' || fail "doc-parser is served by the API on port 8000"
pass "worker cannot reach the API port; the API refuses the parser"
for svc in forge-sandbox maintenance; do
  docker compose exec -T "$svc" sh -c 'test -z "$JWT_SECRET" && test -z "$GUARD_SIGNING_KEYS"' \
    || fail "$svc holds an API secret"
done
pass "forge-sandbox and maintenance hold no JWT secret or Guard key"

# K-02: the API is hardened like the executor, and documents are parsed in their own container.
ax() { docker compose exec -T api "$@"; }
[ "$(ax id -u)" = 10001 ] || fail "api not running as uid 10001"
ax sh -c 'touch /app/x' 2>/dev/null && fail "api root FS is writable"
[ "$(ax sh -c 'grep CapEff /proc/self/status' | awk '{print $2}')" = 0000000000000000 ] \
  || fail "api has capabilities"
pass "api runs non-root, read-only, with no capabilities"
# K-07: the API is not the schema owner, so it cannot switch the audit log's triggers off, and
# it never holds the owner's password. The published heads reach it read-only.
ax env | grep -q '^DATABASE_URL=.*//kural_api@' || fail "api is not using the kural_api role"
for k in POSTGRES_PASSWORD OWNER_DATABASE_URL; do
  [ -z "$(ax sh -c "printenv $k" 2>/dev/null)" ] || fail "api holds the owner credential $k"
done
dbc() { docker compose exec -T api python -c "
import asyncio, sys
from sqlalchemy import text
from kural.db.session import engine
async def go():
    async with engine().begin() as c:
        await c.execute(text(sys.argv[1]))
asyncio.run(go())" "$1"; }
dbc "ALTER TABLE audit_log DISABLE TRIGGER USER" >/dev/null 2>&1 && fail "api could switch off the audit triggers"
dbc "UPDATE audit_log SET actor = 'x' WHERE seq = 1" >/dev/null 2>&1 && fail "api could rewrite the audit log"
ax sh -c 'touch /var/lib/kural/anchors/x' 2>/dev/null && fail "api can write the published audit heads"
pass "api uses the non-owner role, cannot alter the audit log, and cannot write the published heads"
px() { docker compose exec -T doc-parser "$@"; }
[ "$(px id -u)" = 10001 ] || fail "doc-parser not running as uid 10001"
px sh -c 'touch /app/x' 2>/dev/null && fail "doc-parser root FS is writable"
for k in JWT_SECRET GUARD_SIGNING_KEYS GUARD_PUBLIC_KEYS AUDIT_PEPPER FIELD_ENCRYPTION_KEYS \
         DATABASE_URL PGPASSWORD LLM_API_KEY SKILL_SIGNING_KEYS; do
  [ -z "$(px sh -c "printenv $k" 2>/dev/null)" ] || fail "doc-parser holds $k"
done
pass "doc-parser holds no secret, database login or key"
PGET='import sys,socket
try: socket.create_connection((sys.argv[1], int(sys.argv[2])), timeout=3); print("connected")
except Exception as e: print("unreachable")'
for hp in "postgres 5432" "redis 6379" "proxy 3128"; do
  [ "$(px python -c "$PGET" $hp)" = unreachable ] || fail "doc-parser can reach $hp"
done
[ "$(px python -c "$PGET" example.com 80)" = unreachable ] || fail "doc-parser has internet"
pass "doc-parser cannot reach postgres, redis, the proxy or the internet"
[ "$(ax python -c "import urllib.request as u;print(u.urlopen('http://doc-parser:9000/healthz',timeout=5).status)")" = 200 ] \
  || fail "api cannot reach doc-parser"
pass "api reaches doc-parser on the parser network"

# K-08: through nginx a forged X-Forwarded-For is dropped, so spending the login bucket as
# "someone else" does not help; and a direct hit on the API port ignores the header.
ax env | grep -q '^TRUSTED_PROXIES=.*/32' || fail "api does not trust the web containers"
code=$(curl -s -o /dev/null -w '%{http_code}' -H 'X-Forwarded-For: 203.0.113.77' "$API/healthz")
[ "$code" = 200 ] || fail "health through nginx with a forged header returned $code"
pass "api trusts only the web containers for the client address"

# K-09: Redis and Postgres refuse a client without the generated password; the API port is
# published on loopback only.
rc() { docker compose exec -T redis redis-cli "$@" 2>&1; }
rc ping | grep -q NOAUTH || fail "redis answered without a password"
docker compose exec -T redis sh -c 'REDISCLI_AUTH="$REDIS_PASSWORD" redis-cli ping' | grep -q PONG \
  || fail "redis does not accept its own password"
docker compose exec -T postgres sh -c 'PGPASSWORD=kural psql -h 127.0.0.1 -U kural -d kural -c "select 1"' \
  >/dev/null 2>&1 && fail "postgres accepted the old default password"
docker compose port api 8000 | grep -q '^127.0.0.1:' || fail "api port is not bound to loopback"
pass "redis and postgres need their generated passwords; api port is loopback-only"

PYGET='import sys,urllib.request as u
h=u.ProxyHandler({"http":sys.argv[2]} if sys.argv[2] else {})
try: print(u.build_opener(h).open(sys.argv[1],timeout=8).status)
except u.HTTPError as e: print(e.code)
except Exception as e: print("unreachable")'
[ "$(wx python -c "$PYGET" http://example.com/ '')" = unreachable ] || fail "worker reached internet directly"
pass "worker has no direct internet route"
[ "$(wx python -c "$PYGET" http://example.com/ http://proxy:3128)" = 403 ] || fail "proxy allowed example.com"
pass "squid denies non-allow-listed host (403)"
[ "$(wx python -c "$PYGET" http://practice.kural.local:8081/healthz http://proxy:3128)" = 200 ] \
  || fail "proxy blocked allow-listed practice site"
pass "squid allows the allow-listed practice site"
echo "compose smoke: all checks passed"
