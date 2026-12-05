import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Announcer } from "../components/Announcer";
import { listReceipts, replay } from "../lib/api";
import { t } from "../lib/i18n";
import { useSettings } from "../lib/settings";
import { speak } from "../lib/speech";

export function Receipts() {
  const { prefs } = useSettings();
  // gcTime 0: receipts are user data; don't keep them cached after leaving the screen.
  const q = useQuery({ queryKey: ["receipts"], queryFn: listReceipts, gcTime: 0 });
  const [msg, setMsg] = useState("");

  async function explain(runId: string) {
    const r = await replay(runId);
    setMsg(r.say[prefs.lang]);
    speak(r.say[prefs.lang], prefs.lang, prefs.rate);
  }

  return (
    <section aria-labelledby="receipts-title" className="space-y-6">
      <h1 id="receipts-title" className="text-3xl font-black">
        {t("receipts", prefs.lang)}
      </h1>
      <Announcer message={msg} />
      {q.data?.length === 0 && <p>{t("noReceipts", prefs.lang)}</p>}
      <ul className="space-y-4">
        {q.data?.map((r) => (
          <li key={r.run_id} className="space-y-2 rounded-2xl border-2 border-white/50 p-4">
            <p className="text-xl">{r.spoken_summary[prefs.lang]}</p>
            <p className="text-lg opacity-80">
              {new Date(r.started_at).toLocaleString(prefs.lang === "ta" ? "ta-IN" : "en-IN")} ·{" "}
              {r.outcome}
            </p>
            <button type="button" className="btn btn-secondary" onClick={() => explain(r.run_id)}>
              {t("whatDidYouDo", prefs.lang)}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
