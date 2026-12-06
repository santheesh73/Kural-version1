import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Announcer } from "../components/Announcer";
import { PushToTalk, type Utterance } from "../components/PushToTalk";
import type { ActivityItem } from "../generated/api";
import {
  confirmGuardian,
  getGuardian,
  guardianActivity,
  pairGuardian,
  revokeGuardian,
  type Said,
} from "../lib/api";
import { useAuth } from "../lib/auth";
import { t, type Key } from "../lib/i18n";
import { useSettings } from "../lib/settings";
import { speak } from "../lib/speech";

const ACTIVITY: Record<string, Key> = {
  approved: "activityApproved",
  denied: "activityDenied",
  used: "activityUsed",
  pending: "activityPending",
};

/** Helper (guardian) settings. Adding one: the user starts (re-auth), reads the code to
 *  the helper, the helper verifies on their own phone, then the user says yes. Removing
 *  one is a spoken/typed yes. Everything the helper did is listed here. */
export function Guardian() {
  const { prefs } = useSettings();
  const lang = prefs.lang;
  const { withReauth } = useAuth();
  const qc = useQueryClient();
  const g = useQuery({
    queryKey: ["guardian"],
    queryFn: getGuardian,
    gcTime: 0,
    // Poll only while waiting for the helper to verify on their phone.
    refetchInterval: (q) => (q.state.data?.status === "pending" ? 3000 : false),
  });
  const acts = useQuery({ queryKey: ["guardian-activity"], queryFn: guardianActivity, gcTime: 0 });
  const [contact, setContact] = useState("");
  const [code, setCode] = useState<string | null>(null);
  const [removing, setRemoving] = useState(false);
  const [msg, setMsg] = useState("");
  const asked = useRef<string | null>(null);
  const voice = { server: prefs.serverVoice };

  const say = (m: string, spellOut = false) => {
    setMsg(m);
    speak(m, lang, prefs.rate, { ...voice, spellOut });
  };
  const refresh = () => qc.invalidateQueries({ queryKey: ["guardian"] });

  // Once the helper has verified, ask the user (spoken + shown) for the final yes.
  const question = g.data?.status === "helper_verified" ? g.data.say?.[lang] : undefined;
  useEffect(() => {
    if (question && asked.current !== question) {
      asked.current = question;
      say(question, true);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [question]);

  const add = async () => {
    try {
      const r = await withReauth(() => pairGuardian(contact.trim()));
      setContact("");
      setCode(r.pairing_code);
      say(r.say[lang], true);
      await refresh();
    } catch {
      say(t("connectionError", lang));
    }
  };

  const reply = async (fn: () => Promise<Said>) => {
    try {
      const r = await fn();
      if (r.say) say(r.say[lang]);
      if (r.status !== "ask_again") {
        setRemoving(false);
        setCode(null);
      }
      await refresh();
      await qc.invalidateQueries({ queryKey: ["guardian-activity"] });
    } catch {
      say(t("connectionError", lang));
    }
  };
  const answer = (u: Utterance) => {
    const id = g.data?.id;
    if (!id) return;
    const conf = u.spoken ? (u.confidence ?? null) : undefined;
    if (removing) void reply(() => revokeGuardian(id, u.text, conf));
    else if (g.data?.status === "helper_verified")
      void reply(() => confirmGuardian(id, u.text, conf));
  };
  const yesNo = removing || g.data?.status === "helper_verified";

  return (
    <section aria-labelledby="guardian-title" className="space-y-6">
      <h1 id="guardian-title" className="text-3xl font-black">
        {t("guardian", lang)}
      </h1>
      <p className="text-xl">{t("guardianIntro", lang)}</p>

      {g.isSuccess && g.data === null && (
        <form
          className="space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            if (contact.trim()) void add();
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
      )}

      {g.data?.status === "pending" && (
        <div className="space-y-3">
          {code && (
            <p className="text-xl">
              {t("pairingCode", lang)}{" "}
              <span className="text-4xl font-black tracking-widest">{code}</span>
            </p>
          )}
          <p className="text-xl">
            {t("helperPageLink", lang)} <span className="font-bold">{location.origin}/helper</span>
          </p>
          <p className="text-xl">{t("helperStatusPending", lang)}</p>
        </div>
      )}

      {g.data?.status === "active" && !removing && (
        <div className="space-y-3">
          <p className="text-2xl">
            {t("helperActive", lang)} · {t("helperEnding", lang)} {g.data.last4.split("").join(" ")}
          </p>
          <button
            type="button"
            className="btn btn-danger w-full"
            onClick={() => {
              setRemoving(true);
              say(t("removeHelperAsk", lang));
            }}
          >
            {t("removeHelper", lang)}
          </button>
        </div>
      )}

      {yesNo && (
        <div className="space-y-4">
          <div role="group" aria-label={msg} className="grid grid-cols-2 gap-4">
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => answer({ text: "yes", spoken: false })}
            >
              {t("yes", lang)}
            </button>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => answer({ text: "no", spoken: false })}
            >
              {t("no", lang)}
            </button>
          </div>
          <PushToTalk lang={lang} onUtterance={answer} onVoiceProblem={setMsg} />
        </div>
      )}

      <Announcer message={msg} />

      {!!acts.data?.length && (
        <div className="space-y-3">
          <h2 className="text-2xl font-bold">{t("helperActivity", lang)}</h2>
          <ul className="space-y-2">
            {acts.data.map((a: ActivityItem) => (
              <li key={`${a.run_id}-${a.step_id}-${a.created_at}`} className="text-xl">
                {new Date(a.created_at).toLocaleString(lang === "ta" ? "ta-IN" : "en-IN")} —{" "}
                {t(ACTIVITY[a.status] ?? "activityOther", lang)}
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
