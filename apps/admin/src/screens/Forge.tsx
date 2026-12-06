import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { compileRecording, getRecordings, submitDraft, uploadRecording } from "../api";
import { Feedback, Panel, btn, btnPrimary, reason } from "./ui";

const input = "w-full rounded border px-2 py-1";

/** Recording (from scripts/forge_record.py, value-free) → compiled draft → edit → submit
 *  for review. Publishing happens on the Skills screen, by a different admin. */
export function Forge() {
  const qc = useQueryClient();
  const recs = useQuery({ queryKey: ["recordings"], queryFn: getRecordings });
  const [json, setJson] = useState("");
  const [recId, setRecId] = useState("");
  const [skillId, setSkillId] = useState("");
  const [title, setTitle] = useState("");
  const [yaml, setYaml] = useState("");
  const [ok, setOk] = useState("");
  const [err, setErr] = useState("");

  const run = async (fn: () => Promise<string>) => {
    setOk("");
    setErr("");
    try {
      setOk(await fn());
      await qc.invalidateQueries();
    } catch (e) {
      setErr(e instanceof SyntaxError ? "That isn't valid JSON." : reason(e));
    }
  };
  const upload = (e: FormEvent) => {
    e.preventDefault();
    void run(async () => {
      const r = await uploadRecording(JSON.parse(json));
      setRecId(r.id);
      setJson("");
      return `Recording uploaded (${r.steps} steps).`;
    });
  };
  const compile = (e: FormEvent) => {
    e.preventDefault();
    void run(async () => {
      setYaml((await compileRecording(recId, skillId, title)).yaml);
      return "Draft compiled. Resolve every TODO below, then submit it for review.";
    });
  };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    void run(async () => {
      const d = await submitDraft(yaml);
      setYaml("");
      return `Submitted ${d.id} v${d.version} for review by another admin.`;
    });
  };

  return (
    <div className="space-y-6">
      <Panel id="upload-h" title="1. Upload a recording">
        <p>
          Record with <code>python scripts/forge_record.py &lt;start URL&gt;</code>. Typed values
          are never captured; they become placeholders.
        </p>
        <form onSubmit={upload} className="space-y-2">
          <label htmlFor="rec-json" className="block">
            Recording JSON
          </label>
          <textarea
            id="rec-json"
            value={json}
            onChange={(e) => setJson(e.target.value)}
            rows={6}
            className={input}
            required
          />
          <button type="submit" className={btnPrimary}>
            Upload
          </button>
        </form>
      </Panel>

      <Panel id="compile-h" title="2. Compile a recording to a draft">
        <ul className="space-y-1">
          {recs.data?.map((r) => (
            <li key={r.id}>
              <label className="flex items-center gap-2">
                <input
                  type="radio"
                  name="recording"
                  checked={recId === r.id}
                  onChange={() => setRecId(r.id)}
                />
                {r.target_host} · {r.steps} steps · {r.status}
                {r.draft_skill_id ? ` · ${r.draft_skill_id}` : ""}
              </label>
            </li>
          ))}
        </ul>
        <form onSubmit={compile} className="grid gap-2 sm:grid-cols-2">
          <div>
            <label htmlFor="skill-id" className="block">
              Skill id (lowercase, underscores)
            </label>
            <input
              id="skill-id"
              value={skillId}
              onChange={(e) => setSkillId(e.target.value)}
              pattern="[a-z][a-z0-9_]{2,63}"
              required
              className={input}
            />
          </div>
          <div>
            <label htmlFor="skill-title" className="block">
              English title
            </label>
            <input
              id="skill-title"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              required
              className={input}
            />
          </div>
          <button type="submit" className={btn} disabled={!recId}>
            Compile
          </button>
        </form>
      </Panel>

      <Panel id="draft-h" title="3. Edit and submit the draft">
        <form onSubmit={submit} className="space-y-2">
          <label htmlFor="draft-yaml" className="block">
            Skill YAML (or paste any new version of a skill)
          </label>
          <textarea
            id="draft-yaml"
            value={yaml}
            onChange={(e) => setYaml(e.target.value)}
            rows={18}
            spellCheck={false}
            className={`${input} font-mono text-sm`}
            required
          />
          <button type="submit" className={btnPrimary}>
            Submit for review
          </button>
        </form>
      </Panel>
      <Feedback ok={ok} err={err} />
    </div>
  );
}
