import { useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { Announcer } from "../components/Announcer";
import { PushToTalk } from "../components/PushToTalk";
import { startRun } from "../lib/api";
import { t } from "../lib/i18n";
import { useSettings } from "../lib/settings";
import { speak } from "../lib/speech";

export const DEV_TEXT = import.meta.env.DEV || import.meta.env.VITE_DEV_TEXT_INPUT === "1";

interface Pending {
  dialogId: string;
  expect?: string | null;
}

/** Home: say what you want. Kural may ask one question at a time (a saved value, a
 *  missing detail, "did you mean ...?"); the answer is sent with the conversation id.
 *  Yes/no questions also get large Yes / No buttons. */
export function Home() {
  const { prefs } = useSettings();
  const nav = useNavigate();
  const location = useLocation();
  const [msg, setMsg] = useState("");
  const [pending, setPending] = useState<Pending | null>(null);
  const started = useRef(false);

  async function go(utterance: string, dialogId = pending?.dialogId) {
    setMsg(t("working", prefs.lang));
    try {
      const r = await startRun(utterance, prefs.lang, dialogId);
      if (r.status === "started" && r.run_id) {
        setPending(null);
        nav(`/run/${r.run_id}`);
        return;
      }
      setPending(
        r.status === "needs_input" && r.dialog_id
          ? { dialogId: r.dialog_id, expect: r.expect }
          : null,
      );
      if (r.say) {
        setMsg(r.say[prefs.lang]);
        speak(r.say[prefs.lang], prefs.lang, prefs.rate);
      }
    } catch {
      setPending(null);
      setMsg(prefs.lang === "ta" ? "இணைப்பில் பிழை" : "Connection error");
    }
  }

  // Practice Mode hands over its sample request here, so its questions work the same.
  useEffect(() => {
    const u = (location.state as { utterance?: string } | null)?.utterance;
    if (u && !started.current) {
      started.current = true;
      void go(u, undefined);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const yesNo = pending?.expect === "profile_offer" || pending?.expect === "confirm_skill";
  return (
    <section aria-labelledby="home-title" className="space-y-8">
      <h1 id="home-title" className="text-4xl font-black">
        {t("appName", prefs.lang)}
      </h1>
      <PushToTalk lang={prefs.lang} onUtterance={(u) => go(u)} devText={DEV_TEXT} />
      {yesNo && (
        <div role="group" aria-label={msg} className="grid grid-cols-2 gap-4">
          <button type="button" className="btn btn-primary" onClick={() => go("yes")}>
            {t("yes", prefs.lang)}
          </button>
          <button type="button" className="btn btn-secondary" onClick={() => go("no")}>
            {t("no", prefs.lang)}
          </button>
        </div>
      )}
      <Announcer message={msg} />
    </section>
  );
}
