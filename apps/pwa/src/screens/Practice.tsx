import { useNavigate } from "react-router-dom";
import { startRun } from "../lib/api";
import { t } from "../lib/i18n";
import { useSettings } from "../lib/settings";

export function Practice() {
  const { prefs } = useSettings();
  const nav = useNavigate();
  async function go(u: string) {
    const r = await startRun(u, prefs.lang);
    if (r.run_id) nav(`/run/${r.run_id}`);
  }
  return (
    <section aria-labelledby="practice-title" className="space-y-6">
      <h1 id="practice-title" className="text-3xl font-black">
        {t("practice", prefs.lang)}
      </h1>
      <p className="text-xl">{t("practiceIntro", prefs.lang)}</p>
      <div className="grid gap-4">
        <button type="button" className="btn btn-primary" onClick={() => go(t("tryBill", "en"))}>
          {t("tryBill", prefs.lang)}
        </button>
        <button type="button" className="btn btn-primary" onClick={() => go(t("tryRequest", "en"))}>
          {t("tryRequest", prefs.lang)}
        </button>
      </div>
    </section>
  );
}
