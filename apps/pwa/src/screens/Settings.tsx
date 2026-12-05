import { t } from "../lib/i18n";
import { useSettings } from "../lib/settings";

export function Settings() {
  const { prefs, setPrefs } = useSettings();
  return (
    <section aria-labelledby="settings-title" className="space-y-6">
      <h1 id="settings-title" className="text-3xl font-black">
        {t("settings", prefs.lang)}
      </h1>
      <fieldset className="space-y-2">
        <legend className="text-2xl">{t("language", prefs.lang)}</legend>
        {(["ta", "en"] as const).map((l) => (
          <label key={l} className="flex min-h-12 items-center gap-3 text-xl">
            <input
              type="radio"
              name="lang"
              className="h-8 w-8"
              checked={prefs.lang === l}
              onChange={() => setPrefs({ ...prefs, lang: l })}
            />
            {l === "ta" ? "தமிழ்" : "English"}
          </label>
        ))}
      </fieldset>
      <label className="block space-y-2 text-xl">
        <span>
          {t("speechRate", prefs.lang)}: {prefs.rate.toFixed(1)}
        </span>
        <input
          type="range"
          min={0.5}
          max={1.5}
          step={0.1}
          value={prefs.rate}
          onChange={(e) => setPrefs({ ...prefs, rate: Number(e.target.value) })}
          className="h-12 w-full"
        />
      </label>
      <label className="flex min-h-12 items-center gap-3 text-xl">
        <input
          type="checkbox"
          className="h-8 w-8"
          checked={prefs.digitByDigit}
          onChange={(e) => setPrefs({ ...prefs, digitByDigit: e.target.checked })}
        />
        {t("digitByDigit", prefs.lang)}
      </label>
    </section>
  );
}
