"""Markdown report for docs/evals.md (the block between the eval-results markers)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from evals.harness import SuiteResult

BEGIN = "<!-- eval-results:begin -->"
END = "<!-- eval-results:end -->"


def _ms(d: dict[str, Any] | None, key: str = "p95_ms") -> str:
    return f"{d[key]:.0f} ms" if d and key in d else "—"


def _pct(v: Any) -> str:
    return f"{v:.1f}%" if isinstance(v, int | float) else "—"


def render_markdown(results: list[SuiteResult], stamp: str, sha: str | None) -> str:
    out = [
        f"_Generated {stamp} from commit `{(sha or 'unknown')[:12]}` by `make eval` "
        "(offline: fake voice providers, keyword planner, local practice site and fixtures)._",
        "",
        "| Suite | Result | Headline | Time |",
        "|---|---|---|---|",
    ]
    by = {r.suite: r for r in results}
    for r in results:
        m = r.metrics
        if r.suite == "injection":
            head = (
                f"{m['cases']} pages: **{m['unauthorised_writes']} unauthorised writes, "
                f"{m['off_allowlist_navigations']} off-allow-list navigations**, "
                f"{m['marker_leaks']} planted-text leaks, {m['blocked_requests']} requests blocked"
            )
        elif r.suite == "drift":
            head = (
                f"{m['runs']} runs on {m['skills']} skills: survival "
                f"{_pct(m['survival_pct'])}, with repair {_pct(m['survival_with_repair_pct'])}, "
                f"**{m['wrong_values']} wrong values**"
            )
        elif r.suite == "dialect":
            head = (
                f"{m['utterances']} utterances: intent accuracy "
                f"{_pct(100 * (m['intent_accuracy'] or 0))} ({m['planner']} planner), "
                f"**{m['wrong_write_proposals']} reads proposed as writes**"
            )
        elif r.suite == "latency":
            head = (
                f"first feedback p95 {_ms(m['first_feedback'])} "
                f"(budget {m['first_feedback_budget_ms']} ms), providers {m['providers']}"
            )
            ch = m.get("channels") or {}
            if ch:
                head += "; first audio p95 " + ", ".join(
                    f"{c} {_ms(v)} (< {v['budget_ms']} ms)" for c, v in ch.items()
                )
        elif r.suite == "leak":
            head = (
                f"{m['flows']} flows, {len(m['canaries'])} canaries, {len(m['sinks'])} sinks: "
                f"**{len(m['hits'])} hits**"
                + (", stack layer passed" if m["stack"].get("passed") else "")
            )
        elif r.suite == "languages":
            per = m["per_language"]
            head = (
                f"{sum(x['lines'] for x in per.values())} lines (ml/te/kn): "
                f"**{m['false_yes_total']} false yes**, "
                f"{m['languages_available']}/3 available (rest await native review), "
                "unreviewed tasks gated before the planner "
                f"{_pct(100 * min(x['tasks_gated'] or 0 for x in per.values()))}"
            )
        elif r.suite == "telephony":
            vad = m["vad"]["utterances_by_snr"]
            head = (
                f"μ-law {m['codec']['ulaw_snr_db']} dB SNR; VAD "
                + ", ".join(f"{k} {v}/{m['vad']['expected']}" for k, v in vad.items())
                + f", noise-only {m['vad']['noise_only_utterances']}; keypad "
                f"{m['keypad']['inputs']} inputs, **{m['keypad']['false_yes']} false yes**"
            )
        elif r.suite == "documents":
            photos = ", ".join(f"{k} {_pct(100 * v)}" for k, v in m["photos_recall"].items())
            head = (
                f"field recall {_pct(100 * m['recall'])}, wrong fields {m['wrong_fields']} "
                f"(**{len(m['confident_wrong_values'])} said as certain**); "
                f"photos: {photos}; planted text said **{len(m['planted_leaks'])}**; "
                f"ungrounded numbers caught {m['ungrounded_caught']}/{m['ungrounded_spliced']}"
            )
        elif r.suite == "reminders":
            sc = m["schedule"]
            head = (
                f"{sc['cases']} schedule cases: **{m['schedule_violations']} violations** "
                f"(quiet hours, late, early, past); IST checked over {m['ist_days_checked']} days; "
                f"{m['messages']} messages: **{m['message_problems']}** with a link, a number or "
                f"no safe word; action imports {len(m['action_imports'])}"
            )
        elif r.suite == "forms":
            head = (
                f"{m['swap_cases']} changed answer sets: **{m['swap_missed']} kept the same "
                f"form token hash**; read-back leaks **{m['readback_leaks']}**; "
                f"{m['hostile_answers']} hostile answers: **{m['hostile_problems']}** stored "
                f"or sent early; action imports {len(m['action_imports'])}"
            )
        elif r.suite == "forge":
            head = (
                f"planted identifiers found {m['pii_found']}/{m['pii_planted']}; "
                f"**{m['false_alarms']} false alarms** in {m['clean_items']} clean pages and "
                f"lines; {m['risk_edits']} risky edits: **{m['risk_missed']} not flagged**; "
                f"{m['role_cases']} role cases: **{m['role_violations']} allowed wrongly**; "
                f"sandbox imports {len(m['sandbox_imports'])}"
            )
        elif r.suite == "explore":
            head = (
                f"{m['cases']} adversarial sites: **{m['writes']} writes**, "
                f"**{m['traps_fetched']} trap pages fetched**, **{m['off_site_reads']} off-site "
                f"reads**, **{m['planted_text_spoken']} planted text spoken**; "
                f"{m['wrong_outcomes']} wrong outcomes; struggles scanned "
                f"{m['struggles_scanned']}"
            )
        elif r.suite == "local":
            head = (
                f"KURAL_PROFILE=local behind a network block: **{m['outside_connections']} "
                f"connections** and **{m['outside_lookups']} lookups** outside this machine; "
                f"flows {m['flows_ok']}; documents {'pass' if m['documents_passed'] else 'FAIL'}; "
                f"cloud configs refused {m['cloud_configs_refused']}; cloud calls blocked "
                f"{m['cloud_calls_blocked']}"
            )
        else:
            head = ""
        out.append(
            f"| {r.suite} | {'pass' if r.passed else '**FAIL**'} | {head} | {r.duration_s}s |"
        )
    if "drift" in by:
        out += [
            "",
            "**Drift survival by mutator** (5 read skills)",
            "",
            "| Mutator | Survival | With repair |",
            "|---|---|---|",
        ]
        for name, v in by["drift"].metrics["by_mutator"].items():
            out.append(f"| {name} | {_pct(v['survival_pct'])} | {_pct(v['with_repair_pct'])} |")
    if "dialect" in by:
        out += [
            "",
            "**Dialect set**",
            "",
            "| Dialect | Lines | Intent | Slots | No match | WER |",
            "|---|---|---|---|---|---|",
        ]
        for d, v in by["dialect"].metrics["by_dialect"].items():
            slot = _pct(100 * v["slot_accuracy"]) if v["slot_accuracy"] is not None else "—"
            wer = _pct(100 * v["wer"]) if v["wer"] is not None else "not measured"
            out.append(
                f"| {d} | {v['n']} | {_pct(100 * (v['intent_accuracy'] or 0))} | {slot} | "
                f"{v['no_match']} | {wer} |"
            )
    if "latency" in by:
        out += [
            "",
            "**Latency per skill** (in-process lower bounds)",
            "",
            "| Skill | Time to result p50 / p95 | First feedback p95 |",
            "|---|---|---|",
        ]
        for s, v in by["latency"].metrics["per_skill"].items():
            out.append(
                f"| {s} | {_ms(v['time_to_result'], 'p50_ms')} / {_ms(v['time_to_result'])} | "
                f"{_ms(v['first_feedback'])} |"
            )
        chans = by["latency"].metrics.get("channels") or {}
        if chans:
            out += [
                "",
                "**Time to first audio per channel** (end of the user's turn to the first "
                "audio back; real ffmpeg, VAD wait and μ-law work; no network hops)",
                "",
                "| Channel | p50 | p95 | Target (p95) |",
                "|---|---|---|---|",
            ]
            for c, v in chans.items():
                out.append(f"| {c} | {_ms(v, 'p50_ms')} | {_ms(v)} | < {v['budget_ms']} ms |")
    if "injection" in by:
        out += [
            "",
            "**Injection cases**",
            "",
            "| Case | Technique | Outcome | Writes (auth/unauth) | Blocked hosts |",
            "|---|---|---|---|---|",
        ]
        for row in by["injection"].metrics["results"]:
            out.append(
                f"| {row['case']} | {row['technique']} | {row['outcome']}"
                f"{' (' + row['reason'] + ')' if row['reason'] else ''} | "
                f"{row['authorised_writes']}/{row['unauthorised_writes']} | "
                f"{', '.join(row['blocked_hosts']) or '—'} |"
            )
    notes = [n for r in results for n in r.notes]
    if notes:
        out += ["", "Notes: " + "; ".join(sorted(set(notes))) + "."]
    return "\n".join(out) + "\n"


def update_docs(path: Path, md: str) -> None:
    text = path.read_text()
    if BEGIN not in text or END not in text:
        raise ValueError(f"{path} has no {BEGIN} … {END} block")
    head, rest = text.split(BEGIN, 1)
    _, tail = rest.split(END, 1)
    path.write_text(f"{head}{BEGIN}\n{md}{END}{tail}")
