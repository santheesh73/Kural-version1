from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class CatalogEntry:
    skill_id: str
    title_en: str
    title_ta: str
    user_slots: tuple[str, ...]
    choices: dict[str, tuple[str, ...]] = field(default_factory=dict)
