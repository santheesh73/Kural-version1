"""What a Forge submission changes that matters for safety, for the review screen.

A plain text diff hides the few lines that decide what Kural may do. This summary pulls
them out so a reviewer (and the maintainer who signs) can't miss them:

* **Hosts**: any host added to ``domain_allowlist`` or ``official_domains``. Added hosts
  need the maintainer's explicit approval when signing (``kural.forge.community.sign``):
  a contributor alone can never widen where Kural's browser may go.
* **Risk**: steps that write or can't be undone, new or changed; **every** change of a
  step's risk in either direction (a write quietly relabelled ``read`` is the dangerous
  one); write steps that vanished; ``lookup`` clicks (a submit-named click allowed to be
  read, K-05); and any ``guardian_required`` change, added or dropped.
* **Secrets**: secret/CAPTCHA steps added or removed (where a PIN, OTP or password is
  typed).
* **Spoken text**: text extracts whose pattern was loosened or removed (extracted text is
  read aloud, so it is attacker-controlled), and PII slots spoken in full.

Pure: two parsed skills in, a JSON-able summary out.
"""

from __future__ import annotations

from typing import Any

from kural.contracts.skill import Action, Risk, Skill

WRITE_RISKS = (Risk.WRITE, Risk.IRREVERSIBLE)


def _hosts(s: Skill | None) -> set[str]:
    if s is None:
        return set()
    return {h.lower() for h in (*s.domain_allowlist, *s.official_domains)}


def _steps(s: Skill | None) -> dict[str, Any]:
    return {st.id: st for st in s.steps} if s is not None else {}


def summarise(old: Skill | None, new: Skill) -> dict[str, Any]:
    old_hosts, new_hosts = _hosts(old), _hosts(new)
    old_steps, new_steps = _steps(old), _steps(new)
    risky: list[dict[str, str]] = []
    helper_dropped: list[str] = []
    helper_added: list[str] = []
    risk_changes: list[dict[str, str]] = []
    lookup_steps_added: list[str] = []
    order = {Risk.READ: 0, Risk.WRITE: 1, Risk.IRREVERSIBLE: 2}
    for sid, st in new_steps.items():
        before = old_steps.get(sid)
        if before is not None and before.risk != st.risk:
            risk_changes.append(
                {
                    "step": sid,
                    "from": before.risk.value,
                    "to": st.risk.value,
                    # Lowering a step's risk is what a hostile draft does; say so loudly.
                    "direction": "lowered" if order[st.risk] < order[before.risk] else "raised",
                }
            )
        if st.lookup and (before is None or not before.lookup):
            lookup_steps_added.append(sid)
        if st.risk in WRITE_RISKS and (
            before is None
            or before.risk != st.risk
            or before.locator != st.locator
            or before.value != st.value
        ):
            risky.append(
                {
                    "step": sid,
                    "risk": st.risk.value,
                    "change": "new" if before is None else "changed",
                }
            )
        if before is not None and before.guardian_required and not st.guardian_required:
            helper_dropped.append(sid)
        if before is not None and st.guardian_required and not before.guardian_required:
            helper_added.append(sid)
    # A write step that disappears (or is re-created under a new id as a read) must not
    # slip past just because no same-id step exists to compare with.
    write_steps_removed = sorted(
        sid for sid, st in old_steps.items() if st.risk in WRITE_RISKS and sid not in new_steps
    )
    form_helper_before = old is not None and old.form is not None and old.form.guardian_required
    if form_helper_before and (new.form is None or not new.form.guardian_required):
        helper_dropped.append("form")
    if new.form is not None and new.form.guardian_required and not form_helper_before:
        helper_added.append("form")

    def secret_ids(steps: dict[str, Any]) -> set[str]:
        return {k for k, v in steps.items() if v.secret or v.action == Action.CAPTCHA}

    old_secret, new_secret = secret_ids(old_steps), secret_ids(new_steps)
    loosened: list[str] = []
    for name, ex in new.extract.items():
        if ex.type != "text":
            continue
        prev = old.extract.get(name) if old is not None else None
        if ex.pattern is None or prev is None or prev.pattern != ex.pattern:
            loosened.append(name)
    spoken_pii = sorted(k for k, sp in new.slots.items() if sp.pii and sp.speak_as == "full")
    summary = {
        "hosts_added": sorted(new_hosts - old_hosts),
        "hosts_removed": sorted(old_hosts - new_hosts),
        "write_steps": risky,
        "helper_dropped": sorted(helper_dropped),
        "helper_added": sorted(helper_added),
        "risk_changes": risk_changes,
        "risk_lowered": sorted(c["step"] for c in risk_changes if c["direction"] == "lowered"),
        "write_steps_removed": write_steps_removed,
        "lookup_steps_added": sorted(lookup_steps_added),
        "secret_steps_added": sorted(new_secret - old_secret),
        "secret_steps_removed": sorted(old_secret - new_secret),
        "text_extracts_to_check": sorted(loosened),
        "pii_spoken_in_full": spoken_pii,
        "first_version": old is None,
    }
    summary["needs_attention"] = any(
        summary[k]
        for k in (
            "hosts_added",
            "hosts_removed",
            "write_steps",
            "risk_changes",
            "write_steps_removed",
            "lookup_steps_added",
            "helper_dropped",
            "helper_added",
            "secret_steps_added",
            "secret_steps_removed",
            "text_extracts_to_check",
            "pii_spoken_in_full",
        )
    )
    return summary
