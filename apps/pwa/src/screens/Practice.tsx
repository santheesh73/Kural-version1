import { useNavigate } from "react-router-dom";
import { t } from "../lib/i18n";
import { useSettings } from "../lib/settings";

export function Practice() {
  const { prefs } = useSettings();
  const nav = useNavigate();
  // The request goes through Home, so Kural's follow-up questions are answered there.
  const go = (u: string) => nav("/", { state: { utterance: u } });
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
