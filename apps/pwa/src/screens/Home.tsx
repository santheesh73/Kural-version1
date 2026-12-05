import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { Announcer } from "../components/Announcer";
import { PushToTalk } from "../components/PushToTalk";
import { startRun } from "../lib/api";
import { t } from "../lib/i18n";
import { useSettings } from "../lib/settings";
import { speak } from "../lib/speech";

export const DEV_TEXT = import.meta.env.DEV || import.meta.env.VITE_DEV_TEXT_INPUT === "1";

export function Home() {
  const { prefs } = useSettings();
  const nav = useNavigate();
  const [msg, setMsg] = useState("");

  async function go(utterance: string) {
    setMsg(t("working", prefs.lang));
    try {
      const r = await startRun(utterance, prefs.lang);
      if (r.status === "started" && r.run_id) {
        nav(`/run/${r.run_id}`);
      } else if (r.say) {
        setMsg(r.say[prefs.lang]);
        speak(r.say[prefs.lang], prefs.lang, prefs.rate);
      }
    } catch {
      setMsg(prefs.lang === "ta" ? "இணைப்பில் பிழை" : "Connection error");
    }
  }

  return (
    <section aria-labelledby="home-title" className="space-y-8">
      <h1 id="home-title" className="text-4xl font-black">
        {t("appName", prefs.lang)}
      </h1>
      <PushToTalk lang={prefs.lang} onUtterance={go} devText={DEV_TEXT} />
      <Announcer message={msg} />
    </section>
  );
}
