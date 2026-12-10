import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { getReports, pullSkill, resolveReport } from "../api";
import { Feedback, Panel, btn, btnDanger, reason } from "./ui";

const REASONS: Record<string, string> = {
  wrong_answer: "Said something wrong",
  unsafe: "Did something unsafe",
  broken: "Doesn't work",
  other: "Other",
};
const PULL: [string, string][] = [
  ["unsafe", "Unsafe"],
  ["wrong_answers", "Wrong answers"],
  ["site_changed", "The site changed"],
  ["terms_changed", "The site's terms changed"],
  ["other", "Other"],
];

/** Users' reports, and the maintainers' emergency pull (retires every published version
 *  at once and regenerates nothing on its own: the proxy ACL drops the host on the next
 *  `make gen-acl`). Both are audited. */
export function Reports() {
  const qc = useQueryClient();
  const list = useQuery({ queryKey: ["reports"], queryFn: getReports });
  const [skill, setSkill] = useState("");
  const [why, setWhy] = useState("unsafe");
  const [ok, setOk] = useState("");
  const [err, setErr] = useState("");
  const run = async (fn: () => Promise<string>) => {
    setOk("");
    setErr("");
    try {
      setOk(await fn());
      await qc.invalidateQueries({ queryKey: ["reports"] });
    } catch (e) {
      setErr(e instanceof DOMException ? "The passkey prompt was closed." : reason(e));
    }
  };
  const pull = (e: FormEvent) => {
    e.preventDefault();
    void run(async () => {
      const r = await pullSkill(skill.trim(), why);
      return `Pulled ${skill}: ${r.retired_versions} version(s) retired.`;
    });
  };
  return (
    <div className="space-y-6">
      <Panel id="reports-h" title="Reports from users">
        {list.isError ? (
          <p role="alert">{reason(list.error)}</p>
        ) : list.data?.length ? (
          <ul className="space-y-2">
            {list.data.map((r) => (
              <li key={r.id} className="rounded border p-2">
                <strong>{r.skill_id}</strong>
                {r.skill_version !== null && ` v${r.skill_version}`}:{" "}
                {REASONS[r.reason] ?? r.reason} · {r.status}
                {r.resolution && ` (${r.resolution})`}
                {r.status === "open" && (
                  <span className="ml-2 space-x-2">
                    <button
                      type="button"
                      className={btn}
                      onClick={() =>
                        void run(async () => (await resolveReport(r.id, "fixed"), "Marked fixed."))
                      }
                    >
                      Mark fixed
                    </button>
                    <button
                      type="button"
                      className={btn}
                      onClick={() =>
                        void run(async () => (await resolveReport(r.id, "dismissed"), "Dismissed."))
                      }
                    >
                      Dismiss
                    </button>
                  </span>
                )}
              </li>
            ))}
          </ul>
        ) : (
          <p>No reports.</p>
        )}
      </Panel>
      <Panel id="pull-h" title="Pull a skill now">
        <form onSubmit={pull} className="space-y-2">
          <label className="block">
            Skill id
            <input
              value={skill}
              onChange={(e) => setSkill(e.target.value)}
              className="w-full rounded border px-2 py-1"
            />
          </label>
          <label className="block">
            Reason{" "}
            <select value={why} onChange={(e) => setWhy(e.target.value)} className="rounded border">
              {PULL.map(([v, l]) => (
                <option key={v} value={v}>
                  {l}
                </option>
              ))}
            </select>
          </label>
          <button type="submit" className={btnDanger} disabled={!skill}>
            Pull every published version
          </button>
        </form>
        <Feedback ok={ok} err={err} />
      </Panel>
    </div>
  );
}
