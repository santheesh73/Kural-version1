import { useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { Announcer } from "../components/Announcer";
import { PushToTalk, type Utterance } from "../components/PushToTalk";
import { earcon } from "../lib/earcons";
import { startRun } from "../lib/api";
import { t } from "../lib/i18n";
import { useSettings } from "../lib/settings";
import { repeatLast, speak } from "../lib/speech";

interface Pending {
  dialogId: string;
  expect?: string | null;
}

/** Home + Clarify: say what you want. Kural may ask one question at a time (a saved
 *  value, a missing detail, "did you mean ...?"); the answer is sent with the
 *  conversation id. Yes/no questions also get large Yes / No buttons. */
export function Home() {
  const { prefs } = useSettings();
  const lang = prefs.lang;
  const nav = useNavigate();
  const location = useLocation();
  const [msg, setMsg] = useState("");
  const [pending, setPending] = useState<Pending | null>(null);
  const started = useRef(false);
  const voice = { server: prefs.serverVoice, spellOut: prefs.digitByDigit };

  async function go(u: Utterance, dialogId = pending?.dialogId) {
    // Local voice commands never reach the server.
    if (u.command === "repeat" || u.command === "slower" || u.command === "spell_out") {
      repeatLast(u.command === "slower" ? Math.max(0.5, prefs.rate - 0.2) : prefs.rate, {
        ...voice,
        spellOut: u.command === "spell_out" || voice.spellOut,
      });
      return;
    }
    setMsg(t("working", lang));
    try {
      const r = await startRun(u.text, lang, dialogId, u.spoken ? u.confidence : undefined);
      if (r.status === "started" && r.run_id) {
        setPending(null);
        nav(`/run/${r.run_id}`);
        return;
      }
      if (r.status === "form" && r.form_id) {
        // A long form: the copilot asks one question per screen.
        setPending(null);
        nav(`/form/${r.form_id}`);
        return;
      }
      setPending(
        r.status === "needs_input" && r.dialog_id
          ? { dialogId: r.dialog_id, expect: r.expect }
          : null,
      );
      if (r.status === "needs_input") earcon("attention", prefs.sounds);
      if (r.say) {
        setMsg(r.say[lang]);
        speak(r.say[lang], lang, prefs.rate, voice);
      }
    } catch {
      setPending(null);
      earcon("error", prefs.sounds);
      setMsg(t("connectionError", lang));
    }
  }

  // Practice Mode hands over its sample request here, so its questions work the same.
  useEffect(() => {
    const u = (location.state as { utterance?: string } | null)?.utterance;
    if (u && !started.current) {
      started.current = true;
      void go({ text: u, spoken: false }, undefined);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const yesNo =
    pending?.expect === "profile_offer" ||
    pending?.expect === "confirm_skill" ||
    pending?.expect === "explore_offer";
  return (
    <section aria-labelledby="home-title" className="space-y-8">
      <h1 id="home-title" className="text-4xl font-black">
        {t("appName", lang)}
      </h1>
      <PushToTalk lang={lang} onUtterance={(u) => void go(u)} onVoiceProblem={setMsg} />
      {yesNo && (
        <div role="group" aria-label={msg} className="grid grid-cols-2 gap-4">
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => void go({ text: "yes", spoken: false })}
          >
            {t("yes", lang)}
          </button>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => void go({ text: "no", spoken: false })}
          >
            {t("no", lang)}
          </button>
        </div>
      )}
      <Announcer message={msg} />
    </section>
  );
}
