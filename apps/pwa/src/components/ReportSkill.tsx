import { useEffect, useState } from "react";
import { reportSkill, runStatus } from "../lib/api";
import { t, type Key } from "../lib/i18n";
import { useSettings } from "../lib/settings";

const REASONS = [
  ["wrong_answer", "reportWrong"],
  ["unsafe", "reportUnsafe"],
  ["broken", "reportBroken"],
  ["other", "reportOther"],
] as const;
type Reason = (typeof REASONS)[number][0];

/** "Report a problem with this task" under a finished run. Only a fixed reason is sent
 *  (no free text, so no personal data); maintainers see it on the Reports screen and can
 *  pull the skill at once. */
export function ReportSkill({ runId }: { runId: string }) {
  const { prefs } = useSettings();
  const lang = prefs.lang;
  const [skill, setSkill] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const [why, setWhy] = useState<Reason>("wrong_answer");
  const [outcome, setOutcome] = useState<Key | null>(null);

  useEffect(() => {
    let live = true;
    runStatus(runId)
      .then((r) => {
        if (live && typeof r.skill_id === "string") setSkill(r.skill_id);
      })
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [runId]);

  // Ids starting with "_" are Kural's own flows (explore mode), not a community skill.
  if (!skill || skill.startsWith("_")) return null;
  if (outcome)
    return (
      <p role="status" className="text-xl">
        {t(outcome, lang)}
      </p>
    );
  if (!open)
    return (
      <button type="button" className="btn btn-secondary" onClick={() => setOpen(true)}>
        {t("reportProblem", lang)}
      </button>
    );
  return (
    <form
      className="space-y-3 rounded-2xl border-2 border-white/50 p-4"
      onSubmit={(e) => {
        e.preventDefault();
        reportSkill(skill, why)
          .then(() => setOutcome("reportSent"))
          .catch(() => setOutcome("reportFailed"));
      }}
    >
      <fieldset className="space-y-2">
        <legend className="text-xl font-bold">{t("reportWhy", lang)}</legend>
        {REASONS.map(([v, k]) => (
          <label key={v} className="flex items-center gap-3 text-xl">
            <input
              type="radio"
              name="report-why"
              className="h-6 w-6"
              checked={why === v}
              onChange={() => setWhy(v)}
            />
            {t(k, lang)}
          </label>
        ))}
      </fieldset>
      <button type="submit" className="btn btn-primary">
        {t("reportSend", lang)}
      </button>
    </form>
  );
}
