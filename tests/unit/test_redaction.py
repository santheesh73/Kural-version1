from __future__ import annotations

import io
import json
import logging

from hypothesis import given, settings
from hypothesis import strategies as st

from kural.core.logging import JsonFormatter
from kural.core.redaction import MASK, RedactionFilter, redact_obj, redact_text, sensitive_values

digits6 = st.text(alphabet="0123456789", min_size=6, max_size=16)
emails = st.from_regex(r"[a-z]{1,8}\.[a-z]{1,5}@[a-z]{2,8}\.(com|in|org)", fullmatch=True)
phones = st.from_regex(r"\+91 [6-9]\d{4} \d{5}", fullmatch=True)
filler = st.text(alphabet=st.characters(whitelist_categories=("L", "Zs")), max_size=30)


def _logged(msg: str, *args: object) -> str:
    buf = io.StringIO()
    h = logging.StreamHandler(buf)
    h.setFormatter(JsonFormatter())
    h.addFilter(RedactionFilter())
    lg = logging.getLogger("t.redact")
    lg.handlers = [h]
    lg.propagate = False
    lg.warning(msg, *args)
    return buf.getvalue()


@settings(max_examples=150)
@given(pre=filler, secret=digits6, post=filler)
def test_digit_runs_never_survive(pre: str, secret: str, post: str) -> None:
    out = _logged("%s %s %s", pre, secret, post)
    assert secret not in out


@settings(max_examples=100)
@given(e=emails, p=phones, pre=filler)
def test_email_phone_never_survive(e: str, p: str, pre: str) -> None:
    out = redact_text(f"{pre} {e} {p}")
    assert e not in out and p not in out
    assert p.replace(" ", "") not in out


@settings(max_examples=100)
@given(secret=st.text(alphabet="0123456789abcdefXYZ", min_size=4, max_size=12), pre=filler)
def test_registered_secrets_never_survive(secret: str, pre: str) -> None:
    sensitive_values.add(secret)
    try:
        out = _logged("value=%s %s", secret, pre)
        assert secret not in json.loads(out)["msg"]
    finally:
        sensitive_values.discard(secret)


def test_redact_obj_nested() -> None:
    out = redact_obj({"a": ["call 9840012345", {"b": "x@y.com"}], "n": 3})
    assert out == {"a": [f"call {MASK}", {"b": MASK}], "n": 3}


def test_short_numbers_and_dates_kept() -> None:
    assert redact_text("₹1,234.50 due 2026-12-15") == "₹1,234.50 due 2026-12-15"


def test_exception_text_redacted() -> None:
    buf = io.StringIO()
    h = logging.StreamHandler(buf)
    h.setFormatter(JsonFormatter())
    lg = logging.getLogger("t.exc")
    lg.handlers = [h]
    lg.propagate = False
    try:
        raise ValueError("bad aadhaar 123412341234")
    except ValueError:
        lg.exception("boom")
    assert "123412341234" not in buf.getvalue()


def test_jwt_and_token_params_redacted() -> None:
    jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ4In0.abcdefghijklmnop"
    out = redact_text(f"GET /runs/x/events?access_token={jwt}&a=1 auth {jwt}")
    assert jwt not in out and "access_token=[REDACTED]" in out


def test_filter_keeps_args_shape_for_uvicorn_access_formatter() -> None:
    from uvicorn.logging import AccessFormatter

    jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ4In0.abcdefghijklmnop"
    rec = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        "",
        0,
        '%s - "%s %s HTTP/%s" %d',
        ("1.2.3.4:5", "GET", f"/x?access_token={jwt}", "1.1", 200),
        None,
    )
    assert RedactionFilter().filter(rec)
    out = AccessFormatter(use_colors=False).format(rec)
    assert "GET /x?access_token=[REDACTED]" in out and jwt not in out


def test_event_with_expires_at_serialises_unredacted() -> None:
    import json
    from datetime import UTC, datetime

    from kural.contracts.events import RunEvent
    from kural.executor.channels import sanitise_event

    when = datetime(2026, 12, 5, 10, 30, 15, tzinfo=UTC)
    d = sanitise_event(
        RunEvent(type="confirm.required", run_id="r", step_id="submit", expires_at=when)
    )
    json.dumps(d)  # must not raise (regression: datetime broke emit and stalled runs)
    assert d["expires_at"] == "2026-12-05T10:30:15Z"


def test_signed_file_link_sig_redacted() -> None:
    from kural.core.redaction import redact_text

    out = redact_text("GET /files/abc?u=1&exp=99&sig=deadbeefcafe HTTP/1.1")
    assert "deadbeefcafe" not in out and "sig=" in out


def test_download_ready_ref_is_not_mangled_but_other_data_is() -> None:
    from kural.contracts.events import RunEvent
    from kural.executor.channels import sanitise_event

    ref = "01a24788-fe2d-78a4-bfd6-5ea44d626e26"
    d = sanitise_event(
        RunEvent(
            type="download.ready",
            run_id="r",
            data={"ref": ref, "kind": "pdf", "size": "614", "phone": "9876543210"},
        )
    )
    assert d["data"] == {"ref": ref, "kind": "pdf", "size": "614"}  # unknown keys dropped
