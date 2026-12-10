"""Offering explore mode when no skill matches (docs/explore-mode.md, decision D1).

Kural offers only when the request shares words with a site in the signed registry, and
starts only on the user's yes (the deterministic matcher). Only registry vocabulary is
kept with the offer and the run, never the request itself.
"""

from __future__ import annotations

import json
import uuid

from kural.api import dialogs
from kural.api.state import AppState
from kural.contracts.common import Bilingual
from kural.contracts.run import StartRunResponse
from kural.core.i18n import t
from kural.crypto.keyring import KeyRing
from kural.db.models import ExploreRun, Run
from kural.explore.navigator import words_of
from kural.explore.registry import RegistryError, Site, load_registry, match_site
from kural.guard.confirm import classify

EXPLORE_SKILL = "_explore"
OFFER_TTL_S = 300
MAX_UNCLEAR = 2


def _key(uid: str, dialog_id: str) -> str:
    return f"kural:explore:offer:{uid}:{dialog_id}"


def _with_site(msg: Bilingual, site: Bilingual) -> Bilingual:
    return Bilingual(ta=msg.ta.format(site=site.ta), en=msg.en.format(site=site.en))


def sites(st: AppState) -> list[Site]:
    """The verified registry; empty (so no offers) if it is missing or doesn't verify."""
    try:
        return load_registry(
            st.settings.explore_registry_path,
            KeyRing.parse(st.settings.skill_public_keys, expected_len=32),
        )
    except (RegistryError, OSError):
        return []


async def offer(st: AppState, uid: str, utterance: str) -> StartRunResponse | None:
    """ "Shall I look on <site>?" when the request matches a registry site, else None."""
    found = match_site(sites(st), set(words_of(utterance)))
    if found is None:
        return None
    site, topics = found
    dialog_id = dialogs.new_id()
    await st.redis.set(
        _key(uid, dialog_id),
        json.dumps({"origin": site.origin, "topics": topics, "unclear": 0}),
        ex=OFFER_TTL_S,
    )
    return StartRunResponse(
        status="needs_input",
        dialog_id=dialog_id,
        expect="explore_offer",
        say=_with_site(t("explore.offer"), site.name),
    )


async def pending(st: AppState, uid: str, dialog_id: str) -> dict[str, object] | None:
    raw = await st.redis.get(_key(uid, dialog_id))
    if not raw:
        return None
    data = json.loads(raw)
    return data if isinstance(data, dict) else None


async def answer(
    st: AppState,
    s: object,
    user_id: uuid.UUID,
    dialog_id: str,
    offer_: dict[str, object],
    utterance: str,
    lang: str,
    *,
    confidence: float | None,
    silence: bool,
) -> StartRunResponse:
    """The user's answer to the offer: only a clear yes starts a read-only run."""
    from sqlalchemy.ext.asyncio import AsyncSession

    assert isinstance(s, AsyncSession)
    uid = str(user_id)
    verdict = classify(utterance, confidence=confidence, silence=silence)
    site = next((x for x in sites(st) if x.origin == offer_.get("origin")), None)
    if verdict in ("unclear", "silence") and site is not None:
        tries = int(str(offer_.get("unclear", 0))) + 1
        if tries <= MAX_UNCLEAR:
            await st.redis.set(
                _key(uid, dialog_id), json.dumps({**offer_, "unclear": tries}), ex=OFFER_TTL_S
            )
            return StartRunResponse(
                status="needs_input",
                dialog_id=dialog_id,
                expect="explore_offer",
                say=_with_site(t("explore.offer"), site.name),
            )
    await st.redis.delete(_key(uid, dialog_id))
    if verdict != "yes" or site is None:
        return StartRunResponse(status="no_match", say=t("explore.declined"))
    if not await st.limiter.hit(
        f"explore:{uid}", limit=st.settings.explore_per_hour, window_s=3600
    ):
        return StartRunResponse(status="busy", say=t("explore.busy"))
    topics = [str(x) for x in offer_.get("topics", []) if isinstance(x, str)]  # type: ignore[attr-defined]
    run = Run(user_id=user_id, skill_id=EXPLORE_SKILL, lang=lang if lang in ("ta", "en") else "ta")
    s.add(run)
    await s.flush()
    s.add(ExploreRun(run_id=run.id, user_id=user_id, origin=site.origin, topics=topics))
    await s.commit()
    await st.audit.append(
        "user", "explore.requested", {"origin": site.origin, "topics": topics}, run_id=str(run.id)
    )
    st.dispatcher.dispatch_explore(str(run.id))
    return StartRunResponse(status="started", run_id=str(run.id), skill_id=EXPLORE_SKILL)
