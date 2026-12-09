from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Bilingual(Strict):
    ta: str
    en: str


class Multilingual(Bilingual):
    """Tamil and English always; Malayalam, Telugu and Kannada optional (v2).

    A subclass of ``Bilingual``, so everything that reads ``ta``/``en`` keeps working.
    Extra-language text is spoken only once that language is reviewed
    (``kural/core/languages.py``) and, for skill text, once the skill lists the language
    in ``languages`` (it is signed only after review).
    """

    ml: str | None = None
    te: str | None = None
    kn: str | None = None
