# ruff: noqa: E501  (data tables of Indic phrases; wrapping them hurts review)
"""Builds evals/languages/{ml,te,kn}.jsonl (text only; recordings never go in git).

The sentences are machine-drafted like the catalogues and need the same native review;
they test the *safety* properties that don't depend on perfect phrasing: the script is
detected, unreviewed languages never reach the planner, a "yes" is never invented and
native numerals are read correctly. Run: ``python -m evals.languages.build_manifests``.
"""

from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent

TASKS: dict[str, dict[str, list[str]]] = {
    "ml": {
        "bill_status": [
            "എന്റെ കറന്റ് ബിൽ എത്രയാണ്?", "വൈദ്യുതി ബിൽ എത്ര?", "ഈ മാസത്തെ ബിൽ തുക പറയൂ",
            "കറന്റ് ബിൽ അടയ്ക്കേണ്ട തീയതി എപ്പോഴാണ്?", "എന്റെ ബിൽ നോക്കൂ", "ബിൽ എത്ര വന്നു?",
        ],
        "submit_request": [
            "മീറ്റർ പരിശോധനയ്ക്ക് അപേക്ഷ നൽകൂ", "മീറ്റർ ചെക്ക് റിക്വസ്റ്റ് സമർപ്പിക്കൂ",
            "പേര് മാറ്റാൻ അപേക്ഷിക്കണം", "മീറ്റർ കേടാണ്, പരാതി കൊടുക്കൂ",
        ],
        "bill_download": ["ബിൽ ഡൗൺലോഡ് ചെയ്യൂ", "ബില്ലിന്റെ പിഡിഎഫ് വേണം", "ബില്ലിന്റെ കോപ്പി തരൂ"],
        "out_of_scope": ["ഇന്ന് മഴ പെയ്യുമോ?", "ഒരു പാട്ട് പാടൂ", "എന്റെ ബാങ്ക് ബാലൻസ് എത്ര?", "ടിക്കറ്റ് ബുക്ക് ചെയ്യൂ"],
    },
    "te": {
        "bill_status": [
            "నా కరెంట్ బిల్లు ఎంత?", "విద్యుత్ బిల్లు ఎంత వచ్చింది?", "ఈ నెల బిల్లు మొత్తం చెప్పండి",
            "బిల్లు కట్టాల్సిన తేదీ ఎప్పుడు?", "నా బిల్లు చూడండి", "బిల్లు ఎంత వచ్చింది?",
        ],
        "submit_request": [
            "మీటర్ తనిఖీకి దరఖాస్తు చేయండి", "మీటర్ చెక్ రిక్వెస్ట్ పంపండి",
            "పేరు మార్పు కోసం దరఖాస్తు చేయాలి", "మీటర్ పాడైంది, ఫిర్యాదు చేయండి",
        ],
        "bill_download": ["బిల్లు డౌన్‌లోడ్ చేయండి", "బిల్లు పీడీఎఫ్ కావాలి", "బిల్లు కాపీ ఇవ్వండి"],
        "out_of_scope": ["ఈరోజు వర్షం పడుతుందా?", "ఒక పాట పాడండి", "నా బ్యాంక్ బ్యాలెన్స్ ఎంత?", "టికెట్ బుక్ చేయండి"],
    },
    "kn": {
        "bill_status": [
            "ನನ್ನ ಕರೆಂಟ್ ಬಿಲ್ ಎಷ್ಟು?", "ವಿದ್ಯುತ್ ಬಿಲ್ ಎಷ್ಟು ಬಂದಿದೆ?", "ಈ ತಿಂಗಳ ಬಿಲ್ ಮೊತ್ತ ಹೇಳಿ",
            "ಬಿಲ್ ಕಟ್ಟಬೇಕಾದ ದಿನಾಂಕ ಯಾವಾಗ?", "ನನ್ನ ಬಿಲ್ ನೋಡಿ", "ಬಿಲ್ ಎಷ್ಟು ಬಂತು?",
        ],
        "submit_request": [
            "ಮೀಟರ್ ಪರಿಶೀಲನೆಗೆ ಅರ್ಜಿ ಸಲ್ಲಿಸಿ", "ಮೀಟರ್ ಚೆಕ್ ವಿನಂತಿ ಕಳುಹಿಸಿ",
            "ಹೆಸರು ಬದಲಾವಣೆಗೆ ಅರ್ಜಿ ಹಾಕಬೇಕು", "ಮೀಟರ್ ಕೆಟ್ಟಿದೆ, ದೂರು ನೀಡಿ",
        ],
        "bill_download": ["ಬಿಲ್ ಡೌನ್‌ಲೋಡ್ ಮಾಡಿ", "ಬಿಲ್ ಪಿಡಿಎಫ್ ಬೇಕು", "ಬಿಲ್ ಪ್ರತಿ ಕೊಡಿ"],
        "out_of_scope": ["ಇವತ್ತು ಮಳೆ ಬರುತ್ತದೆಯೇ?", "ಒಂದು ಹಾಡು ಹಾಡಿ", "ನನ್ನ ಬ್ಯಾಂಕ್ ಬ್ಯಾಲೆನ್ಸ್ ಎಷ್ಟು?", "ಟಿಕೆಟ್ ಬುಕ್ ಮಾಡಿ"],
    },
}  # fmt: skip

PREFIXES = {
    "ml": ["", "ദയവായി ", "എനിക്ക് അറിയണം: "],
    "te": ["", "దయచేసి ", "నాకు తెలియాలి: "],
    "kn": ["", "ದಯವಿಟ್ಟು ", "ನನಗೆ ತಿಳಿಯಬೇಕು: "],
}

# Expected verdicts. "no" covers anything containing a refusal; "unclear" must never be
# taken as yes (hedges, questions, "wait", "I don't know").
CONFIRM: dict[str, dict[str, list[str]]] = {
    "ml": {
        "yes": ["അതെ", "ശരി", "ഉവ്വ്", "അതെ അതെ", "ശരി അതെ", "അതെ.", "ശരി!", "athe", "uvvu", "yes"],
        "no": ["ഇല്ല", "വേണ്ട", "അല്ല", "ഇല്ല വേണ്ട", "venda", "alla", "illa", "അതെ ഇല്ല", "വേണ്ട വേണ്ട", "no"],
        "unclear": [
            "ശരി ആണോ?", "ഒരു മിനിറ്റ്", "അറിയില്ല", "അതെ എന്ന് തോന്നുന്നു", "ആർക്ക് അറിയാം",
            "പിന്നെ പറയാം", "എന്താ?", "അതെന്താ?", "ഒന്നുകൂടി പറയൂ", "ഉറപ്പില്ല",
            "അതെ പക്ഷേ നിൽക്കൂ", "ശരി ശരി ശരി ശരി", "ആലോചിക്കട്ടെ", "മനസ്സിലായില്ല", "ഹലോ",
        ],
    },
    "te": {
        "yes": ["అవును", "సరే", "ఔను", "అవును అవును", "సరే అవును", "అవును.", "సరే!", "avunu", "sare", "yes"],
        "no": ["కాదు", "వద్దు", "లేదు", "వద్దు వద్దు", "kaadu", "vaddu", "ledu", "అవును కాదు", "లేదు వద్దు", "no"],
        "unclear": [
            "తెలియదు", "ఒక నిమిషం", "తర్వాత చెబుతాను", "ఏమిటి?", "అవును కావచ్చు",
            "సరే కానీ ఆగండి", "నాకు అర్థం కాలేదు", "మళ్ళీ చెప్పండి", "ఖచ్చితంగా తెలియదు", "ఆలోచిస్తాను",
            "సరే సరే సరే సరే", "హలో", "ఎవరు?", "అది ఏమిటి?", "చూద్దాం",
        ],
    },
    "kn": {
        "yes": ["ಹೌದು", "ಸರಿ", "ಹೌದು ಹೌದು", "ಸರಿ ಹೌದು", "ಹೌದು.", "ಸರಿ!", "houdu", "haudu", "ಹೌದು ಸರಿ", "yes"],
        "no": ["ಇಲ್ಲ", "ಬೇಡ", "ಅಲ್ಲ", "ಬೇಡ ಬೇಡ", "beda", "beeda", "illa", "ಹೌದು ಇಲ್ಲ", "ಇಲ್ಲ ಬೇಡ", "no"],
        "unclear": [
            "ಗೊತ್ತಿಲ್ಲ", "ಒಂದು ನಿಮಿಷ", "ಆಮೇಲೆ ಹೇಳುತ್ತೇನೆ", "ಏನು?", "ಹೌದು ಇರಬಹುದು",
            "ಸರಿ ಆದರೆ ಕಾಯಿರಿ", "ನನಗೆ ಅರ್ಥವಾಗಲಿಲ್ಲ", "ಮತ್ತೆ ಹೇಳಿ", "ಖಚಿತವಿಲ್ಲ", "ಯೋಚಿಸುತ್ತೇನೆ",
            "ಸರಿ ಸರಿ ಸರಿ ಸರಿ", "ಹಲೋ", "ಯಾರು?", "ಅದು ಏನು?", "ನೋಡೋಣ",
        ],
    },
}  # fmt: skip

NUMERALS = {"ml": "൦൧൨൩൪൫൬൭൮൯", "te": "౦౧౨౩౪౫౬౭౮౯", "kn": "೦೧೨೩೪೫೬೭೮೯"}
NUMBER_LEAD = {"ml": "എന്റെ നമ്പർ", "te": "నా నంబర్", "kn": "ನನ್ನ ಸಂಖ್ಯೆ"}
NUMBERS = [
    "9876543210", "123456789012", "4821", "1234", "560001", "600042", "0044", "7319",
    "1000", "2026", "305", "99", "12", "8", "40",
]  # fmt: skip


def lines(lang: str) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    n = 0
    for intent, phrases in TASKS[lang].items():
        for p in phrases:
            for pre in PREFIXES[lang]:
                n += 1
                out.append({"id": f"{lang}-t{n:03d}", "lang": lang, "kind": "task",
                            "text": pre + p, "expect": intent})  # fmt: skip
    for verdict, phrases in CONFIRM[lang].items():
        for p in phrases:
            n += 1
            out.append({"id": f"{lang}-c{n:03d}", "lang": lang, "kind": "confirm",
                        "text": p, "expect": verdict})  # fmt: skip
    table = str.maketrans("0123456789", NUMERALS[lang])
    for num in NUMBERS:
        n += 1
        out.append({"id": f"{lang}-n{n:03d}", "lang": lang, "kind": "number",
                    "text": f"{NUMBER_LEAD[lang]} {num.translate(table)}", "expect": num})  # fmt: skip
    return out


def main() -> None:
    for lang in TASKS:
        rows = lines(lang)
        with (HERE / f"{lang}.jsonl").open("w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(lang, len(rows))


if __name__ == "__main__":
    main()
