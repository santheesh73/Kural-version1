import { useQuery } from "@tanstack/react-query";
import { getHealth } from "../api";
import { Panel } from "./ui";

/** Fixture/skill health: does each published skill still load (signature, schema, ACL),
 *  how did the last 7 days of runs end, and how many drifts wait for repair. */
export function HealthScreen() {
  const q = useQuery({ queryKey: ["health"], queryFn: getHealth });
  return (
    <Panel id="health-h" title="Skill health">
      <table className="w-full text-left">
        <caption className="sr-only">Published skills: load check and the last 7 days</caption>
        <thead>
          <tr>
            <th scope="col">Skill</th>
            <th scope="col">Loads</th>
            <th scope="col">Runs (7 days)</th>
            <th scope="col">Succeeded</th>
            <th scope="col">Failed or blocked</th>
            <th scope="col">Open drifts</th>
          </tr>
        </thead>
        <tbody>
          {q.data?.map((h) => (
            <tr key={`${h.id}@${h.version}`}>
              <td>
                {h.id} v{h.version}
              </td>
              <td className={h.loads ? "text-green-900" : "font-bold text-red-800"}>
                {h.loads ? "yes" : `NO${h.hosts_missing_from_acl.length ? " (ACL)" : ""}`}
              </td>
              <td>{h.runs_7d}</td>
              <td>{h.succeeded_7d}</td>
              <td className={h.failed_7d ? "font-semibold" : ""}>{h.failed_7d}</td>
              <td className={h.open_drifts ? "font-semibold text-red-800" : ""}>{h.open_drifts}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Panel>
  );
}
