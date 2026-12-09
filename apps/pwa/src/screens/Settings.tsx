import { t } from "../lib/i18n";
import { useSettings, type Dialect } from "../lib/settings";
import type { Key } from "../lib/i18n";

const DIALECTS: [Dialect, Key][] = [
  ["", "dialectNone"],
  ["chennai", "dialectChennai"],
  ["kongu", "dialectKongu"],
  ["madurai", "dialectMadurai"],
  ["nellai", "dialectNellai"],
];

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
        {/* Malayalam, Telugu and Kannada are shown but can't be chosen until a native
            speaker has reviewed every confirmation and read-back (docs/languages.md). */}
        {(
          [
            ["ml", "മലയാളം"],
            ["te", "తెలుగు"],
            ["kn", "ಕನ್ನಡ"],
          ] as const
        ).map(([code, native]) => (
          <label key={code} className="flex min-h-12 items-center gap-3 text-xl opacity-70">
            <input
              type="radio"
              name="lang"
              className="h-8 w-8"
              disabled
              aria-describedby={`soon-${code}`}
            />
            <span lang={code}>{native}</span>
            <span id={`soon-${code}`} className="text-lg">
              ({t("comingSoon", prefs.lang)})
            </span>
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
      <label className="block space-y-2 text-xl">
        <span>{t("dialect", prefs.lang)}</span>
        <select
          value={prefs.dialect}
          onChange={(e) => setPrefs({ ...prefs, dialect: e.target.value as Dialect })}
          className="min-h-12 w-full rounded-xl bg-white px-3 text-xl text-black"
        >
          {DIALECTS.map(([d, k]) => (
            <option key={d || "none"} value={d}>
              {t(k, prefs.lang)}
            </option>
          ))}
        </select>
      </label>
      <label className="flex min-h-12 items-center gap-3 text-xl">
        <input
          type="checkbox"
          className="h-8 w-8"
          checked={prefs.sounds}
          onChange={(e) => setPrefs({ ...prefs, sounds: e.target.checked })}
        />
        {t("sounds", prefs.lang)}
      </label>
      <label className="flex min-h-12 items-center gap-3 text-xl">
        <input
          type="checkbox"
          className="h-8 w-8"
          checked={prefs.serverVoice}
          onChange={(e) => setPrefs({ ...prefs, serverVoice: e.target.checked })}
        />
        {t("serverVoice", prefs.lang)}
      </label>
      <p className="text-xl">{t("retention", prefs.lang)}</p>
    </section>
  );
}
