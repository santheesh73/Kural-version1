import { useQuery } from "@tanstack/react-query";
import { getAudit, getRepairQueue, getSkills } from "./api";

function AuditWidget() {
  const q = useQuery({ queryKey: ["audit"], queryFn: getAudit });
  const label = !q.data
    ? "Checking audit chain…"
    : q.data.ok
      ? `Audit chain verified (${q.data.events ?? 0} events)`
      : `AUDIT CHAIN BROKEN: ${q.data.error ?? "unknown"}`;
  return (
    <section aria-labelledby="audit-h" className="rounded-lg border bg-white p-4">
      <h2 id="audit-h" className="text-lg font-semibold">
        Audit chain
      </h2>
      <p role="status" aria-live="polite" className={q.data?.ok === false ? "text-red-700" : ""}>
        {label}
      </p>
    </section>
  );
}

function SkillsTable() {
  const q = useQuery({ queryKey: ["skills"], queryFn: getSkills });
  return (
    <section aria-labelledby="skills-h" className="rounded-lg border bg-white p-4">
      <h2 id="skills-h" className="text-lg font-semibold">
        Skills
      </h2>
      <table className="w-full text-left">
        <caption className="sr-only">Published and draft skills</caption>
        <thead>
          <tr>
            <th scope="col">ID</th>
            <th scope="col">Version</th>
            <th scope="col">Status</th>
            <th scope="col">Signature</th>
          </tr>
        </thead>
        <tbody>
          {q.data?.map((s) => (
            <tr key={`${s.id}@${s.version}`}>
              <td>{s.id}</td>
              <td>{s.version}</td>
              <td>{s.status}</td>
              <td className={s.signature_valid ? "text-green-800" : "font-bold text-red-700"}>
                {s.signature_valid ? "valid" : "INVALID"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

function RepairQueue() {
  const q = useQuery({ queryKey: ["repair"], queryFn: getRepairQueue });
  return (
    <section aria-labelledby="repair-h" className="rounded-lg border bg-white p-4">
      <h2 id="repair-h" className="text-lg font-semibold">
        Repair review queue
      </h2>
      {q.data?.length === 0 && <p>No items awaiting review.</p>}
      <ul className="space-y-2">
        {q.data?.map((r) => (
          <li key={r.id} className="rounded border p-2">
            <strong>
              {r.skill_id} v{r.skill_version}
            </strong>{" "}
            — step <code>{r.step_id}</code>: {r.reason} ({r.status})
          </li>
        ))}
      </ul>
      {/* TODO: Repair LLM proposals + human approve -> re-sign -> publish (never automatic). */}
    </section>
  );
}

export function App() {
  return (
    <main className="mx-auto max-w-5xl space-y-6 p-6">
      <h1 className="text-2xl font-bold">Kural Skill Forge</h1>
      <AuditWidget />
      <SkillsTable />
      <RepairQueue />
    </main>
  );
}
