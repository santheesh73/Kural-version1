"""Receipts and the "what did you do?" replay — built from recorded actions only."""

from __future__ import annotations

from kural.contracts.common import Bilingual
from kural.contracts.receipt import Receipt, ReceiptAction
from kural.contracts.skill import Action

_EN = {
    Action.GOTO: "opened the website",
    Action.FILL: "filled in {fields}",
    Action.SELECT: "chose {fields}",
    Action.CLICK: "pressed a button",
    Action.WAIT_FOR: "waited for the page",
    Action.EXTRACT: "read a value from the page",
}
_TA = {
    Action.GOTO: "இணையதளத்தைத் திறந்தேன்",
    Action.FILL: "{fields} நிரப்பினேன்",
    Action.SELECT: "{fields} தேர்ந்தெடுத்தேன்",
    Action.CLICK: "ஒரு பொத்தானை அழுத்தினேன்",
    Action.WAIT_FOR: "பக்கத்திற்காக காத்திருந்தேன்",
    Action.EXTRACT: "பக்கத்திலிருந்து ஒரு மதிப்பைப் படித்தேன்",
}


def _fields(a: ReceiptAction) -> str:
    return ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in a.masked_values.items())


def replay(receipt: Receipt) -> Bilingual:
    en: list[str] = []
    ta: list[str] = []
    for i, a in enumerate(receipt.actions, 1):
        f = _fields(a)
        e = f"{i}. I {_EN[a.action].format(fields=f)}"
        t = f"{i}. {_TA[a.action].format(fields=f)}"
        if a.confirmed_by:
            e += " — after you said yes" + (
                " and your helper approved" if "guardian" in a.confirmed_by else ""
            )
            t += " — நீங்கள் ஆம் என்று சொன்ன பிறகு"
        en.append(e + ".")
        ta.append(t + ".")
    en.append(f"Result: {receipt.spoken_summary.en}")
    ta.append(f"முடிவு: {receipt.spoken_summary.ta}")
    return Bilingual(ta=" ".join(ta), en=" ".join(en))
