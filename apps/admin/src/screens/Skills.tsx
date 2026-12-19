import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { approveSkill, getReview, getSkills, rejectSkill, retireSkill } from "../api";
import { Diff, Feedback, Panel, RiskSummary, btn, btnDanger, btnPrimary, reason } from "./ui";

function ReviewPanel({ id, version }: { id: string; version: number }) {
  const qc = useQueryClient();
  const r = useQuery({ queryKey: ["review", id, version], queryFn: () => getReview(id, version) });
  const [ok, setOk] = useState("");
  const [err, setErr] = useState("");
  const act = async (fn: () => Promise<{ status: string }>, what: string) => {
    setOk("");
    setErr("");
    try {
      const res = await fn();
      setOk(`${what}: ${id} v${version} is now ${res.status}.`);
      await qc.invalidateQueries();
    } catch (e) {
      setErr(reason(e));
    }
  };
  const d = r.data;
  return (
    <Panel id="review-h" title={`Review ${id} v${version}`}>
      {d && (
        <>
          <ul className="list-disc pl-6">
            <li>Status: {d.status}</li>
            {d.you_are_author && (
              <li className="font-semibold">
                You wrote this version. A different admin must approve it
                {d.solo_review_allowed
                  ? " (dev override is on: it will be logged as a warning)"
                  : ""}
                .
              </li>
            )}
            {d.has_todo && (
              <li className="font-semibold text-red-800">
                Still has TODO markers: can't be published.
              </li>
            )}
            {d.hosts_missing_from_acl.length > 0 && (
              <li className="font-semibold text-red-800">
                Hosts not in the egress allowlist: {d.hosts_missing_from_acl.join(", ")}
              </li>
            )}
          </ul>
          <RiskSummary risk={d.risk} />
          <h3 className="font-semibold">Changes since the previous version</h3>
          <Diff text={d.diff || "(first version)"} label={`Diff of ${id} version ${version}`} />
          <div className="flex flex-wrap gap-2">
            {d.status === "review" && (
              <>
                <button
                  type="button"
                  className={btnPrimary}
                  onClick={() => void act(() => approveSkill(id, version), "Approved and signed")}
                >
                  Approve, sign and publish
                </button>
                <button
                  type="button"
                  className={btn}
                  onClick={() => void act(() => rejectSkill(id, version), "Rejected")}
                >
                  Reject
                </button>
              </>
            )}
            {d.status !== "retired" && (
              <button
                type="button"
                className={btnDanger}
                onClick={() => void act(() => retireSkill(id, version), "Retired")}
              >
                Retire now
              </button>
            )}
          </div>
        </>
      )}
      <Feedback ok={ok} err={err} />
    </Panel>
  );
}

export function Skills() {
  const q = useQuery({ queryKey: ["skills"], queryFn: getSkills });
  const [sel, setSel] = useState<{ id: string; version: number } | null>(null);
  return (
    <div className="space-y-6">
      <Panel id="skills-h" title="Skills">
        <table className="w-full text-left">
          <caption className="sr-only">Every skill version, its status and signature</caption>
          <thead>
            <tr>
              <th scope="col">ID</th>
              <th scope="col">Version</th>
              <th scope="col">Status</th>
              <th scope="col">Signature</th>
              <th scope="col">
                <span className="sr-only">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {q.data?.map((s) => (
              <tr key={`${s.id}@${s.version}`}>
                <td>{s.id}</td>
                <td>{s.version}</td>
                <td>{s.status === "review" ? <strong>awaiting review</strong> : s.status}</td>
                <td className={s.signature_valid ? "text-green-900" : "font-bold text-red-800"}>
                  {s.signature_valid ? "valid" : s.status === "review" ? "unsigned" : "INVALID"}
                </td>
                <td>
                  <button
                    type="button"
                    className={btn}
                    aria-label={`Open ${s.id} version ${s.version}`}
                    onClick={() => setSel({ id: s.id, version: s.version })}
                  >
                    Open
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Panel>
      {sel && <ReviewPanel key={`${sel.id}@${sel.version}`} {...sel} />}
    </div>
  );
}
