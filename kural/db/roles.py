"""Least-privilege database roles for the processes that must not be trusted with the
whole database (audit K-01, K-07).

Nothing but the migration step uses the schema OWNER's login (K-07). The API runs as
``kural_api``: every table, ordinary reads and writes, and on ``audit_log`` INSERT and SELECT
only; it owns nothing, so it cannot ``ALTER TABLE ... DISABLE TRIGGER`` (switch the audit log's
append-only triggers off), cannot TRUNCATE, and cannot change the schema.

Everything that runs a browser on hostile pages, tests community drafts or deletes user data
connects as its own LOGIN role that can do exactly what its code does and nothing else:

* ``kural_worker``  - runs signed skills (browser, egress proxy).
* ``kural_sandbox`` - tests community drafts on their own fixture pages.
* ``kural_maint``   - retention and account erasure (no browser, no network).

None of them owns a table, so none can ``ALTER TABLE ... DISABLE TRIGGER`` (the audit log's
append-only triggers stay on), and none can read or write ``sessions``, ``users``,
``webauthn_credentials`` or any other table that would let a process act as a user: a
compromised worker cannot create a session row for the API to honour.

This file is the specification. ``scripts/db_roles.py`` applies it (idempotent, run by
``make migrate``) and ``tests/unit/test_db_roles.py`` fails when a table exists that no role
list has decided about, so a new table is closed to every role until someone chooses.
"""

from __future__ import annotations

from dataclasses import dataclass

# A grant is (privilege, columns). ``columns`` None = whole table. Column lists restrict
# UPDATE/INSERT to the columns the code writes (SELECT stays whole-table: the ORM selects
# every column of an entity it loads).
Grant = tuple[str, tuple[str, ...] | None]


def _g(*privs: str) -> tuple[Grant, ...]:
    return tuple((p, None) for p in privs)


@dataclass(frozen=True)
class RoleSpec:
    name: str
    password_env: str  # env var that holds the role's password (set by `make keys`)
    grants: dict[str, tuple[Grant, ...]]
    sequences: bool = False  # also USAGE on every sequence (the API only)


WORKER = RoleSpec(
    "kural_worker",
    "WORKER_DB_PASSWORD",
    {
        # Reads the published, signed skill it was asked to run.
        "skills": _g("SELECT"),
        # Moves a run through queued -> running -> done; never changes whose run it is.
        "runs": (
            ("SELECT", None),
            ("UPDATE", ("status", "skill_version", "ended_at", "block_reason")),
        ),
        "run_steps": _g("SELECT", "INSERT", "UPDATE"),
        # Encrypted outputs only; deleted by the maintenance role, never by the worker.
        "receipts": _g("SELECT", "INSERT"),
        "run_files": _g("SELECT", "INSERT"),
        # Saved values it must type into the site (ciphertext; the worker holds the field
        # key for exactly this). It can read them, it cannot write or delete any.
        "profiles": _g("SELECT"),
        # Drift reports for repair review, and the fresh-context probe result.
        "repair_queue": (
            ("SELECT", None),
            ("INSERT", None),
            ("UPDATE", ("status", "evidence")),
        ),
        # Accessibility findings (rule-level, no personal data).
        "a11y_reports": _g("SELECT", "INSERT", "UPDATE"),
        # Read-only explore runs (their masked facts).
        "explore_runs": (
            ("SELECT", None),
            ("UPDATE", ("status", "steps", "facts", "refused", "report_id", "ended_at")),
        ),
        # Append-only: it can add events and read the last one to chain; the triggers
        # (and no UPDATE/DELETE/TRUNCATE grant) keep it that way.
        "audit_log": _g("SELECT", "INSERT"),
    },
)

SANDBOX = RoleSpec(
    "kural_sandbox",
    "SANDBOX_DB_PASSWORD",
    {
        # A draft is tested against its own fixtures; the verdict goes on the submission.
        "forge_submissions": (
            ("SELECT", None),
            ("UPDATE", ("status", "test_report", "updated_at")),
        ),
        "skills": _g("SELECT"),
        "audit_log": _g("SELECT", "INSERT"),
    },
)

MAINT = RoleSpec(
    "kural_maint",
    "MAINT_DB_PASSWORD",
    {
        # Retention sweep.
        "run_files": _g("SELECT", "DELETE"),
        "receipts": _g("SELECT", "DELETE"),
        "channel_messages": _g("SELECT", "DELETE"),
        "documents": _g("SELECT", "DELETE"),  # document_facts cascade
        "form_sessions": _g("SELECT", "DELETE"),
        # Account erasure (kural/consent/deletion.py).
        # Credential-bearing tables: it may DELETE by owner but not READ the secrets in
        # them (refresh/CSRF hashes, public keys, PIN hashes): SELECT on user_id only.
        "guardians": (("SELECT", ("id", "user_id")), ("DELETE", None)),
        "guardian_requests": _g("SELECT", "DELETE"),
        "profiles": _g("SELECT", "DELETE"),
        "webauthn_credentials": (("SELECT", ("user_id",)), ("DELETE", None)),
        # expires_at too: the retention sweep deletes expired rows by it (K-12), and a DELETE
        # with a WHERE needs SELECT on the columns it tests. No token hash is readable.
        "sessions": (("SELECT", ("user_id", "expires_at")), ("DELETE", None)),
        "devices": _g("SELECT", "DELETE"),
        "consents": _g("SELECT", "DELETE"),
        "channel_identities": _g("SELECT", "DELETE"),
        "phone_pins": (("SELECT", ("user_id",)), ("DELETE", None)),
        "usage_quotas": _g("SELECT", "DELETE"),
        "reminders": _g("SELECT", "DELETE"),  # reminder_deliveries cascade
        "reminder_settings": _g("SELECT", "DELETE"),
        "safe_words": (("SELECT", ("user_id",)), ("DELETE", None)),
        "forge_roles": _g("SELECT", "DELETE"),
        "forge_contributors": _g("SELECT", "DELETE"),
        "forge_recordings": _g("SELECT", "DELETE"),  # a contributor's own captures (K-13)
        "explore_runs": _g("SELECT", "DELETE"),
        "otp_attempts": _g("SELECT", "DELETE"),
        "forge_reports": (("SELECT", None), ("UPDATE", ("reporter_id",))),
        "runs": (("SELECT", None), ("UPDATE", ("slots_ciphertext", "block_reason"))),
        # The account is anonymised in place, never deleted or created here.
        "users": (
            ("SELECT", None),
            ("UPDATE", ("display_name", "login_phone_hash", "is_admin", "deleted_at")),
        ),
        "deletion_jobs": (
            ("SELECT", None),
            ("UPDATE", ("status", "completed_at", "detail")),
        ),
        "audit_log": _g("SELECT", "INSERT"),
    },
)

ROLES: tuple[RoleSpec, ...] = (WORKER, SANDBOX, MAINT)


def _api_role() -> RoleSpec:
    # Lazy import: the rest of this module is a pure specification.
    from kural.db.models import Base

    ordinary = _g("SELECT", "INSERT", "UPDATE", "DELETE")
    grants = {t: ordinary for t in Base.metadata.tables}
    grants["audit_log"] = _g("SELECT", "INSERT")  # append-only, whoever asks
    return RoleSpec("kural_api", "API_DB_PASSWORD", grants, sequences=True)


# The API's own login. Not in ROLES: that tuple is the set of roles that must be told, table by
# table, what they may touch; the API is told "everything ordinary, the audit log append-only".
API = _api_role()
ALL_ROLES: tuple[RoleSpec, ...] = (API, *ROLES)

# Tables only the API (the schema owner) may touch. A table must be in some role's grants
# or in this set: tests/unit/test_db_roles.py enforces the decision exists.
API_ONLY: frozenset[str] = frozenset(
    {
        "eval_runs",
        "forge_recordings",
        "forge_reviews",
        "skill_translations",
        "translation_reviews",
        # Reached only through ON DELETE CASCADE from tables a role may delete from.
        "document_facts",
        "reminder_deliveries",
    }
)


def _col_sql(cols: tuple[str, ...] | None) -> str:
    return "" if cols is None else " (" + ", ".join(f'"{c}"' for c in cols) + ")"


def grant_statements(role: RoleSpec) -> list[str]:
    """SQL (no values) that makes ``role`` hold exactly its spec. Idempotent."""
    out = [
        f'REVOKE ALL ON ALL TABLES IN SCHEMA public FROM "{role.name}"',
        f'REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM "{role.name}"',
        f'GRANT USAGE ON SCHEMA public TO "{role.name}"',
    ]
    if role.sequences:
        out.append(f'GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO "{role.name}"')
    for table, grants in sorted(role.grants.items()):
        for priv, cols in grants:
            out.append(f'GRANT {priv}{_col_sql(cols)} ON "{table}" TO "{role.name}"')
    return out
