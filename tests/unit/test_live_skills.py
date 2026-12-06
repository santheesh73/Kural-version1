"""Live skills (Phase 10): review-only on disk, configurable templates that can't be
injected into, sanitised fixtures with no personal data, and the offline fixture site."""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from kural.contracts.skill import Action, Risk
from kural.crypto.signing import sign_skill
from kural.skills.loader import is_review_only, load_dir, parse_skill
from practice_site.app import app as practice
from practice_site.fixtures import CAPTCHA_ANSWER
from scripts import live_skill
from scripts.sanitise_fixture import sanitise

ROOT = Path(__file__).resolve().parents[2]
LIVE = ROOT / "skills/live"
FIXTURES = LIVE / "fixtures"


def _target(**kw: object) -> live_skill.Target:
    base: dict[str, object] = {
        "base_url": "https://results.example.ac.in",
        "id_suffix": "example",
        "name_en": "Example University",
        "name_ta": "எடுத்துக்காட்டுப் பல்கலைக்கழகம்",
        "tos_url": "https://results.example.ac.in/terms",
        "reviewed_on": date(2026, 12, 6),
        "tos_notes": "Terms allow personal look-ups; no robots.txt.",
    }
    base.update(kw)
    return live_skill.Target(**base)  # type: ignore[arg-type]


# ---- the TNPDCL skill -------------------------------------------------------------------
def test_tnpdcl_skill_is_read_only_with_captcha_handoff_and_verified_domains() -> None:
    text = (LIVE / "tnpdcl_bill_status.yaml").read_text()
    s = parse_skill(text)
    assert all(st.risk == Risk.READ for st in s.steps)
    assert [st.id for st in s.steps if st.action == Action.CAPTCHA] == ["captcha"]
    assert s.domain_allowlist == ["www.tnebltd.gov.in"]
    assert set(s.domain_allowlist) <= set(s.official_domains)
    assert s.tos_reviewed.reviewed_on == date(2026, 12, 6)
    assert all(st.url.startswith("https://") for st in s.steps if st.url)
    # PII slots are only ever spoken as the last 4 digits, and come from the profile.
    assert {n: (sl.speak_as, sl.profile_field) for n, sl in s.slots.items()} == {
        "service_number": ("last4", "service_number"),
        "phone": ("last4", "phone"),
    }
    # Unverified result-page locators: the publishing service refuses TODO markers, so
    # this can't be approved until someone checks them against a real lookup.
    assert "TODO:" in text


def test_live_skills_are_never_signed_or_loaded_from_disk(tmp_path, skill_keys) -> None:
    priv, pub = skill_keys
    root = tmp_path / "skills"
    for sub in ("practice", "live"):
        (root / sub).mkdir(parents=True)
    bill = (ROOT / "skills/practice/practice_bill_status.yaml").read_text()
    tn = (LIVE / "tnpdcl_bill_status.yaml").read_text()
    (root / "practice/a.yaml").write_text(bill)
    (root / "practice/a.sig").write_text(sign_skill(bill, priv))
    # Even a validly signed file under live/ is ignored: only the publishing flow counts.
    (root / "live/tn.yaml").write_text(tn)
    (root / "live/tn.sig").write_text(sign_skill(tn, priv))
    loaded = load_dir(root, pub, acl=None)
    assert list(loaded) == ["practice_bill_status"]
    assert is_review_only(root / "live/tn.yaml", root)
    assert not is_review_only(root / "practice/a.yaml", root)
    # Where the checkout lives can't matter: only the path under the skills root does.
    assert not is_review_only(tmp_path / "live" / "x.yaml", root)


def test_sign_script_skips_live_skills(tmp_path, monkeypatch, skill_keys, capsys) -> None:
    from scripts import sign_skill as script

    priv, _ = skill_keys
    monkeypatch.chdir(tmp_path)
    (tmp_path / "skills/live").mkdir(parents=True)
    p = tmp_path / "skills/live/tn.yaml"
    p.write_text((LIVE / "tnpdcl_bill_status.yaml").read_text())
    monkeypatch.setenv("SKILL_SIGNING_KEY", "unused")
    monkeypatch.setattr(script, "load_env_files", lambda: None)
    monkeypatch.setattr(script.KeyRing, "parse", staticmethod(lambda *a, **k: priv))
    assert script.main([str(p.relative_to(tmp_path))]) == 0
    assert not p.with_suffix(".sig").exists()
    assert "skipped" in capsys.readouterr().out


# ---- templates ----------------------------------------------------------------------------
@pytest.mark.parametrize("name", ["university_result", "college_attendance"])
def test_templates_render_to_valid_drafts_that_still_need_review(name: str) -> None:
    text, skill = live_skill.render(name, _target())
    assert skill.id == f"{name}_example"
    assert skill.domain_allowlist == ["results.example.ac.in"] == skill.official_domains
    assert all(
        st.url and st.url.startswith("https://results.example.ac.in/")
        for st in skill.steps
        if st.action == Action.GOTO
    )
    assert "{{" not in text and "TODO:" in text
    assert "Example University" in skill.title.en
    assert all(st.risk == Risk.READ for st in skill.steps)


def test_college_template_takes_the_password_only_as_a_secret() -> None:
    _, skill = live_skill.render("college_attendance", _target())
    assert skill.requires_login
    pw = skill.step("enter_password")
    assert pw.secret and pw.value is None and pw.input_kind == "text"
    assert "password" not in skill.slots


@pytest.mark.parametrize(
    "bad",
    [
        {"name_en": 'Uni"\nversion: 99\nx: "'},  # newline: YAML key injection
        {"name_en": "{{HOST}}"},  # token smuggling
        {"tos_notes": ""},
        {"base_url": "http://results.example.ac.in"},  # not https
        {"base_url": "https://results.example.ac.in/?q=1"},
        {"base_url": "https://user:pw@results.example.ac.in"},
        {"base_url": "https://results_example"},
        {"tos_url": "javascript:alert(1)"},
        {"id_suffix": "Bad-Id"},
    ],
)
def test_template_inputs_are_validated(bad: dict) -> None:
    with pytest.raises(live_skill.TemplateError):
        live_skill.render("university_result", _target(**bad))


def test_quotes_in_names_are_escaped_not_injected() -> None:
    _, skill = live_skill.render(
        "university_result", _target(name_en='The "Best" University', name_ta="ஒரு 'பல்கலை'")
    )
    assert skill.title.en == 'Exam result (The "Best" University)'
    assert skill.version == 1


def test_unknown_template_is_refused() -> None:
    with pytest.raises(live_skill.TemplateError):
        live_skill.render("railway_pnr", _target())


# ---- fixtures: no personal data, nothing live ----------------------------------------------
def _fixture_files() -> list[Path]:
    return sorted(FIXTURES.rglob("*.html"))


@pytest.mark.parametrize("path", _fixture_files(), ids=lambda p: p.parent.name + "/" + p.name)
def test_fixtures_hold_no_personal_data(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    assert not re.search(r"(?<!\d)(?!0+(?!\d))\d{6,}", text), "digit run (phone/account no.)"
    for email in re.findall(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", text):
        assert email.endswith("@example.invalid")
    assert not re.search(r"(?i)(jsessionid|sessionid)=", text)
    assert "<!-- Kural fixture:" in text.splitlines()[0]


def test_real_site_snapshots_are_script_free() -> None:
    real = [p for p in _fixture_files() if "sanitised snapshot" in p.read_text().splitlines()[0]]
    assert real, "at least the TNPDCL form is a real snapshot"
    for p in real:
        text = p.read_text()
        assert "<script" not in text.lower() and not re.search(r"\son[a-z]+=", text)
        assert re.findall(r'type="hidden"[^>]*value="([^"]*)"', text) in ([], ["fixture"] * 2)


def test_sanitiser_strips_everything_live_or_personal() -> None:
    raw = (
        '<html><head><meta name="x" content="y"><meta charset="utf-8">'
        "<script>steal()</script><link rel=stylesheet href=a.css></head><body>"
        '<form action="https://site.gov.in/a/b/form.xhtml;jsessionid=ABC123">'
        '<input type="hidden" name="javax.faces.ViewState" value="-878509031957164746:9">'
        '<button onclick="go()">Go</button>'
        "<p>Call 9876543210 or mail a.person@gmail.com at 06-12-2026 05:18:40</p>"
        '<img src="captcha.jpg;SESSIONID=XYZ?pfdrid_c=true"><a href="javascript:void(0)">x</a>'
        "</form></body></html>"
    )
    out = sanitise(raw, "https://site.gov.in/a/b/form.xhtml")
    for gone in (
        "steal",
        "stylesheet",
        'name="x"',
        "jsessionid",
        "SESSIONID",
        "onclick",
        "9876543210",
        "gmail",
        "05:18",
        "-878509031957164746",
        "javascript:",
    ):
        assert gone not in out, gone
    assert 'action="form.xhtml"' in out and 'value="fixture"' in out
    assert '<meta charset="utf-8">' in out and "captcha.jpg?pfdrid_c=true" in out


# ---- the offline fixture site ---------------------------------------------------------------
def test_fixture_site_needs_the_human_answer_and_matching_details() -> None:
    c = TestClient(practice)
    base = "/fixtures/tnpdcl/BillStatus"
    assert "TNPDCL - Bill Status" in c.get(f"{base}/billstatus.xhtml").text
    assert c.get(f"{base}/captcha.jpg").content.startswith(b"\x89PNG")
    form = {"serviceno": "123456789012", "mob": "9876543210"}
    wrong = c.post(f"{base}/billstatus.xhtml", data={**form, "cap": "XXXXX"})
    assert "Invalid Captcha" in wrong.text and "Bill Amount" not in wrong.text
    bad = c.post(
        f"{base}/billstatus.xhtml", data={**form, "mob": "9999999999", "cap": CAPTCHA_ANSWER}
    )
    assert "do not match" in bad.text
    ok = c.post(f"{base}/billstatus.xhtml", data={**form, "cap": CAPTCHA_ANSWER})
    assert "Rs. 1,234.50" in ok.text and "15/12/2026" in ok.text
    assert c.get("/fixtures/university_result/captcha.wav").content[8:12] == b"WAVE"


def test_dropped_skills_have_no_files() -> None:
    # myScheme (ToS forbids bots) and railway PNR (decision 4) are documented, not built.
    names = {p.stem for p in LIVE.rglob("*.yaml")} | {p.name for p in LIVE.rglob("*.tmpl")}
    assert not any(n.startswith(("myscheme", "railway", "pnr")) for n in names)
    assert (
        yaml.safe_load((LIVE / "tnpdcl_bill_status.yaml").read_text())["id"] == "tnpdcl_bill_status"
    )
