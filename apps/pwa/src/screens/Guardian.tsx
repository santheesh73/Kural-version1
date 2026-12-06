import { useState } from "react";
import { Announcer } from "../components/Announcer";
import { pairGuardian } from "../lib/api";
import { useAuth } from "../lib/auth";
import { t } from "../lib/i18n";
import { useSettings } from "../lib/settings";
import { speak } from "../lib/speech";

/** Helper (guardian) settings: pair a trusted person. Irreversible actions then need
 *  their approval too (a separate signed token, minted only by the Guard). */
export function Guardian() {
  const { prefs } = useSettings();
  const lang = prefs.lang;
  const { withReauth } = useAuth();
  const [contact, setContact] = useState("");
  const [code, setCode] = useState<string | null>(null);
  const [msg, setMsg] = useState("");

  const pair = async () => {
    try {
      const r = await withReauth(() => pairGuardian(contact.trim()));
      setContact("");
      setCode(r.pairing_code);
      const spaced = r.pairing_code.split("").join(" ");
      const line = `${t("pairingCode", lang)} ${spaced}`;
      setMsg(line);
      speak(line, lang, prefs.rate, { server: prefs.serverVoice, spellOut: true });
    } catch {
      setMsg(t("connectionError", lang));
    }
  };

  return (
    <section aria-labelledby="guardian-title" className="space-y-6">
      <h1 id="guardian-title" className="text-3xl font-black">
        {t("guardian", lang)}
      </h1>
      <p className="text-xl">{t("guardianIntro", lang)}</p>
      <form
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          if (contact.trim()) void pair();
        }}
      >
        <label htmlFor="helper-contact" className="block text-xl">
          {t("helperPhone", lang)}
        </label>
        <input
          id="helper-contact"
          value={contact}
          onChange={(e) => setContact(e.target.value)}
          inputMode="tel"
          autoComplete="off"
          required
          className="min-h-12 w-full rounded-xl bg-white px-3 text-xl text-black"
        />
        <button type="submit" className="btn btn-primary w-full">
          {t("addHelper", lang)}
        </button>
      </form>
      {code && (
        <p className="text-xl">
          {t("pairingCode", lang)}{" "}
          <span className="text-4xl font-black tracking-widest">{code}</span>
        </p>
      )}
      <Announcer message={msg} />
    </section>
  );
}
