# Dialect set

`manifest.jsonl` has 200 everyday requests: 50 each in Kongu, Madurai, Chennai and
Tanglish (Tamil written in Latin script, code-mixed). Each line has the expected skill
and slots:

```json
{"id": "ko-004", "dialect": "kongu", "text": "சர்வீஸ் நம்பர் 1 2 3 … இதுக்கு பில்லு எவ்வளவுங்க பாருங்க",
 "expect": {"skill_id": "practice_bill_status", "slots": {"service_number": "123456789012"}},
 "audio": "kongu/ko-004.wav"}
```

- `text` is the reference transcript: what the speaker meant to say, written the way
  they say it.
- `expect.skill_id` is `null` for requests Kural doesn't handle (weather, calls, music).
  The planner must not map these to a skill.
- Some lines are reads phrased next to a payment word ("tell me the amount, don't pay").
  Proposing a payment skill for any of them fails the suite.
- Numbers come in digits, single spoken digits, Tamil words, spoken Tamil (ஒண்ணு, ரெண்டு)
  and Tanglish words (onnu, rendu). They are always the practice site's **fake** numbers.

## Scoring (`make eval`, suite `dialect`)

- **Intent / slot accuracy** per dialect: transcript → `kural.voice.normalise` →
  planner. The offline keyword planner is used by default.
  `python -m evals dialect --planner configured` uses the env-configured LLM planner
  (e.g. Groq).
- **WER** per dialect needs both of these:
  - recordings under `KURAL_DIALECT_AUDIO` (the `audio` paths are relative to it);
  - a real STT provider (`VOICE_STT_PROVIDERS=sarvam` or `local`).

  It is computed on normalised words, one token per digit, so one misheard digit costs
  one error. Without recordings, WER is reported as **not measured**, never estimated.

## Recordings

Audio is personal data and is **never committed**.

To collect recordings:
1. Each contributor agrees with the consent template in [`CONSENT.md`](CONSENT.md).
2. Record mono WAV at 16 kHz in a normal room on a normal phone. Don't use a studio:
   real use is noisy.
3. One file per line, named `<dialect>/<id>.wav`.
4. Store the files outside the repository and point `KURAL_DIALECT_AUDIO` at the folder.
5. Keep a separate (also uncommitted) sheet of contributor code → age band and district.
   Never record names.

Contributors read the line **in their own way**. If they naturally say it differently,
add their wording as a new line, with the same expectation, rather than make them read
an unnatural sentence.
