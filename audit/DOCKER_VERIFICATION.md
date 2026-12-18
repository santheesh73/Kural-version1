# Docker verification (after Batch 1-3)

Run on 2026-12-18 in the audit session's container, with a real Docker daemon (`dockerd` 29.9, started for this
check and stopped afterwards) and the repo's own `docker-compose.yml`. Raw output below is unedited.

## What was and was not run for real

| Part | Real? |
|---|---|
| `docker-compose.yml` as committed (networks, `read_only`, `cap_drop`, `no-new-privileges`, limits, users, env) | **Yes**, `docker compose up --no-build` |
| Postgres 16, Redis 7 (with the generated passwords), Squid proxy with the generated allow-list | **Yes**, the real images |
| API, doc-parser, worker, forge-sandbox, maintenance, beat, practice site | **Yes, but from a verification-only Dockerfile** (see below) |
| Chromium inside the worker, ffmpeg in the API, Tesseract in the parser | **No** |
| PWA and admin (nginx) images | **No** (not built; they need nothing from this audit) |

**Why a different Dockerfile.** This session's network refuses `ghcr.io`'s blob host (the `uv` copy in
`infra/docker/python.Dockerfile`), Debian's apt mirror and the Playwright download. So I built the same `base`, `api`,
`parser`, `worker` and `practice_site` stages from a copy kept outside the repo (not committed) that installs `uv`
from PyPI and leaves out the three apt/Playwright steps. Everything that decides the properties below (user,
filesystem, capabilities, networks, env, code) is identical; what is missing is the tools those steps install. So:
the worker **cannot run a real browser job here** and the repo's own Dockerfile was **not** built (UNVERIFIED:
that `playwright install` and the two `apt-get` steps still succeed on a network that allows them; CI's
`compose-smoke` job builds them).

## Result summary

| Requirement | Result | Evidence |
|---|---|---|
| Worker runs as non-root | **PASS** | uid 10001 (`kural`), section 1 |
| Worker root filesystem read-only | **PASS** | `touch /` and `touch /app` fail with "Read-only file system", section 1 |
| Capabilities dropped, no privilege escalation | **PASS** | `CapEff` 0, `NoNewPrivs` 1, seccomp on, `cap_drop=[ALL]`, not privileged |
| Worker has no direct internet | **PASS** | no route to 1.1.1.1 / 8.8.8.8, no DNS, section 2 |
| Non-allow-listed host blocked | **PASS** | 403 from Squid for example.com, a look-alike suffix, a look-alike prefix, an unlisted official-looking domain, port 22 and a bare IP, section 3 |
| Allow-listed host reachable only through the proxy | **PASS** | `practice.kural.local:8081` -> 200 through Squid, `TCP_MISS/200` in its log, section 3 |
| Parser holds no secrets | **PASS** | no secret-named variable but the Python image's public `GPG_KEY` id; no DB/Redis/JWT/Guard/field-key variable; no key files, section 4 |
| Parser cannot read the Guard key | **PASS** | the key is in neither its environment nor its filesystem; it is on no network with Postgres or Redis, section 2 and 4 |
| Parser has no database, Redis or internet | **PASS** | `postgres`, `redis`, `proxy` do not resolve; no route out, section 2 |
| API non-root, read-only, caps dropped, limited | **PASS** | section 1 |
| Worker cannot act as a user or an admin | **PASS** | every user/admin route answers 401 to it; its DB role cannot read `users`, touch `audit_log` or drop a table, sections 5 and 6 |

## What the run found (and what was fixed)

1. **A real bug in the repo, fixed in `7e30456`.** The first `docker compose up` gave `readyz: db false, redis false`. The
   `api` service writes its own `environment:` block, and a YAML merge (`<<: *py-env`) is shallow, so the block replaced the
   shared one and the API fell back to the `localhost` URLs in `.env`. Static checks and the integration suite (which does
   not use compose) could not see this; it came in with the K-02 change. Fixed by repeating the two URLs in the `api`
   block; `tests/unit/test_compose_env.py` now fails without the fix (checked) and guards every Python service.
2. **New observation, not fixed (Low): the executor and parser containers can reach the API's port.** The worker and the
   parser are on a network shared with the API, so `api:8000` is reachable from both (section 5). They hold no token and no
   secret, so every protected route refused them (401), and in production `dev-login` is refused (K-03). But the worker has
   no reason to reach the API at all, and the parser only needs it to be reachable in the other direction. Listed in the
   re-audit as a hardening item for the Medium/Low batch. (The `dev-login` 200 in section 5 is this stack running with
   `KURAL_ENV=dev`, as `.env.example` ships; production refuses it, see `tests/unit/test_safety.py`.)
3. **The worker holds `FIELD_ENCRYPTION_KEYS`** (section 4). That is by design: it decrypts the profile fields it types
   into a page. It does not hold the JWT secret, any signing key, or any provider key. Recorded so nobody reads
   "no secrets in the worker" as "no key material".

## Raw output

### 1. Hardening of each container (`docker inspect` and from inside)
```
### api
user=kural readonly_rootfs=true cap_drop=[ALL] cap_add=<no value> sec=[no-new-privileges:true] privileged=false mem=2147483648 pids=512 nano_cpus=2000000000
networks=kural_backend kural_frontend kural_parser 
id: uid=10001(kural) gid=10001(kural) groups=10001(kural)
CapEff:	0000000000000000 NoNewPrivs:	1 Seccomp:	2 
touch: cannot touch '/rootfs-write-test': Read-only file system
touch: cannot touch '/app/write-test': Read-only file system
tmp writable
### doc-parser
user=kural readonly_rootfs=true cap_drop=[ALL] cap_add=<no value> sec=[no-new-privileges:true] privileged=false mem=2147483648 pids=256 nano_cpus=2000000000
networks=kural_parser 
id: uid=10001(kural) gid=10001(kural) groups=10001(kural)
CapEff:	0000000000000000 NoNewPrivs:	1 Seccomp:	2 
touch: cannot touch '/rootfs-write-test': Read-only file system
touch: cannot touch '/app/write-test': Read-only file system
tmp writable
### worker
user=kural readonly_rootfs=true cap_drop=[ALL] cap_add=<no value> sec=[no-new-privileges:true] privileged=false mem=2147483648 pids=512 nano_cpus=2000000000
networks=kural_backend kural_egress 
id: uid=10001(kural) gid=10001(kural) groups=10001(kural)
CapEff:	0000000000000000 NoNewPrivs:	1 Seccomp:	2 
touch: cannot touch '/rootfs-write-test': Read-only file system
touch: cannot touch '/app/write-test': Read-only file system
tmp writable
### forge-sandbox
user=kural readonly_rootfs=true cap_drop=[ALL] cap_add=<no value> sec=[no-new-privileges:true] privileged=false mem=1073741824 pids=256 nano_cpus=1000000000
networks=kural_backend 
id: uid=10001(kural) gid=10001(kural) groups=10001(kural)
CapEff:	0000000000000000 NoNewPrivs:	1 Seccomp:	2 
touch: cannot touch '/rootfs-write-test': Read-only file system
touch: cannot touch '/app/write-test': Read-only file system
tmp writable
### maintenance
user=kural readonly_rootfs=true cap_drop=[ALL] cap_add=<no value> sec=[no-new-privileges:true] privileged=false mem=536870912 pids=128 nano_cpus=500000000
networks=kural_backend 
id: uid=10001(kural) gid=10001(kural) groups=10001(kural)
CapEff:	0000000000000000 NoNewPrivs:	1 Seccomp:	2 
touch: cannot touch '/rootfs-write-test': Read-only file system
touch: cannot touch '/app/write-test': Read-only file system
tmp writable
### beat
user=kural readonly_rootfs=true cap_drop=[ALL] cap_add=<no value> sec=[no-new-privileges:true] privileged=false mem=268435456 pids=64 nano_cpus=250000000
networks=kural_backend 
id: uid=10001(kural) gid=10001(kural) groups=10001(kural)
CapEff:	0000000000000000 NoNewPrivs:	1 Seccomp:	2 
touch: cannot touch '/rootfs-write-test': Read-only file system
touch: cannot touch '/app/write-test': Read-only file system
tmp writable
```

### 2. Network reach from the worker and from the parser (`socket.create_connection`, 4 s timeout)
```
=== worker
direct internet 1.1.1.1:443      blocked (OSError: [Errno 101] Network is unreachable)
direct internet 8.8.8.8:53       blocked (OSError: [Errno 101] Network is unreachable)
DNS example.com                  blocked (gaierror: [Errno -3] Temporary failure in name resolution)
postgres                         CONNECTED
redis                            CONNECTED
api:8000                         CONNECTED
doc-parser:9000                  blocked (gaierror: [Errno -3] Temporary failure in name resolution)
proxy:3128                       CONNECTED
=== doc-parser
direct internet 1.1.1.1:443      blocked (OSError: [Errno 101] Network is unreachable)
direct internet 8.8.8.8:53       blocked (OSError: [Errno 101] Network is unreachable)
DNS example.com                  blocked (gaierror: [Errno -3] Temporary failure in name resolution)
postgres                         blocked (gaierror: [Errno -3] Temporary failure in name resolution)
redis                            blocked (gaierror: [Errno -3] Temporary failure in name resolution)
api:8000                         CONNECTED
doc-parser:9000                  CONNECTED
proxy:3128                       blocked (gaierror: [Errno -3] Temporary failure in name resolution)
```

### 3. Egress proxy, from the worker
CONNECT requests (the way a browser tunnels HTTPS):
```
CONNECT example.com:443  -> HTTP/1.1 403 Forbidden
CONNECT practice.kural.local.evil.com:443  -> HTTP/1.1 403 Forbidden
CONNECT evil-practice.kural.local:443  -> HTTP/1.1 403 Forbidden
CONNECT www.tnpdcl.org:443  -> HTTP/1.1 403 Forbidden
CONNECT practice.kural.local:443  -> HTTP/1.1 503 Service Unavailable
CONNECT practice.kural.local:22   -> HTTP/1.1 403 Forbidden
CONNECT 8.8.8.8:443  -> HTTP/1.1 403 Forbidden
```
Plain HTTP through the proxy (the practice site is served on 8081):
```
http://practice.kural.local:8081/ -> 200 <!doctype html><html lang="en"><head><meta charset="utf-8"> 
http://example.com/ -> HTTP 403
```
Squid's own log for these: `TCP_DENIED/403` for every blocked line above, `TCP_MISS/200 GET http://practice.kural.local:8081/` for
the allowed one. (An earlier `503` for the allowed host in the run was my verification image missing the practice site's
`CMD`, fixed and re-run; it is not a repo problem.)

### 4. Secrets inside the parser and the worker
(variable names and "SET/EMPTY" only; no value is printed)
```
=== doc-parser
env names that look secret: {'GPG_KEY': 'SET'}
total env vars: 17
present & non-empty among the API-only/DB names: []
files with key-like names outside python source: ['/etc/ssl/certs/Certigna_Root_CA.pem', '/etc/ssl/certs/Microsec_e-Szigno_Root_CA_2009.pem', '/etc/ssl/certs/Sectigo_Public_Server_Authentication_Root_E46.pem', '/etc/ssl/certs/Sectigo_Public_Server_Authentication_Root_R46.pem', '/etc/ssl/certs/ISRG_Root_X2.pem', '/etc/ssl/certs/CommScope_Public_Trust_ECC_Root-01.pem', '/etc/ssl/certs/DigiCert_Global_Root_G3.pem', '/etc/ssl/certs/ePKI_Root_Certification_Authority.pem', '/etc/ssl/certs/ISRG_Root_X1.pem', '/etc/ssl/certs/D-TRUST_BR_Root_CA_1_2020.pem', '/etc/ssl/certs/Telia_Root_CA_v2.pem', '/etc/
reads /proc/1/environ of itself: 603 bytes
=== worker
env names that look secret: {'EXOTEL_STREAM_SECRET': 'EMPTY', 'FIELD_ENCRYPTION_KEYS': 'SET', 'GPG_KEY': 'SET', 'GUARDIAN_LINK_KEYS': 'EMPTY', 'GUARD_PUBLIC_KEYS': 'SET', 'GUARD_SIGNING_KEYS': 'EMPTY', 'JWT_PREVIOUS_SECRETS': 'EMPTY', 'JWT_SECRET': 'EMPTY', 'JWT_TTL_SECONDS': 'SET', 'LLM_API_KEY': 'EMPTY', 'PGPASSWORD': 'SET', 'REDIS_PASSWORD': 'SET', 'SARVAM_API_KEY': 'EMPTY', 'SECRET_TIMEOUT_S': 'SET', 'SECRET_TTL_S': 'SET', 'SKILL_PUBLIC_KEYS': 'SET', 'SKILL_SIGNING_KEY': 'EMPTY', 'TOKEN_TTL_S': 'SET', 'TWILIO_AUTH_TOKEN': 'EMPTY', 'VAPID_PRIVATE_KEY': 'EMPTY', 'WHATSAPP_APP_SECRET': 'EMPTY
total env vars: 50
present & non-empty among the API-only/DB names: ['FIELD_ENCRYPTION_KEYS', 'DATABASE_URL', 'REDIS_URL', 'REDIS_PASSWORD', 'PGPASSWORD']
files with key-like names outside python source: ['/etc/ssl/certs/Certigna_Root_CA.pem', '/etc/ssl/certs/Microsec_e-Szigno_Root_CA_2009.pem', '/etc/ssl/certs/Sectigo_Public_Server_Authentication_Root_E46.pem', '/etc/ssl/certs/Sectigo_Public_Server_Authentication_Root_R46.pem', '/etc/ssl/certs/ISRG_Root_X2.pem', '/etc/ssl/certs/CommScope_Public_Trust_ECC_Root-01.pem', '/etc/ssl/certs/DigiCert_Global_Root_G3.pem', '/etc/ssl/certs/ePKI_Root_Certification_Authority.pem', '/etc/ssl/certs/ISRG_Root_X1.pem', '/etc/ssl/certs/D-TRUST_BR_Root_CA_1_2020.pem', '/etc/ssl/certs/Telia_Root_CA_v2.pem', '/etc/
reads /proc/1/environ of itself: 1658 bytes
```
The long list of `*.pem` files is the system CA bundle (`/etc/ssl/certs`), not key material.

### 5. The worker (and the parser) talking to the API
```
GET  /healthz (public)                200
GET  /runs  (no token)                401
POST /auth/dev-login (worker asks)    200
GET  /receipts (forged bearer)        401
POST /runs/x/steps/y/confirm (none)   401
GET  /admin/skills (no token)         401
```

### 6. The worker's database role, from inside its container
```
connected as: kural_worker
SELECT skills (needed)         ALLOWED
UPDATE users SET is_admin      denied (InsufficientPrivilege: permission denied for table users)
SELECT users                   denied (InsufficientPrivilege: permission denied for table users)
DELETE FROM audit_log          denied (InsufficientPrivilege: permission denied for table audit_log)
UPDATE audit_log               denied (InsufficientPrivilege: permission denied for table audit_log)
DROP TABLE users               denied (InsufficientPrivilege: must be owner of table users)
SELECT auth sessions/refresh   denied (UndefinedTable: relation "refresh_tokens" does not exist)
INSERT guardian_approvals      denied (UndefinedTable: relation "guardian_approvals" does not exist)
```
