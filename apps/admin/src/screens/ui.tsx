import type { ReactNode } from "react";
import { ApiError, type Risk } from "../api";

export function Panel({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <section aria-labelledby={id} className="space-y-3 rounded-lg border bg-white p-4">
      <h2 id={id} className="text-lg font-semibold">
        {title}
      </h2>
      {children}
    </section>
  );
}

/** Polite status for outcomes, assertive alert for refusals (the API's own reason). */
export function Feedback({ ok, err }: { ok: string; err: string }) {
  return (
    <>
      <p role="status" aria-live="polite" className="min-h-6">
        {ok}
      </p>
      <p role="alert" className="min-h-6 font-semibold text-red-800">
        {err}
      </p>
    </>
  );
}

export const reason = (e: unknown) =>
  e instanceof ApiError ? e.message : "Something went wrong; try again.";

export const btn = "rounded border px-3 py-1 disabled:opacity-50";
export const btnPrimary = "rounded bg-slate-900 px-3 py-1 text-white disabled:opacity-50";
export const btnDanger = "rounded bg-red-800 px-3 py-1 text-white disabled:opacity-50";

export function Diff({ text, label }: { text: string; label: string }) {
  return (
    <pre
      aria-label={label}
      tabIndex={0}
      className="max-h-96 overflow-auto rounded bg-slate-50 p-2 text-sm"
    >
      {text.split("\n").map((l, i) => (
        <span
          key={i}
          className={
            l.startsWith("+")
              ? "block text-green-900"
              : l.startsWith("-")
                ? "block text-red-900"
                : "block"
          }
        >
          {/* Non-colour cue as well: the +/- prefix stays visible. */}
          {l || " "}
        </span>
      ))}
    </pre>
  );
}

/** What a reviewer must not miss: lowered risks, secret, allow-list and helper changes. */
export function RiskSummary({ risk }: { risk: Risk | null | undefined }) {
  if (!risk) return null;
  const changes = (risk.risk_changes ?? []).map((c) => `${c.step}: ${c.from} → ${c.to}`);
  const rows: [string, string[] | undefined, boolean][] = [
    ["Risk LOWERED on (a write made to look like a read?)", risk.risk_lowered, true],
    ["Every risk change", changes, false],
    ["Write steps removed", risk.write_steps_removed, true],
    ["Submit-named clicks allowed as read (`lookup`)", risk.lookup_steps_added, true],
    ["Helper approval dropped from", risk.helper_dropped, true],
    ["Helper approval added to", risk.helper_added, false],
    ["Secret steps added", risk.secret_steps_added, true],
    ["Secret steps removed", risk.secret_steps_removed, true],
    ["New hosts (a maintainer must approve each)", risk.hosts_added, true],
    ["Hosts removed", risk.hosts_removed, false],
    ["Spoken text extracts to check (new or changed pattern)", risk.text_extracts_to_check, true],
    ["Personal slots spoken in full", risk.pii_spoken_in_full, true],
    ["Write steps new or changed", risk.write_steps?.map((w) => Object.values(w).join(" ")), false],
  ];
  const shown = rows.flatMap(([k, v, loud]): [string, string[], boolean][] =>
    v?.length ? [[k, v, loud]] : [],
  );
  const attention = !!risk.needs_attention;
  return (
    <section
      aria-labelledby="risk-h"
      role={attention ? "alert" : undefined}
      className={attention ? "border-4 border-red-800 bg-red-50 p-3" : "border p-3"}
    >
      <h3 id="risk-h" className="font-semibold">
        {attention ? "NEEDS ATTENTION — " : ""}Risk summary
        {risk.first_version ? " (first version of this skill)" : ""}
      </h3>
      {risk.previous_unreadable && (
        <p className="font-semibold">
          The previous version no longer passes the current rules, so nothing could be compared.
        </p>
      )}
      {shown.length ? (
        <ul className="list-disc pl-6">
          {shown.map(([k, v, loud]) => (
            <li key={k} className={loud ? "font-semibold text-red-800" : undefined}>
              <strong>{k}:</strong> {v.join(", ")}
            </li>
          ))}
        </ul>
      ) : (
        <p>No risky changes.</p>
      )}
    </section>
  );
}
