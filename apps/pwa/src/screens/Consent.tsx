import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Announcer } from "../components/Announcer";
import { PushToTalk, type Utterance } from "../components/PushToTalk";
import { consentState, grantConsent, signOut } from "../lib/api";
import { useAuth } from "../lib/auth";
import { t } from "../lib/i18n";
import { useSettings } from "../lib/settings";
import { speak } from "../lib/speech";

// Same deterministic yes-words the server's confirm matcher accepts (no LLM involved).
const YES = /^(yes|yeah|ok|okay|agree|i agree|ஆம்|ஆமா|சரி|ஒப்புக்கொள்கிறேன்)[.!]?$/i;

/** Consent: the notice is shown and can be read aloud; the user agrees by button,
 *  typed or spoken "yes". "Not now" signs out — nothing runs without consent. */
export function Consent() {
  const { prefs } = useSettings();
  const lang = prefs.lang;
  const { reload } = useAuth();
  const q = useQuery({ queryKey: ["consent"], queryFn: consentState, gcTime: 0 });
  const [msg, setMsg] = useState("");
  const notice = q.data?.notice[lang] ?? "";

  const agree = async (channel: "voice" | "touch" | "text") => {
    if (!q.data) return;
    try {
      await grantConsent(q.data.current_version, channel);
      await reload();
    } catch {
      setMsg(t("connectionError", lang));
    }
  };
  const heard = (u: Utterance) => {
    // A mumbled "yes" is not consent: same 0.8 floor as the Guard's spoken confirmations.
    const clear = !u.spoken || (u.confidence ?? 0) >= 0.8;
    if (clear && YES.test(u.text.trim())) void agree(u.spoken ? "voice" : "text");
    else setMsg(t("sayYesToAgree", lang));
  };

  return (
    <section aria-labelledby="consent-title" className="space-y-6">
      <h1 id="consent-title" className="text-4xl font-black">
        {t("consentTitle", lang)}
      </h1>
      {!q.data && <p className="text-xl">{t("loading", lang)}</p>}
      {notice && (
        <div id="consent-notice" className="space-y-3 whitespace-pre-line text-2xl">
          {notice}
        </div>
      )}
      <button
        type="button"
        className="btn btn-secondary w-full"
        disabled={!notice}
        onClick={() => speak(notice, lang, prefs.rate, { server: prefs.serverVoice })}
      >
        {t("readAloud", lang)}
      </button>
      <p className="text-xl">{t("sayYesToAgree", lang)}</p>
      <div className="grid grid-cols-2 gap-4">
        <button
          type="button"
          className="btn btn-primary"
          aria-describedby="consent-notice"
          disabled={!q.data}
          onClick={() => void agree("touch")}
        >
          {t("agree", lang)}
        </button>
        <button type="button" className="btn btn-secondary" onClick={() => void signOut()}>
          {t("notNow", lang)}
        </button>
      </div>
      <PushToTalk lang={lang} onUtterance={heard} onVoiceProblem={setMsg} />
      <Announcer message={msg} />
    </section>
  );
}
