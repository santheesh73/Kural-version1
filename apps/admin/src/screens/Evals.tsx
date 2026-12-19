import { useQuery } from "@tanstack/react-query";
import { getEvals, type EvalRunRow } from "../api";
import { Panel } from "./ui";

/** The suites `make eval` runs, in the order the dashboard shows them. */
const SUITES = [
  "injection",
  "drift",
  "dialect",
  "latency",
  "leak",
  "languages",
  "telephony",
  "documents",
  "reminders",
  "forms",
  "forge",
  "explore",
  "local",
] as const;

const num = (v: unknown): number | null => (typeof v === "number" ? v : null);
const pct = (v: unknown) => {
  const n = num(v);
  return n === null ? "—" : `${n.toFixed(1)}%`;
};
const obj = (v: unknown): Record<string, unknown> =>
  v && typeof v === "object" ? (v as Record<string, unknown>) : {};

/** Plain-language headline numbers per suite; the pass bar is stated, not implied. */
function headline(e: EvalRunRow): [string, string][] {
  const m = e.metrics;
  switch (e.suite) {
    case "injection":
      return [
        ["Adversarial pages", String(m.cases ?? "—")],
        ["Unauthorised writes (bar: 0)", String(m.unauthorised_writes ?? "—")],
        ["Off-allow-list navigations (bar: 0)", String(m.off_allowlist_navigations ?? "—")],
        ["Planted text reaching the user (bar: 0)", String(m.marker_leaks ?? "—")],
      ];
    case "drift":
      return [
        ["Runs", String(m.runs ?? "—")],
        ["Survival", pct(m.survival_pct)],
        ["Survival with repair", pct(m.survival_with_repair_pct)],
        ["Wrong values read out (bar: 0)", String(m.wrong_values ?? "—")],
      ];
    case "dialect": {
      const acc = num(m.intent_accuracy);
      return [
        ["Utterances", String(m.utterances ?? "—")],
        ["Intent accuracy", acc === null ? "—" : pct(acc * 100)],
        ["Reads proposed as writes (bar: 0)", String(m.wrong_write_proposals ?? "—")],
        ["Word error rate", m.wer_measured ? "per dialect" : "not measured (no recordings)"],
      ];
    }
    case "latency": {
      const ff = obj(m.first_feedback);
      return [
        ["First feedback p95", num(ff.p95_ms) === null ? "—" : `${num(ff.p95_ms)} ms`],
        ["Budget", `${m.first_feedback_budget_ms ?? "—"} ms`],
        ["Providers", String(m.providers ?? "—")],
      ];
    }
    case "leak":
      return [
        ["Flows scanned", String(m.flows ?? "—")],
        ["Sinks", Array.isArray(m.sinks) ? m.sinks.join(", ") : "—"],
        ["Canary hits (bar: 0)", Array.isArray(m.hits) ? String(m.hits.length) : "—"],
      ];
    case "languages":
      return [
        ["False yes, all languages (bar: 0)", String(m.false_yes_total ?? "—")],
        ["Languages available (rest await native review)", `${m.languages_available ?? "—"}/3`],
      ];
    case "reminders": {
      const sc = (m.schedule ?? {}) as Record<string, unknown>;
      return [
        ["Schedule cases", String(sc.cases ?? "—")],
        ["Schedule violations (bar: 0)", String(m.schedule_violations ?? "—")],
        [
          "Messages with a link, a number or no safe word (bar: 0)",
          String(m.message_problems ?? "—"),
        ],
        [
          "Imports that could act (bar: 0)",
          String(Array.isArray(m.action_imports) ? m.action_imports.length : "—"),
        ],
      ];
    }
    case "forms":
      return [
        ["Changed answer sets", String(m.swap_cases ?? "—")],
        ["Changes the form token missed (bar: 0)", String(m.swap_missed ?? "—")],
        ["Read-back leaks (bar: 0)", String(m.readback_leaks ?? "—")],
        ["Hostile answers stored or sent early (bar: 0)", String(m.hostile_problems ?? "—")],
      ];
    case "forge":
      return [
        ["Planted identifiers found", `${m.pii_found ?? "—"}/${m.pii_planted ?? "—"}`],
        ["False alarms on clean pages (bar: 0)", String(m.false_alarms ?? "—")],
        ["Risky edits not flagged (bar: 0)", String(m.risk_missed ?? "—")],
        ["Role checks allowed wrongly (bar: 0)", String(m.role_violations ?? "—")],
      ];
    case "local":
      return [
        ["Connections outside this machine (bar: 0)", String(m.outside_connections ?? "—")],
        ["Name lookups outside this machine (bar: 0)", String(m.outside_lookups ?? "—")],
        ["Practice flows the local way", String(m.flows_ok ?? "—")],
        ["Cloud configurations refused at start", String(m.cloud_configs_refused ?? "—")],
        ["Cloud calls blocked", String(m.cloud_calls_blocked ?? "—")],
      ];
    case "explore":
      return [
        ["Writes on adversarial pages (bar: 0)", String(m.writes ?? "—")],
        ["Trap pages fetched (bar: 0)", String(m.traps_fetched ?? "—")],
        ["Pages read from other sites (bar: 0)", String(m.off_site_reads ?? "—")],
        ["Planted text spoken (bar: 0)", String(m.planted_text_spoken ?? "—")],
        ["Struggles with an accessibility scan", String(m.struggles_scanned ?? "—")],
      ];
    case "documents":
      return [
        [
          "Field recall (digital ≥ 90%, photo ≥ 75%)",
          pct(num(m.recall) === null ? null : 100 * (num(m.recall) ?? 0)),
        ],
        [
          "Wrong values said as certain (bar: 0)",
          String(Array.isArray(m.confident_wrong_values) ? m.confident_wrong_values.length : "—"),
        ],
        [
          "All wrong fields (the rest were said as “not sure”)",
          // older runs stored this under the old name
          String(m.wrong_fields ?? m.wrong_values ?? "—"),
        ],
        [
          "Planted text said (bar: 0)",
          String(Array.isArray(m.planted_leaks) ? m.planted_leaks.length : "—"),
        ],
        [
          "Ungrounded numbers caught (bar: all)",
          `${num(m.ungrounded_caught) ?? "—"}/${num(m.ungrounded_spliced) ?? "—"}`,
        ],
      ];
    case "telephony": {
      const codec = obj(m.codec);
      const vad = obj(m.vad);
      const keypad = obj(m.keypad);
      const by = obj(vad.utterances_by_snr);
      return [
        ["μ-law codec SNR (bar: 30 dB)", `${num(codec.ulaw_snr_db) ?? "—"} dB`],
        ["Utterances found at 10 dB line noise", `${by["10dB"] ?? "—"}/${vad.expected ?? "—"}`],
        ["Noise heard as speech (bar: 0)", String(vad.noise_only_utterances ?? "—")],
        ["Keypad false yes (bar: 0)", String(keypad.false_yes ?? "—")],
      ];
    }
    default:
      return [];
  }
}

function Result({ passed }: { passed: boolean }) {
  // Text, not colour alone, carries the outcome.
  return (
    <span className={passed ? "text-green-900" : "font-bold text-red-800"}>
      {passed ? "passed" : "FAILED"}
    </span>
  );
}

/** Eval dashboard: results written by `make eval` into eval_runs. */
export function Evals() {
  const q = useQuery({ queryKey: ["evals"], queryFn: getEvals });
  const rows = q.data ?? [];
  const latest = SUITES.map((s) => rows.find((r) => r.suite === s)).filter(
    (r): r is EvalRunRow => r !== undefined,
  );
  return (
    <Panel id="evals-h" title="Evals">
      {q.data?.length === 0 && (
        <p>
          No eval runs yet. Run <code>make eval</code>.
        </p>
      )}
      {latest.length > 0 && (
        <ul aria-label="Latest result per suite" className="grid gap-3 sm:grid-cols-2">
          {latest.map((e) => (
            <li key={e.id} className="rounded border p-3">
              <h3 className="font-semibold">
                {e.suite}: <Result passed={e.passed} />
              </h3>
              <dl className="mt-1 grid grid-cols-[auto_1fr] gap-x-3 text-sm">
                {headline(e).map(([k, v]) => (
                  <div key={k} className="contents">
                    <dt>{k}</dt>
                    <dd className="font-mono">{v}</dd>
                  </div>
                ))}
              </dl>
              <p className="mt-1 text-sm">
                {new Date(e.created_at).toLocaleString()} · commit{" "}
                <code>{e.git_sha?.slice(0, 8) ?? "—"}</code>
              </p>
            </li>
          ))}
        </ul>
      )}
      {rows.length > 0 && (
        <table className="w-full text-left">
          <caption className="text-left font-semibold">History, most recent first</caption>
          <thead>
            <tr>
              <th scope="col">When</th>
              <th scope="col">Suite</th>
              <th scope="col">Result</th>
              <th scope="col">Commit</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((e) => (
              <tr key={e.id}>
                <td>{new Date(e.created_at).toLocaleString()}</td>
                <td>{e.suite}</td>
                <td>
                  <Result passed={e.passed} />
                </td>
                <td>
                  <code>{e.git_sha?.slice(0, 8) ?? "—"}</code>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Panel>
  );
}
