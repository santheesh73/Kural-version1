import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { getExploreDraft, getExploreRuns } from "../api";
import { Feedback, Panel, btn, reason } from "./ui";

/** Read-only explore runs (no user shown: only the site, the pages read and the facts with
 *  ids masked). A run that found something can become a skill draft — finish it and
 *  submit it in Community, where the usual review and signing apply. */
export function Explore() {
  const list = useQuery({ queryKey: ["explore"], queryFn: getExploreRuns });
  const [draft, setDraft] = useState<{ id: string; yaml: string } | null>(null);
  const [err, setErr] = useState("");
  const makeDraft = async (id: string) => {
    setErr("");
    try {
      setDraft({ id, yaml: (await getExploreDraft(id)).yaml });
    } catch (e) {
      setErr(reason(e));
    }
  };
  return (
    <div className="space-y-6">
      <Panel id="explore-h" title="Explore runs">
        {list.isError ? (
          <p role="alert">{reason(list.error)}</p>
        ) : list.data?.length ? (
          <ul className="space-y-2">
            {list.data.map((r) => (
              <li key={r.id} className="rounded border p-2">
                <strong>{r.origin}</strong> · {r.status} · {r.steps.length} page(s)
                {r.refused > 0 && ` · ${r.refused} request(s) refused`}
                {r.report_id && " · accessibility report"}
                <ol aria-label="Pages read" className="list-decimal pl-6">
                  {r.steps.map((s, i) => (
                    <li key={i}>
                      {s.path}
                      {s.via && ` (via "${s.via}")`}
                    </li>
                  ))}
                </ol>
                {r.facts.length > 0 && (
                  <p>Read: {r.facts.map((f) => `${f.name} ${f.value}`).join(", ")}</p>
                )}
                {r.status === "found" && (
                  <button type="button" className={btn} onClick={() => void makeDraft(r.id)}>
                    Make a skill draft
                  </button>
                )}
              </li>
            ))}
          </ul>
        ) : (
          <p>No explore runs yet.</p>
        )}
        <Feedback ok="" err={err} />
      </Panel>
      {draft && (
        <Panel id="draft-h" title="Skill draft">
          <p>Finish every TODO, add fixtures, then submit it in Community.</p>
          <label className="block">
            <span className="block font-semibold">Draft YAML</span>
            <textarea
              readOnly
              value={draft.yaml}
              rows={18}
              className="w-full rounded border p-2 font-mono text-sm"
            />
          </label>
        </Panel>
      )}
    </div>
  );
}
