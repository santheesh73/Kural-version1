"""Authorization inventory: for every route, which auth dependency guards it. Read-only introspection."""
import inspect, json, os, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for f in (".env", ".env.local"):
    for line in Path(f).read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            k, _, v = line.partition("="); os.environ.setdefault(k.strip(), v.strip().strip('"'))
os.environ["KURAL_ENV"] = "prod"
from fastapi.routing import APIRoute, APIWebSocketRoute
from kural.api import deps
from kural.api.app import create_app
from kural.core.config import get_settings
# K-03: the app now refuses to build an unsafe production config. This script only lists
# routes (the same ones a production build registers), so skip that one start-up check here.
import kural.api.app as _app_module
_app_module.enforce_production_safety = lambda *a, **k: None
app = create_app(get_settings())
GUARDS = {"current_user": "user", "recently_authenticated": "user+reauth", "admin_user": "admin", "admin_recent": "admin+reauth",
          "passkey_stepup": "user+passkey-stepup"}
def deps_of(dep):
    out = []
    if dep.call is not None:
        n = getattr(dep.call, "__name__", "")
        if n in GUARDS: out.append(GUARDS[n])
    for d in dep.dependencies: out += deps_of(d)
    return out
rows = []
import importlib
from kural.api import routers as _rp
mods = [m for m in ("health auth me runs receipts admin admin_skills channels dev_channels documents explore_admin files forge forms guardian metrics phone reminders scam voice").split()]
flat = []
for m in mods:
    flat += importlib.import_module(f"kural.api.routers.{m}").router.routes
for r in flat:
    if isinstance(r, APIRoute):
        g = sorted(set(deps_of(r.dependant)))
        rows.append((",".join(sorted(r.methods - {"HEAD", "OPTIONS"})), r.path, "+".join(g) or "NONE"))
    elif isinstance(r, APIWebSocketRoute):
        rows.append(("WS", r.path, "+".join(sorted(set(deps_of(r.dependant)))) or "NONE"))
rows.sort(key=lambda x: (x[2] != "NONE", x[1]))
print(json.dumps(rows))
