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
wx env | grep -q '^DATABASE_URL=.*kural_worker:' || fail "worker is not using its own database role"
wx env | grep -q '^DATABASE_URL=.*//kural:kural@' && fail "worker has the owner database login"
pass "worker uses the least-privilege database role"
for svc in forge-sandbox maintenance; do
  docker compose exec -T "$svc" sh -c 'test -z "$JWT_SECRET" && test -z "$GUARD_SIGNING_KEYS"' \
    || fail "$svc holds an API secret"
done
pass "forge-sandbox and maintenance hold no JWT secret or Guard key"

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
