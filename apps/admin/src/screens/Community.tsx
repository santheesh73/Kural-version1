import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import {
  CHECKLIST,
  getForgeMe,
  getHoursCsv,
  getSubmission,
  getSubmissions,
  reviewSubmission,
  signSubmission,
  submitSkill,
  withdrawSubmission,
  type ChecklistKey,
  type FixtureIn,
  type Risk,
  type Submission,
} from "../api";
import { Diff, Feedback, Panel, btn, btnDanger, btnPrimary, reason } from "./ui";

const input = "w-full rounded border px-2 py-1";
const STATUS: Record<string, string> = {
  pii_found: "Personal data found — fix the fixtures",
  testing: "Sandbox test running",
  test_failed: "Sandbox test failed",
  in_review: "Waiting for review",
  approved: "Approved — waiting for a maintainer to sign",
  changes_requested: "Changes requested",
  rejected: "Rejected",
  withdrawn: "Withdrawn",
  published: "Signed and published",
};
const label = (s: string) => STATUS[s] ?? s;

/** "name=value" lines → object (fake test values only; the sandbox never sees real ones). */
function pairs(text: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const line of text.split("\n")) {
    const i = line.indexOf("=");
    if (i > 0) out[line.slice(0, i).trim()] = line.slice(i + 1).trim();
  }
  return out;
}

/** Community submissions: contributors submit, a different reviewer approves against the
 *  checklist, and a maintainer who is neither signs after a passkey check. The API
 *  enforces every one of these rules; this screen only explains them. */
export function Community() {
  const me = useQuery({ queryKey: ["forge-me"], queryFn: getForgeMe });
  const subs = useQuery({
    queryKey: ["submissions"],
    queryFn: getSubmissions,
    enabled: !!me.data?.handle,
  });
  const [open, setOpen] = useState<string | null>(null);
  const roles = me.data?.roles ?? [];

  if (me.isLoading) return <p role="status">Loading…</p>;
  if (!me.data?.handle)
    return (
      <Panel id="join-h" title="Join the community">
        <p>
          You are not a Forge member yet. An admin adds members on the Members screen (contributors
          record and submit; reviewers check; maintainers sign).
        </p>
      </Panel>
    );
  return (
    <div className="space-y-6">
      <You />
      {roles.includes("contributor") && <Submit onDone={setOpen} />}
      <Panel id="subs-h" title="Submissions">
        {subs.data?.length ? (
          <table className="w-full text-left">
            <caption className="sr-only">Skill submissions</caption>
            <thead>
              <tr>
                <th scope="col">Skill</th>
                <th scope="col">Author</th>
                <th scope="col">Status</th>
                <th scope="col">
                  <span className="sr-only">Open</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {subs.data.map((r) => (
                <tr key={r.id}>
                  <td>
                    {r.skill_id} v{r.skill_version}
                    {r.needs_attention && (
                      <strong className="ml-2 text-red-800">needs attention</strong>
                    )}
                  </td>
                  <td>{r.you_are_author ? "you" : r.author}</td>
                  <td>{label(r.status)}</td>
                  <td>
                    <button type="button" className={btn} onClick={() => setOpen(r.id)}>
                      Open {r.skill_id} v{r.skill_version}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p>No submissions yet.</p>
        )}
      </Panel>
      {open && <Detail id={open} roles={roles} />}
    </div>
  );
}

function You() {
  const me = useQuery({ queryKey: ["forge-me"], queryFn: getForgeMe });
  const [err, setErr] = useState("");
  const rep = me.data?.reputation ?? {};
  const download = async () => {
    setErr("");
    try {
      const url = URL.createObjectURL(await getHoursCsv());
      const a = document.createElement("a");
      a.href = url;
      a.download = "kural-forge-hours.csv";
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      setErr(reason(e));
    }
  };
  return (
    <Panel id="you-h" title={`You: ${me.data?.handle ?? ""}`}>
      <p>Roles: {(me.data?.roles ?? []).join(", ")}</p>
      <dl className="grid grid-cols-2 gap-1 sm:grid-cols-5">
        {(
          [
            ["Submitted", rep.submitted],
            ["Accepted", rep.accepted],
            ["Reviews", rep.reviews],
            ["Reviews that matched the outcome", rep.review_agreement],
            ["Minutes confirmed by reviewers", rep.minutes_confirmed],
          ] as const
        ).map(([k, v]) => (
          <div key={k}>
            <dt className="text-sm">{k}</dt>
            <dd className="font-semibold">{v ?? "—"}</dd>
          </div>
        ))}
      </dl>
      <button type="button" className={btn} onClick={() => void download()}>
        Download my volunteer hours (CSV)
      </button>
      <Feedback ok="" err={err} />
    </Panel>
  );
}

function Submit({ onDone }: { onDone: (id: string) => void }) {
  const qc = useQueryClient();
  const [yaml, setYaml] = useState("");
  const [fixtures, setFixtures] = useState<FixtureIn[]>([]);
  const [path, setPath] = useState("/");
  const [method, setMethod] = useState<"GET" | "POST">("GET");
  const [html, setHtml] = useState("");
  const [slots, setSlots] = useState("");
  const [secrets, setSecrets] = useState("");
  const [note, setNote] = useState("");
  const [minutes, setMinutes] = useState("0");
  const [ok, setOk] = useState("");
  const [err, setErr] = useState("");

  const addPage = (e: FormEvent) => {
    e.preventDefault();
    setFixtures([...fixtures, { method, path, html }]);
    setOk(`Page ${method} ${path} added (${fixtures.length + 1} in total).`);
    setHtml("");
  };
  const send = async (e: FormEvent) => {
    e.preventDefault();
    setOk("");
    setErr("");
    try {
      const s = await submitSkill({
        yaml,
        fixtures,
        test_inputs: { slots: pairs(slots), secrets: pairs(secrets) },
        note,
        minutes: Number(minutes) || 0,
      });
      setOk(`Submitted ${s.skill_id} v${s.skill_version}: ${label(s.status)}.`);
      setYaml("");
      setFixtures([]);
      await qc.invalidateQueries({ queryKey: ["submissions"] });
      onDone(s.id);
    } catch (x) {
      setErr(reason(x));
    }
  };
  return (
    <Panel id="submit-h" title="Submit a skill">
      <p>
        Use made-up test data only. Every page and value is scanned for personal data, and the skill
        is test-run in a sealed sandbox on your pages before anyone reviews it.
      </p>
      <form onSubmit={addPage} className="space-y-2" aria-labelledby="pages-h">
        <h3 id="pages-h" className="font-semibold">
          Test pages ({fixtures.length} added)
        </h3>
        <ul>
          {fixtures.map((f, i) => (
            <li key={i}>
              {f.method} {f.path} ({f.html.length} characters){" "}
              <button
                type="button"
                className={btn}
                onClick={() => setFixtures(fixtures.filter((_, j) => j !== i))}
              >
                Remove {f.method} {f.path}
              </button>
            </li>
          ))}
        </ul>
        <div className="flex gap-2">
          <label className="flex-none">
            Method{" "}
            <select
              value={method}
              onChange={(e) => setMethod(e.target.value as "GET" | "POST")}
              className="rounded border"
            >
              <option>GET</option>
              <option>POST</option>
            </select>
          </label>
          <label className="flex-1">
            Path on the site
            <input value={path} onChange={(e) => setPath(e.target.value)} className={input} />
          </label>
        </div>
        <label className="block">
          Page HTML (sanitised fixture)
          <textarea
            value={html}
            onChange={(e) => setHtml(e.target.value)}
            rows={4}
            className={input}
          />
        </label>
        <button type="submit" className={btn} disabled={!html || !path.startsWith("/")}>
          Add page
        </button>
      </form>
      <form onSubmit={(e) => void send(e)} className="space-y-2">
        <label className="block">
          Skill YAML
          <textarea
            value={yaml}
            onChange={(e) => setYaml(e.target.value)}
            rows={10}
            className={`${input} font-mono`}
          />
        </label>
        <label className="block">
          Test slot values, one name=value per line (fake values)
          <textarea
            value={slots}
            onChange={(e) => setSlots(e.target.value)}
            rows={3}
            className={input}
          />
        </label>
        <label className="block">
          Test secrets for secret steps, one step=value per line (fake values)
          <textarea
            value={secrets}
            onChange={(e) => setSecrets(e.target.value)}
            rows={2}
            className={input}
          />
        </label>
        <label className="block">
          Note for reviewers
          <input value={note} onChange={(e) => setNote(e.target.value)} className={input} />
        </label>
        <label className="block">
          Minutes you spent (a reviewer confirms them for your certificate)
          <input
            type="number"
            min={0}
            max={1200}
            value={minutes}
            onChange={(e) => setMinutes(e.target.value)}
            className={input}
          />
        </label>
        <button type="submit" className={btnPrimary} disabled={!yaml || !fixtures.length}>
          Submit for review
        </button>
      </form>
      <Feedback ok={ok} err={err} />
    </Panel>
  );
}

function RiskList({ risk }: { risk: Risk }) {
  const rows: [string, string[] | undefined][] = [
    ["New hosts (a maintainer must approve each)", risk.hosts_added],
    ["Hosts removed", risk.hosts_removed],
    ["Helper approval dropped from", risk.helper_dropped],
    ["Secret steps added", risk.secret_steps_added],
    ["Secret steps removed", risk.secret_steps_removed],
    ["Spoken text extracts to check (new or changed pattern)", risk.text_extracts_to_check],
    ["Personal slots spoken in full", risk.pii_spoken_in_full],
    ["Write steps new or changed", risk.write_steps?.map((w) => Object.values(w).join(" "))],
  ];
  const shown = rows.flatMap(([k, v]): [string, string[]][] => (v?.length ? [[k, v]] : []));
  return (
    <div>
      <h3 className="font-semibold">
        Risk summary{risk.needs_attention ? " — needs attention" : ""}
        {risk.first_version ? " (first version of this skill)" : ""}
      </h3>
      {shown.length ? (
        <ul className="list-disc pl-6">
          {shown.map(([k, v]) => (
            <li key={k}>
              <strong>{k}:</strong> {v.join(", ")}
            </li>
          ))}
        </ul>
      ) : (
        <p>No risky changes.</p>
      )}
    </div>
  );
}

function Detail({ id, roles }: { id: string; roles: string[] }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["submission", id], queryFn: () => getSubmission(id) });
  const [ok, setOk] = useState("");
  const [err, setErr] = useState("");
  const run = async (fn: () => Promise<string>) => {
    setOk("");
    setErr("");
    try {
      setOk(await fn());
      await qc.invalidateQueries();
    } catch (e) {
      setErr(
        e instanceof DOMException ? "The passkey prompt was closed; nothing was done." : reason(e),
      );
    }
  };
  if (!q.data) return <p role="status">Loading submission…</p>;
  const s: Submission = q.data;
  const t = s.test_report;
  return (
    <Panel id="detail-h" title={`${s.skill_id} v${s.skill_version} by ${s.author ?? "?"}`}>
      <p>
        Status: <strong>{label(s.status)}</strong>
        {s.note && <> · Note: {s.note}</>}
      </p>
      {s.pii_findings.length > 0 && (
        <div role="note">
          <h3 className="font-semibold text-red-800">Possible personal data (blocks review)</h3>
          <ul className="list-disc pl-6">
            {s.pii_findings.map((f, i) => (
              <li key={i}>
                {f.kind} in {f.where} (ending {f.last4})
              </li>
            ))}
          </ul>
        </div>
      )}
      <RiskList risk={s.risk} />
      <div>
        <h3 className="font-semibold">Sandbox test</h3>
        {!t ? (
          <p>Not run yet.</p>
        ) : t.error ? (
          <p>Failed to run: {t.error}</p>
        ) : (
          <ul className="list-disc pl-6">
            <li>
              Result: {t.passed ? "passed" : "failed"} ({t.control?.outcome}
              {t.control?.reason ? `, ${t.control.reason} at ${t.control.step}` : ""})
            </li>
            {t.control && Object.keys(t.control.extracted).length > 0 && (
              <li>
                Read from the pages:{" "}
                {Object.entries(t.control.extracted)
                  .map(([k, v]) => `${k} = ${v}`)
                  .join("; ")}
              </li>
            )}
            {t.control?.blocked_hosts.length ? (
              <li>
                <strong>Tried to reach other hosts (blocked):</strong>{" "}
                {t.control.blocked_hosts.join(", ")}
              </li>
            ) : null}
            {t.stops_before_writes && (
              <li>
                Write step: stopped without a token, as it must; target{" "}
                {t.control?.write_target_found ? "found" : "not found"}
              </li>
            )}
            <li>
              Survived page changes: {t.drift_survived ?? 0} of {t.drift_total ?? 0}
            </li>
          </ul>
        )}
      </div>
      <p>
        Test pages: {s.fixtures.map((f) => `${f.method} ${f.path}`).join(", ") || "none"} · test
        values for: {[...s.test_inputs.slots, ...s.test_inputs.secret_steps].join(", ") || "none"}
      </p>
      <Diff text={s.diff} label={`Changes in ${s.skill_id} v${s.skill_version}`} />
      {s.reviews.length > 0 && (
        <div>
          <h3 className="font-semibold">Reviews</h3>
          <ul className="list-disc pl-6">
            {s.reviews.map((r, i) => (
              <li key={i}>
                {r.reviewer}: {r.verdict}
                {r.minutes_confirmed !== null && ` (confirmed ${r.minutes_confirmed} min)`}
                {r.note && ` — ${r.note}`}
              </li>
            ))}
          </ul>
        </div>
      )}
      {s.you_are_author &&
        ["testing", "in_review", "pii_found", "test_failed", "changes_requested"].includes(
          s.status,
        ) && (
          <button
            type="button"
            className={btnDanger}
            onClick={() => void run(async () => (await withdrawSubmission(s.id), "Withdrawn."))}
          >
            Withdraw this submission
          </button>
        )}
      {roles.includes("reviewer") && !s.you_are_author && s.status === "in_review" && (
        <ReviewForm s={s} run={run} />
      )}
      {roles.includes("maintainer") && !s.you_are_author && s.status === "approved" && (
        <SignForm s={s} run={run} />
      )}
      {s.you_are_author && (
        <p>You wrote this, so a different member must review it and a maintainer must sign it.</p>
      )}
      <Feedback ok={ok} err={err} />
    </Panel>
  );
}

type Run = (fn: () => Promise<string>) => Promise<void>;

function ReviewForm({ s, run }: { s: Submission; run: Run }) {
  const keys = Object.keys(CHECKLIST) as ChecklistKey[];
  const [checks, setChecks] = useState<Record<ChecklistKey, boolean>>(
    Object.fromEntries(keys.map((k) => [k, false])) as Record<ChecklistKey, boolean>,
  );
  const [verdict, setVerdict] = useState<"approve" | "changes" | "reject">("approve");
  const [minutes, setMinutes] = useState(String(s.minutes_claimed));
  const [note, setNote] = useState("");
  const all = keys.every((k) => checks[k]);
  const send = (e: FormEvent) => {
    e.preventDefault();
    void run(async () => {
      const r = await reviewSubmission(s.id, {
        verdict,
        checklist: checks,
        minutes_confirmed: Number(minutes),
        note,
      });
      return `Review saved: ${label(r.status)}.`;
    });
  };
  return (
    <form onSubmit={send} className="space-y-2">
      <fieldset>
        <legend className="font-semibold">Review checklist (all needed to approve)</legend>
        {keys.map((k) => (
          <label key={k} className="block">
            <input
              type="checkbox"
              checked={checks[k]}
              onChange={(e) => setChecks({ ...checks, [k]: e.target.checked })}
            />{" "}
            {CHECKLIST[k]}
          </label>
        ))}
      </fieldset>
      <fieldset>
        <legend className="font-semibold">Verdict</legend>
        {(
          [
            ["approve", "Approve"],
            ["changes", "Ask for changes"],
            ["reject", "Reject"],
          ] as const
        ).map(([v, l]) => (
          <label key={v} className="mr-4">
            <input
              type="radio"
              name="verdict"
              checked={verdict === v}
              onChange={() => setVerdict(v)}
            />{" "}
            {l}
          </label>
        ))}
      </fieldset>
      <label className="block">
        Minutes of work you confirm (claimed {s.minutes_claimed})
        <input
          type="number"
          min={0}
          max={1200}
          value={minutes}
          onChange={(e) => setMinutes(e.target.value)}
          className={input}
        />
      </label>
      <label className="block">
        Note
        <input value={note} onChange={(e) => setNote(e.target.value)} className={input} />
      </label>
      <button
        type="submit"
        className={btnPrimary}
        disabled={verdict === "approve" && !all}
        aria-describedby={verdict === "approve" && !all ? "check-hint" : undefined}
      >
        Save review
      </button>
      {verdict === "approve" && !all && (
        <p id="check-hint">Tick every checklist item to approve.</p>
      )}
    </form>
  );
}

function SignForm({ s, run }: { s: Submission; run: Run }) {
  const added = s.risk.hosts_added ?? [];
  const [hosts, setHosts] = useState<string[]>([]);
  const ready = added.every((h) => hosts.includes(h));
  const send = (e: FormEvent) => {
    e.preventDefault();
    void run(async () => {
      const r = await signSubmission(s.id, hosts);
      return `${r.skill_id} v${r.skill_version}: ${label(r.status)}.`;
    });
  };
  return (
    <form onSubmit={send} className="space-y-2">
      <h3 className="font-semibold">Sign and publish</h3>
      {added.length > 0 && (
        <fieldset>
          <legend>Approve each new host by name (official sites only)</legend>
          {added.map((h) => (
            <label key={h} className="block">
              <input
                type="checkbox"
                checked={hosts.includes(h)}
                onChange={(e) =>
                  setHosts(e.target.checked ? [...hosts, h] : hosts.filter((x) => x !== h))
                }
              />{" "}
              {h}
            </label>
          ))}
        </fieldset>
      )}
      <p>Signing asks for your passkey again.</p>
      <button type="submit" className={btnPrimary} disabled={!ready}>
        Confirm with passkey and sign
      </button>
    </form>
  );
}
