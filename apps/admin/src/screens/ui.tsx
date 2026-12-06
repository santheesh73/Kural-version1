import type { ReactNode } from "react";
import { ApiError } from "../api";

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
