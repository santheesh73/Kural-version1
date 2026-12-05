import { t } from "../lib/i18n";
import { useSettings } from "../lib/settings";

/** Shown instead of everything else while offline; switches back by itself. */
export function Offline() {
  const { prefs } = useSettings();
  return (
    <section aria-labelledby="offline-title" role="alert" className="space-y-6">
      <h1 id="offline-title" className="text-4xl font-black">
        {t("offlineTitle", prefs.lang)}
      </h1>
      <p className="text-2xl">{t("offlineBody", prefs.lang)}</p>
    </section>
  );
}
