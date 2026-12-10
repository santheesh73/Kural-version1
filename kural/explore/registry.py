"""The signed registry of official sites explore mode may read.

Why signed: the registry decides which websites Kural browses on its own initiative. A
tampered file (or one edited outside review) must not load, exactly like a skill.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from kural.contracts.common import Bilingual
from kural.core.errors import SkillSignatureError
from kural.crypto.keyring import KeyRing
from kural.crypto.signing import verify_registry
from kural.explore.navigator import words_of

_LABEL = r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?"
# Real sites are https only; plain http only for the local practice site (*.kural.local).
ORIGIN = (
    rf"^(https://{_LABEL}(\.{_LABEL})+"
    rf"|http://{_LABEL}\.kural\.local(:[0-9]{{2,5}})?)$"
)


class _Site(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    origin: str = Field(pattern=ORIGIN, max_length=260)
    name: Bilingual
    start: str = Field(pattern=r"^/[A-Za-z0-9_\-./]{0,199}$")
    topics: list[str] = Field(min_length=1, max_length=60)


class _Registry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    version: int = Field(ge=1)
    sites: list[_Site] = Field(max_length=200)


@dataclass(frozen=True)
class Site:
    origin: str  # scheme://host[:port]
    name: Bilingual
    start: str
    # Each topic as a tuple of words: a multi-word topic ("last date") matches only
    # when all its words are in the request.
    topics: tuple[tuple[str, ...], ...]

    @property
    def host(self) -> str:
        return urlsplit(self.origin).hostname or ""

    @property
    def start_url(self) -> str:
        return f"{self.origin}{self.start}"


class RegistryError(Exception):
    pass


def parse_registry(text: str) -> list[Site]:
    try:
        reg = _Registry.model_validate(yaml.safe_load(text))
    except (ValidationError, yaml.YAMLError) as e:
        raise RegistryError("registry is not valid") from e
    origins = [s.origin for s in reg.sites]
    if len(set(origins)) != len(origins):
        raise RegistryError("a site is listed twice")
    return [
        Site(
            origin=s.origin,
            name=s.name,
            start=s.start,
            topics=tuple(t for t in (tuple(words_of(x)) for x in s.topics) if t),
        )
        for s in reg.sites
    ]


def load_registry(path: str | Path, public_ring: KeyRing) -> list[Site]:
    """Verified registry, or an error: an unsigned or edited file never loads."""
    p = Path(path)
    sig = p.with_name(p.name + ".sig")
    if not sig.exists():
        raise RegistryError("registry is not signed")
    text = p.read_text()
    try:
        verify_registry(text, sig.read_text(), public_ring)
    except SkillSignatureError as e:
        raise RegistryError("registry signature invalid") from e
    return parse_registry(text)


def topic_hits(site: Site, words: set[str]) -> list[str]:
    """The site's topics the request mentions (only registry vocabulary is kept)."""
    return [" ".join(t) for t in site.topics if set(t) <= words]


def match_site(sites: list[Site], words: set[str]) -> tuple[Site, list[str]] | None:
    """The site whose topics the request mentions most; None when none does (then
    Kural doesn't offer to look anywhere)."""
    best: tuple[int, Site, list[str]] | None = None
    for site in sites:
        hits = topic_hits(site, words)
        if hits and (best is None or len(hits) > best[0]):
            best = (len(hits), site, hits)
    return (best[1], best[2]) if best else None
