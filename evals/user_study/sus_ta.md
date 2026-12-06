# System Usability Scale (SUS): Tamil and English

Read each statement aloud. The tester answers 1–5:

| Number | Tamil | English |
|---|---|---|
| 1 | முற்றிலும் உடன்படவில்லை | strongly disagree |
| 2 | உடன்படவில்லை | disagree |
| 3 | நடுநிலை | neutral |
| 4 | உடன்படுகிறேன் | agree |
| 5 | முற்றிலும் உடன்படுகிறேன் | strongly agree |

"அமைப்பு" (system) here means Kural.

> The Tamil wording is our translation. Before the study, have two bilingual reviewers
> independently back-translate it into English and reconcile any differences. Record the
> final wording here, so every tester hears the same sentences.

| # | தமிழ் | English |
|---|---|---|
| 1 | இந்த அமைப்பை அடிக்கடி பயன்படுத்த விரும்புவேன் என்று நினைக்கிறேன். | I think that I would like to use this system frequently. |
| 2 | இந்த அமைப்பு தேவையில்லாமல் சிக்கலாக இருப்பதாக உணர்ந்தேன். | I found the system unnecessarily complex. |
| 3 | இந்த அமைப்பைப் பயன்படுத்துவது எளிதாக இருந்தது என்று நினைத்தேன். | I thought the system was easy to use. |
| 4 | இதைப் பயன்படுத்த, தொழில்நுட்பம் தெரிந்த ஒருவரின் உதவி எனக்குத் தேவைப்படும் என்று நினைக்கிறேன். | I think that I would need the support of a technical person to be able to use this system. |
| 5 | இந்த அமைப்பின் பல்வேறு செயல்பாடுகள் நன்றாக ஒன்றிணைந்திருந்தன. | I found the various functions in this system were well integrated. |
| 6 | இந்த அமைப்பில் அதிகமான முரண்பாடுகள் இருந்தன என்று நினைத்தேன். | I thought there was too much inconsistency in this system. |
| 7 | பெரும்பாலானோர் இதை மிக விரைவாகக் கற்றுக்கொள்வார்கள் என்று நினைக்கிறேன். | I would imagine that most people would learn to use this system very quickly. |
| 8 | இந்த அமைப்பைப் பயன்படுத்துவது மிகவும் சிரமமாக இருந்தது. | I found the system very cumbersome to use. |
| 9 | இதைப் பயன்படுத்தும்போது எனக்கு மிகுந்த நம்பிக்கை இருந்தது. | I felt very confident using the system. |
| 10 | இதைப் பயன்படுத்தத் தொடங்கும் முன் நான் பல விஷயங்களைக் கற்றுக்கொள்ள வேண்டியிருந்தது. | I needed to learn a lot of things before I could get going with this system. |

**Scoring:**
1. For odd-numbered items, subtract 1 from the answer.
2. For even-numbered items, subtract the answer from 5.
3. Add the ten results and multiply by 2.5, for a score from 0 to 100.

`analysis.py` does this (`sus_score`).

Record the answers per participant as a row in a CSV with columns `participant,q1,…,q10`
(kept outside the repo).
