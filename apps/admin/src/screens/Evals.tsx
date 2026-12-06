import { useQuery } from "@tanstack/react-query";
import { getEvals } from "../api";
import { Panel } from "./ui";

/** Eval dashboard: results written by `make eval` (phase 11) into eval_runs. */
export function Evals() {
  const q = useQuery({ queryKey: ["evals"], queryFn: getEvals });
  return (
    <Panel id="evals-h" title="Evals">
      {q.data?.length === 0 && (
        <p>
          No eval runs yet. Run <code>make eval</code>.
        </p>
      )}
      {!!q.data?.length && (
        <table className="w-full text-left">
          <caption className="sr-only">Most recent eval runs first</caption>
          <thead>
            <tr>
              <th scope="col">When</th>
              <th scope="col">Suite</th>
              <th scope="col">Result</th>
              <th scope="col">Commit</th>
              <th scope="col">Metrics</th>
            </tr>
          </thead>
          <tbody>
            {q.data.map((e) => (
              <tr key={e.id}>
                <td>{new Date(e.created_at).toLocaleString()}</td>
                <td>{e.suite}</td>
                <td className={e.passed ? "text-green-900" : "font-bold text-red-800"}>
                  {e.passed ? "passed" : "FAILED"}
                </td>
                <td>
                  <code>{e.git_sha?.slice(0, 8) ?? "—"}</code>
                </td>
                <td>
                  <code className="text-sm">{JSON.stringify(e.metrics)}</code>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Panel>
  );
}
