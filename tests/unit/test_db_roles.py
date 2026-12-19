"""The least-privilege role specification (audit K-01) is complete and cannot be used to
act as a user, change the audit log or switch its triggers off."""

from __future__ import annotations

from kural.db.models import Base
from kural.db.roles import API_ONLY, MAINT, ROLES, SANDBOX, WORKER, grant_statements

TABLES = set(Base.metadata.tables)
# Anything that lets a process BE a user (sign-in state, credentials, roles, consent).
IDENTITY_TABLES = {
    "users",
    "sessions",
    "devices",
    "webauthn_credentials",
    "otp_attempts",
    "guardians",
    "guardian_requests",
    "phone_pins",
    "channel_identities",
    "consents",
    "forge_roles",
    "forge_contributors",
    "safe_words",
}


def test_every_table_has_been_decided_for_every_role() -> None:
    # A new table is closed to every non-API role until someone adds it here or to a role:
    # that is the point of listing API_ONLY explicitly.
    used = {t for r in ROLES for t in r.grants}
    assert used | API_ONLY == TABLES, (
        sorted(TABLES - used - API_ONLY),
        sorted((used | API_ONLY) - TABLES),
    )


def test_grants_name_real_tables_and_columns() -> None:
    for role in ROLES:
        for table, grants in role.grants.items():
            assert table in TABLES, (role.name, table)
            cols = set(Base.metadata.tables[table].columns.keys())
            for priv, cc in grants:
                assert priv in {"SELECT", "INSERT", "UPDATE", "DELETE"}, (role.name, priv)
                assert set(cc or ()) <= cols, (role.name, table, set(cc or ()) - cols)


def test_no_role_may_rewrite_or_truncate_the_audit_log() -> None:
    for role in ROLES:
        privs = {p for p, _ in role.grants.get("audit_log", ())}
        assert privs <= {"SELECT", "INSERT"}, (role.name, privs)
        assert not any("TRUNCATE" in s or "TRIGGER" in s for s in grant_statements(role))


def test_the_executor_roles_cannot_touch_anything_that_makes_a_user() -> None:
    for role in (WORKER, SANDBOX):
        assert not (set(role.grants) & IDENTITY_TABLES), (
            role.name,
            sorted(set(role.grants) & IDENTITY_TABLES),
        )
    # Maintenance may delete these rows to erase an account; it may never create one.
    for table, grants in MAINT.grants.items():
        if table in IDENTITY_TABLES:
            assert {p for p, _ in grants} <= {"SELECT", "DELETE", "UPDATE"}, table
            assert "INSERT" not in {p for p, _ in grants}, table


def test_the_worker_cannot_write_or_delete_a_user_s_saved_values() -> None:
    assert {p for p, _ in WORKER.grants["profiles"]} == {"SELECT"}
    assert {p for p, _ in WORKER.grants["skills"]} == {"SELECT"}  # never publishes a skill
    for protected in ("forge_submissions", "reminders", "documents", "form_sessions"):
        assert protected not in WORKER.grants


def test_the_worker_cannot_pass_a_community_draft() -> None:
    # Marking a submission "in_review" is the sandbox's job alone, in its own container
    # with no egress: a compromised browser worker must not be able to fake a pass.
    assert "forge_submissions" not in WORKER.grants
    assert "forge_submissions" in SANDBOX.grants


def test_statements_reset_before_granting_and_name_only_fixed_identifiers() -> None:
    for role in ROLES:
        st = grant_statements(role)
        assert st[0].startswith("REVOKE ALL ON ALL TABLES")
        assert all('"' in s for s in st[3:])
        assert not any(";" in s for s in st)


# ---- K-07: the API is no longer the schema owner ----


def test_the_api_role_is_ordinary_everywhere_and_append_only_on_the_audit_log() -> None:
    from kural.db.roles import API

    assert set(API.grants) == TABLES
    for table, grants in API.grants.items():
        privs = {p for p, _ in grants}
        if table == "audit_log":
            assert privs == {"SELECT", "INSERT"}
        else:
            assert privs == {"SELECT", "INSERT", "UPDATE", "DELETE"}, table
    stmts = " ".join(grant_statements(API))
    for forbidden in ("TRUNCATE", "TRIGGER", "REFERENCES", "ALL PRIVILEGES", "CREATE"):
        assert forbidden not in stmts.replace("REVOKE ALL", ""), forbidden


def test_every_role_that_can_write_the_audit_log_can_only_insert_and_read() -> None:
    from kural.db.roles import ALL_ROLES

    for role in ALL_ROLES:
        assert {p for p, _ in role.grants.get("audit_log", ())} <= {"SELECT", "INSERT"}, role.name
