import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import {
  exportTranslations,
  getTranslations,
  reviewTranslation,
  type Candidate,
  type Lang,
  type TranslationEntry,
} from "../api";
import { Feedback, Panel, btn, btnPrimary, reason } from "./ui";

const LANGS: [Lang, string][] = [
  ["ml", "Malayalam"],
  ["te", "Telugu"],
  ["kn", "Kannada"],
];

/** Native-speaker review. An approval is bound to the exact text (its hash); critical
 *  text (yes/no words, read-back) needs two reviewers, and any rejection blocks it. The
 *  maintainer exports the result and `scripts/apply_translation_reviews.py` writes it. */
export function Translations() {
  const qc = useQueryClient();
  const [lang, setLang] = useState<Lang>("ml");
  const list = useQuery({ queryKey: ["translations", lang], queryFn: () => getTranslations(lang) });
  const [filter, setFilter] = useState<"pending" | "all">("pending");
  const [ok, setOk] = useState("");
  const [err, setErr] = useState("");
  const run = async (fn: () => Promise<string>) => {
    setOk("");
    setErr("");
    try {
      setOk(await fn());
      await qc.invalidateQueries({ queryKey: ["translations", lang] });
    } catch (e) {
      setErr(e instanceof DOMException ? "The passkey prompt was closed." : reason(e));
    }
  };
  const download = () =>
    void run(async () => {
      const data = await exportTranslations(lang);
      const url = URL.createObjectURL(
        new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }),
      );
      const a = document.createElement("a");
      a.href = url;
      a.download = `${lang}.reviewed.json`;
      a.click();
      URL.revokeObjectURL(url);
      return "Exported. Apply it with scripts/apply_translation_reviews.py.";
    });
  const rows = (list.data ?? []).filter((e) => filter === "all" || e.status !== "reviewed");
  return (
    <Panel id="tr-h" title="Translation review">
      <div className="flex flex-wrap gap-4">
        <label>
          Language{" "}
          <select
            value={lang}
            onChange={(e) => setLang(e.target.value as Lang)}
            className="rounded border"
          >
            {LANGS.map(([c, n]) => (
              <option key={c} value={c}>
                {n}
              </option>
            ))}
          </select>
        </label>
        <label>
          Show{" "}
          <select
            value={filter}
            onChange={(e) => setFilter(e.target.value as "pending" | "all")}
            className="rounded border"
          >
            <option value="pending">Waiting for review</option>
            <option value="all">All</option>
          </select>
        </label>
        <button type="button" className={btn} onClick={download}>
          Export reviewed catalogue (maintainers)
        </button>
      </div>
      <Feedback ok={ok} err={err} />
      {list.isError && <p role="alert">{reason(list.error)}</p>}
      <ul className="space-y-3">
        {rows.map((e) => (
          <Entry key={e.entry} e={e} lang={lang} run={run} />
        ))}
      </ul>
    </Panel>
  );
}

function Entry({
  e,
  lang,
  run,
}: {
  e: TranslationEntry;
  lang: Lang;
  run: (fn: () => Promise<string>) => Promise<void>;
}) {
  const [text, setText] = useState("");
  const act = (c: Candidate, verdict: "approve" | "reject") =>
    void run(async () => {
      await reviewTranslation(lang, { entry: e.entry, text_sha: c.text_sha, verdict });
      return `${verdict === "approve" ? "Approved" : "Rejected"} ${e.entry}.`;
    });
  const suggest = () => {
    const first = e.candidates[0];
    if (!first) return;
    void run(async () => {
      await reviewTranslation(lang, {
        entry: e.entry,
        text_sha: first.text_sha,
        verdict: "suggest",
        text,
      });
      setText("");
      return `Suggestion saved for ${e.entry}; two other reviewers must approve it.`;
    });
  };
  return (
    <li className="rounded border p-2">
      <h3 className="font-semibold">
        {e.entry} · {e.status}
        {e.critical && " · critical (2 reviewers)"} · needs {e.needed}
      </h3>
      <ul>
        {e.candidates.map((c) => (
          <li key={c.text_sha} className="flex flex-wrap items-center gap-2">
            <span lang={lang} className="text-lg">
              {c.text}
            </span>
            <span className="text-sm">
              {c.suggested ? "suggested · " : ""}
              {c.approvals} approval(s){c.rejected ? " · rejected" : ""}
            </span>
            <button type="button" className={btnPrimary} onClick={() => act(c, "approve")}>
              Approve “{c.text}”
            </button>
            <button type="button" className={btn} onClick={() => act(c, "reject")}>
              Reject “{c.text}”
            </button>
          </li>
        ))}
      </ul>
      <label className="mt-2 block">
        Suggest a better text for {e.entry}
        <input
          lang={lang}
          value={text}
          onChange={(ev) => setText(ev.target.value)}
          className="w-full rounded border px-2 py-1"
        />
      </label>
      <button type="button" className={btn} disabled={!text} onClick={suggest}>
        Suggest
      </button>
    </li>
  );
}
