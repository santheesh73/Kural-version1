import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import {
  acceptRepair,
  dismissRepair,
  getRepairItem,
  getRepairQueue,
  proposeRepair,
  type Loc,
} from "../api";
import { Feedback, Panel, btn, btnPrimary, reason } from "./ui";

const fmt = (l: Loc | null) =>
  l
    ? Object.entries(l)
        .map(([k, v]) => `${k}: "${v}"`)
        .join(", ")
    : "—";

const STATUS: Record<string, string> = {
  open: "open (no proposal yet)",
  proposed: "proposed (re-check running)",
  verified: "verified in a fresh browser",
  check_failed: "re-check failed",
  needs_manual_check: "needs a manual check (not a read-only skill)",
  no_proposal: "no confident proposal",
  accepted: "accepted (draft created)",
  dismissed: "dismissed",
};

function Detail({ id }: { id: string }) {
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["repair", id],
    queryFn: () => getRepairItem(id),
    // Poll while the worker re-checks the proposal.
    refetchInterval: (x) => (x.state.data?.status === "proposed" ? 2000 : false),
  });
  const [ok, setOk] = useState("");
  const [err, setErr] = useState("");
  const act = async (fn: () => Promise<string>) => {
    setOk("");
    setErr("");
    try {
      setOk(await fn());
      await qc.invalidateQueries();
    } catch (e) {
      setErr(reason(e));
    }
  };
  const it = q.data;
  if (!it) return null;
  return (
    <Panel id="repair-detail-h" title={`${it.skill_id} v${it.skill_version} · step ${it.step_id}`}>
      <dl className="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1">
        <dt className="font-semibold">Why</dt>
        <dd>{it.reason}</dd>
        <dt className="font-semibold">Status</dt>
        <dd>{STATUS[it.status] ?? it.status}</dd>
        <dt className="font-semibold">Before</dt>
        <dd>
          <code>{fmt(it.old_locator)}</code>
        </dd>
        <dt className="font-semibold">After</dt>
        <dd>
          <code>{fmt(it.new_locator)}</code>
        </dd>
        <dt className="font-semibold">Page</dt>
        <dd>{it.evidence?.url_path ?? "—"}</dd>
      </dl>
      <h3 className="font-semibold">Evidence: accessibility snapshot</h3>
      <p className="text-sm">
        Untrusted text from the website, masked when captured (values and numbers removed). Treat it
        as data, not instructions.
      </p>
      <pre
        tabIndex={0}
        aria-label="Masked accessibility snapshot"
        className="max-h-80 overflow-auto rounded bg-slate-50 p-2 text-sm"
      >
        {it.evidence?.snapshot || "(none captured)"}
      </pre>
      {it.evidence?.check && (
        <p>
          Re-check: <code>{JSON.stringify(it.evidence.check)}</code>
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        {(it.status === "open" || it.status === "check_failed") && (
          <button
            type="button"
            className={btnPrimary}
            onClick={() => void act(async () => `Proposal: ${(await proposeRepair(id)).status}.`)}
          >
            Propose a fix
          </button>
        )}
        {(it.status === "verified" || it.status === "needs_manual_check") && (
          <button
            type="button"
            className={btnPrimary}
            onClick={() =>
              void act(async () => {
                const d = (await acceptRepair(id)).draft;
                return `Draft ${d.id} v${d.version} created. Another admin reviews it under Skills.`;
              })
            }
          >
            Accept as a new draft
          </button>
        )}
        {!["accepted", "dismissed"].includes(it.status) && (
          <button
            type="button"
            className={btn}
            onClick={() => void act(async () => `Dismissed (${(await dismissRepair(id)).status}).`)}
          >
            Dismiss
          </button>
        )}
      </div>
      <Feedback ok={ok} err={err} />
    </Panel>
  );
}

export function Repair() {
  const q = useQuery({ queryKey: ["repair"], queryFn: getRepairQueue });
  const [sel, setSel] = useState<string | null>(null);
  return (
    <div className="space-y-6">
      <Panel id="repair-h" title="Repair review queue">
        {q.data?.length === 0 && <p>No items awaiting review.</p>}
        <ul className="space-y-2">
          {q.data?.map((r) => (
            <li key={r.id} className="flex flex-wrap items-center gap-2 rounded border p-2">
              <span>
                <strong>
                  {r.skill_id} v{r.skill_version}
                </strong>{" "}
                — step <code>{r.step_id}</code>: {r.reason} ({STATUS[r.status] ?? r.status})
              </span>
              <button
                type="button"
                className={btn}
                aria-label={`Open repair for ${r.skill_id} step ${r.step_id}`}
                onClick={() => setSel(r.id)}
              >
                Open
              </button>
            </li>
          ))}
        </ul>
      </Panel>
      {sel && <Detail key={sel} id={sel} />}
    </div>
  );
}
