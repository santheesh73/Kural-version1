"""Native-speaker review of the Malayalam, Telugu and Kannada catalogues (D5).

The catalogues (``kural/core/translations/{ml,te,kn}.json``) are code: they change only
by a commit. Review happens here, in the Forge, and its result is exported as a new
catalogue that the developer applies with ``scripts/apply_translation_reviews.py``.
``kural.core.languages`` keeps refusing anything not marked reviewed, and the unit tests
refuse a "reviewed" entry without the review record this module writes into it.

Rules (why):

* An approval is bound to the **exact text** (sha256): if the text changes, the
  approval no longer counts.
* Reviewers must list the language as one they review (native speakers).
* A reviewer can't approve text they suggested: a correction needs someone else.
* Anything a user relies on to stay safe (confirmations, read-backs, helper and run
  messages, digits, currency, yes/no words) needs **two** approvals from different
  reviewers; other text needs one. Any rejection of that exact text blocks it.
"""

from __future__ import annotations

import copy
import hashlib
import json
import uuid
from dataclasses import dataclass
from importlib import resources
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from kural.audit.chain import AuditSink
from kural.contracts.forge import TranslationReviewIn
from kural.core.languages import EXTRA, is_critical
from kural.db.models import ForgeContributor, TranslationReview
from kural.forge.errors import ForgeRuleError

CRITICAL_APPROVALS = 2
OTHER_APPROVALS = 1


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def raw_catalogue(lang: str) -> dict[str, Any]:
    if lang not in EXTRA:
        raise ForgeRuleError("no catalogue for that language", 404)
    text = resources.files("kural.core.translations").joinpath(f"{lang}.json").read_text("utf-8")
    data: dict[str, Any] = json.loads(text)
    return data


# Compound entries are reviewed as one line of text, in this canonical form.
def _digits_text(d: dict[str, Any]) -> str:
    return " | ".join(d["words"])


def _currency_text(d: dict[str, Any]) -> str:
    return f"{d['rupees']} | {d['paise']}"


def _words_text(d: dict[str, Any]) -> str:
    return f"yes: {', '.join(d['yes'])} | no: {', '.join(d['no'])}"


@dataclass(frozen=True)
class Entry:
    id: str  # message:<key> | readback:<key> | digits | currency | confirm_words
    text: str
    status: str
    critical: bool

    @property
    def needed(self) -> int:
        return CRITICAL_APPROVALS if self.critical else OTHER_APPROVALS


def entries(cat: dict[str, Any]) -> list[Entry]:
    out = [
        Entry(f"message:{k}", v["text"], v["status"], is_critical(k))
        for k, v in sorted(cat["messages"].items())
    ]
    out += [
        Entry(f"readback:{k}", v["text"], v["status"], True) for k, v in cat["readback"].items()
    ]
    out.append(Entry("digits", _digits_text(cat["digits"]), cat["digits"]["status"], True))
    out.append(Entry("currency", _currency_text(cat["currency"]), cat["currency"]["status"], True))
    out.append(
        Entry(
            "confirm_words", _words_text(cat["confirm_words"]), cat["confirm_words"]["status"], True
        )
    )
    return out


async def _reviews(s: AsyncSession, lang: str) -> list[TranslationReview]:
    return list(
        (
            await s.execute(
                select(TranslationReview)
                .where(TranslationReview.lang == lang)
                .order_by(TranslationReview.created_at)
            )
        ).scalars()
    )


@dataclass
class Candidate:
    text: str
    suggested_by: uuid.UUID | None  # None: the catalogue's own (machine-drafted) text
    approvals: dict[uuid.UUID, bool]  # reviewer -> latest verdict is approve

    @property
    def approved_by(self) -> list[uuid.UUID]:
        return [u for u, ok in self.approvals.items() if ok]

    @property
    def rejected(self) -> bool:
        return any(not ok for ok in self.approvals.values())


def candidates(entry: Entry, reviews: list[TranslationReview]) -> dict[str, Candidate]:
    out: dict[str, Candidate] = {sha(entry.text): Candidate(entry.text, None, {})}
    for r in reviews:
        if r.entry != entry.id or r.reviewer_id is None:
            continue
        if r.verdict == "suggest":
            out.setdefault(r.text_sha, Candidate(r.text, r.reviewer_id, {}))
            continue
        c = out.get(r.text_sha)
        if c is not None:
            c.approvals[r.reviewer_id] = r.verdict == "approve"
    return out


async def listing(s: AsyncSession, lang: str) -> list[dict[str, Any]]:
    cat = raw_catalogue(lang)
    reviews = await _reviews(s, lang)
    out = []
    for e in entries(cat):
        cands = candidates(e, reviews)
        out.append(
            {
                "entry": e.id,
                "status": e.status,
                "critical": e.critical,
                "needed": e.needed,
                "candidates": [
                    {
                        "text": c.text,
                        "text_sha": k,
                        "suggested": c.suggested_by is not None,
                        "approvals": len(c.approved_by),
                        "rejected": c.rejected,
                    }
                    for k, c in cands.items()
                ],
            }
        )
    return out


async def review(
    s: AsyncSession, lang: str, reviewer: uuid.UUID, body: TranslationReviewIn, audit: AuditSink
) -> None:
    member = await s.get(ForgeContributor, reviewer)
    if member is None or lang not in member.languages:
        raise ForgeRuleError("you are not listed as a reviewer for this language", 403)
    cat = raw_catalogue(lang)
    entry = next((e for e in entries(cat) if e.id == body.entry), None)
    if entry is None:
        raise ForgeRuleError("no such entry", 404)
    cands = candidates(entry, await _reviews(s, lang))
    target = cands.get(body.text_sha)
    if target is None:
        raise ForgeRuleError("that text is not up for review (it may have changed)")
    if body.verdict == "suggest":
        if not body.text:
            raise ForgeRuleError("a suggestion needs the corrected text", 422)
        text = " ".join(body.text.split())
        s.add(
            TranslationReview(
                lang=lang,
                entry=entry.id,
                text=text,
                text_sha=sha(text),
                reviewer_id=reviewer,
                verdict="suggest",
            )
        )
    else:
        if target.suggested_by == reviewer and body.verdict == "approve":
            raise ForgeRuleError("someone else must approve your own suggestion", 403)
        s.add(
            TranslationReview(
                lang=lang,
                entry=entry.id,
                text=target.text,
                text_sha=body.text_sha,
                reviewer_id=reviewer,
                verdict=body.verdict,
            )
        )
    await s.flush()
    # The text itself isn't audited (it's in the review table); only who did what.
    await audit.append(
        "admin",
        "forge.translation_reviewed",
        {"lang": lang, "entry": entry.id, "verdict": body.verdict},
    )


def _pick(entry: Entry, cands: dict[str, Candidate]) -> Candidate | None:
    ready = [c for c in cands.values() if not c.rejected and len(c.approved_by) >= entry.needed]
    # Prefer the most-approved text; ties keep the catalogue's own text first.
    ready.sort(key=lambda c: (-len(c.approved_by), c.suggested_by is not None))
    return ready[0] if ready else None


async def export(s: AsyncSession, lang: str) -> dict[str, Any]:
    """The catalogue with every entry that has enough approvals marked reviewed, and a
    ``review`` record (pseudonymous handles + the text's sha) the tests check."""
    cat = copy.deepcopy(raw_catalogue(lang))
    reviews = await _reviews(s, lang)
    handles = {c.user_id: c.handle for c in (await s.execute(select(ForgeContributor))).scalars()}
    for e in entries(cat):
        pick = _pick(e, candidates(e, reviews))
        if pick is None:
            continue
        record = {
            "by": sorted(handles.get(u, "unknown") for u in pick.approved_by),
            "sha": sha(pick.text),
        }
        kind, _, key = e.id.partition(":")
        if kind in ("message", "readback"):
            section = cat["messages" if kind == "message" else "readback"]
            section[key] = {"text": pick.text, "status": "reviewed", "review": record}
        elif kind == "digits":
            words = [w.strip() for w in pick.text.split("|")]
            if len(words) != 10:
                continue
            cat["digits"] = {"words": words, "status": "reviewed", "review": record}
        elif kind == "currency":
            parts = [w.strip() for w in pick.text.split("|")]
            if len(parts) != 2:
                continue
            cat["currency"] = {
                "rupees": parts[0],
                "paise": parts[1],
                "status": "reviewed",
                "review": record,
            }
        elif kind == "confirm_words":
            parsed = parse_words(pick.text)
            if parsed is None:
                continue
            cat["confirm_words"] = {**parsed, "status": "reviewed", "review": record}
    return cat


def parse_words(text: str) -> dict[str, list[str]] | None:
    yes_part, sep, no_part = text.partition("|")
    if not sep or not yes_part.strip().startswith("yes:") or not no_part.strip().startswith("no:"):
        return None
    yes = [w.strip() for w in yes_part.strip()[4:].split(",") if w.strip()]
    no = [w.strip() for w in no_part.strip()[3:].split(",") if w.strip()]
    if not yes or not no or set(yes) & set(no):
        return None
    return {"yes": yes, "no": no}


def check_catalogue(cat: dict[str, Any]) -> list[str]:
    """Problems with a catalogue's review marks: every "reviewed" entry must carry the
    Forge's review record, for its exact text, from enough different reviewers."""
    problems: list[str] = []

    def check(entry_id: str, value: dict[str, Any], text: str, critical: bool) -> None:
        if value.get("status") != "reviewed":
            return
        rec = value.get("review")
        needed = CRITICAL_APPROVALS if critical else OTHER_APPROVALS
        if not isinstance(rec, dict):
            problems.append(f"{entry_id}: reviewed without a Forge review record")
        elif rec.get("sha") != sha(text):
            problems.append(f"{entry_id}: review record is for other text")
        elif len(set(rec.get("by", []))) < needed:
            problems.append(f"{entry_id}: needs {needed} different reviewers")

    for k, v in cat["messages"].items():
        check(f"message:{k}", v, v["text"], is_critical(k))
    for k, v in cat["readback"].items():
        check(f"readback:{k}", v, v["text"], True)
    check("digits", cat["digits"], _digits_text(cat["digits"]), True)
    check("currency", cat["currency"], _currency_text(cat["currency"]), True)
    check("confirm_words", cat["confirm_words"], _words_text(cat["confirm_words"]), True)
    return problems
