import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent } from "react";
import {
  cancelReminder,
  clearReminderPush,
  listReminders,
  reminderSettings,
  saveReminderSettings,
  setReminderPush,
  setSafeWord,
  stopAllReminders,
} from "../lib/api";
import { useAuth } from "../lib/auth";
import { t, type Key } from "../lib/i18n";
import { pushSubscription } from "../lib/push";
import { useSettings } from "../lib/settings";

const input = "min-h-12 rounded-xl bg-white px-3 text-xl text-black";

function dateWords(iso: string, lang: "ta" | "en"): string {
  // A date-only value is a calendar day, not an instant: format it in UTC so the day
  // never shifts with the phone's time zone.
  return new Date(`${iso}T00:00:00Z`).toLocaleDateString(lang === "ta" ? "ta-IN" : "en-IN", {
    day: "numeric",
    month: "long",
    year: "numeric",
    timeZone: "UTC",
  });
}

function whenWords(iso: string, lang: "ta" | "en"): string {
  return new Date(iso).toLocaleString(lang === "ta" ? "ta-IN" : "en-IN", {
    day: "numeric",
    month: "long",
    hour: "numeric",
    minute: "2-digit",
    timeZone: "Asia/Kolkata",
  });
}

/** Reminders: the safe word, where they go, quiet hours, the weekly list, and every
 *  reminder with a way to cancel it. Changing the safe word needs a fresh passkey/OTP
 *  check: it is what tells a real Kural message from a fake one. */
export function Reminders() {
  const { prefs } = useSettings();
  const lang = prefs.lang;
  const { withReauth } = useAuth();
  const qc = useQueryClient();
  const list = useQuery({ queryKey: ["reminders"], queryFn: listReminders, gcTime: 0 });
  const settings = useQuery({
    queryKey: ["reminder-settings"],
    queryFn: reminderSettings,
    gcTime: 0,
  });
  const [word, setWord] = useState("");
  const [msg, setMsg] = useState<Key | null>(null);
  const [channel, setChannel] = useState<"push" | "whatsapp">("push");
  const [quietStart, setQuietStart] = useState("21:00");
  const [quietEnd, setQuietEnd] = useState("08:00");
  const [digest, setDigest] = useState(false);

  useEffect(() => {
    const s = settings.data;
    if (!s) return;
    setChannel(s.channel ?? "push");
    setQuietStart(s.quiet_start ?? "21:00");
    setQuietEnd(s.quiet_end ?? "08:00");
    setDigest(s.weekly_digest ?? false);
  }, [settings.data]);

  const refresh = async () => {
    await qc.invalidateQueries({ queryKey: ["reminders"] });
    await qc.invalidateQueries({ queryKey: ["reminder-settings"] });
  };

  async function saveWord(e: FormEvent) {
    e.preventDefault();
    try {
      await withReauth(() => setSafeWord(word.trim()));
      setMsg("safeWordSaved");
      await refresh();
    } catch {
      setMsg("safeWordRejected");
    } finally {
      setWord(""); // don't keep it on screen or in memory after saving
    }
  }

  async function pushOn() {
    const sub = await pushSubscription().catch(() => undefined);
    if (!sub) {
      setMsg("pushUnavailable");
      return;
    }
    await setReminderPush(sub);
    setMsg("pushIsOn");
    await refresh();
  }

  async function pushOff() {
    await clearReminderPush();
    setMsg("pushIsOff");
    await refresh();
  }

  async function save(e: FormEvent) {
    e.preventDefault();
    await saveReminderSettings({
      channel,
      quiet_start: quietStart,
      quiet_end: quietEnd,
      weekly_digest: digest,
    });
    setMsg("remSettingsSaved");
    await refresh();
  }

  async function cancel(id: string) {
    await cancelReminder(id);
    await refresh();
  }

  async function stopAll() {
    await stopAllReminders();
    setMsg("remStopped");
    await refresh();
  }

  const s = settings.data;
  const active = list.data?.some((r) => r.status === "active") ?? false;

  return (
    <section aria-labelledby="reminders-title" className="space-y-6">
      <h1 id="reminders-title" className="text-3xl font-black">
        {t("reminders", lang)}
      </h1>
      <p className="text-xl">{t("remindersIntro", lang)}</p>
      {msg && (
        <p role="status" className="text-xl font-bold">
          {t(msg, lang)}
        </p>
      )}

      <section aria-labelledby="safe-word-title" className="space-y-3">
        <h2 id="safe-word-title" className="text-2xl font-black">
          {t("safeWord", lang)}
        </h2>
        <p className="text-xl">{t("safeWordIntro", lang)}</p>
        {s && (
          <p className="text-xl">{t(s.safe_word_set ? "safeWordIsSet" : "safeWordNotSet", lang)}</p>
        )}
        <form onSubmit={(e) => void saveWord(e)} className="flex flex-wrap items-end gap-4">
          <label className="flex flex-col text-xl">
            {t("newSafeWord", lang)}
            <input
              type="text"
              autoComplete="off"
              spellCheck={false}
              minLength={3}
              maxLength={32}
              required
              value={word}
              onChange={(e) => setWord(e.target.value)}
              className={input}
            />
          </label>
          <button type="submit" className="btn btn-primary">
            {t("saveSafeWord", lang)}
          </button>
        </form>
      </section>

      <section aria-labelledby="rem-how-title" className="space-y-3">
        <h2 id="rem-how-title" className="text-2xl font-black">
          {t("remHow", lang)}
        </h2>
        {s && <p className="text-xl">{t(s.push_on ? "pushIsOn" : "pushIsOff", lang)}</p>}
        <div className="flex flex-wrap gap-4">
          <button type="button" className="btn btn-primary" onClick={() => void pushOn()}>
            {t("turnOnPush", lang)}
          </button>
          {s?.push_on && (
            <button type="button" className="btn btn-secondary" onClick={() => void pushOff()}>
              {t("turnOffPush", lang)}
            </button>
          )}
        </div>
        <p className="text-xl">{t(s?.whatsapp_on ? "whatsappIsOn" : "whatsappHowRem", lang)}</p>
        <form onSubmit={(e) => void save(e)} className="space-y-4">
          <fieldset className="space-y-2">
            <legend className="text-xl font-bold">{t("remChannel", lang)}</legend>
            {(["push", "whatsapp"] as const).map((c) => (
              <label key={c} className="flex items-center gap-3 text-xl">
                <input
                  type="radio"
                  name="rem-channel"
                  value={c}
                  checked={channel === c}
                  onChange={() => setChannel(c)}
                  className="h-6 w-6"
                />
                {t(`channel_${c}`, lang)}
              </label>
            ))}
          </fieldset>
          <fieldset className="flex flex-wrap gap-4">
            <legend className="text-xl font-bold">{t("quietHours", lang)}</legend>
            <label className="flex flex-col text-xl">
              {t("quietFrom", lang)}
              <input
                type="time"
                required
                value={quietStart}
                onChange={(e) => setQuietStart(e.target.value)}
                className={input}
              />
            </label>
            <label className="flex flex-col text-xl">
              {t("quietTo", lang)}
              <input
                type="time"
                required
                value={quietEnd}
                onChange={(e) => setQuietEnd(e.target.value)}
                className={input}
              />
            </label>
          </fieldset>
          <label className="flex items-center gap-3 text-xl">
            <input
              type="checkbox"
              checked={digest}
              onChange={(e) => setDigest(e.target.checked)}
              className="h-6 w-6"
            />
            {t("weeklyDigest", lang)}
          </label>
          <button type="submit" className="btn btn-primary">
            {t("remSaveSettings", lang)}
          </button>
        </form>
      </section>

      <section aria-labelledby="rem-list-title" className="space-y-3">
        <h2 id="rem-list-title" className="text-2xl font-black">
          {t("yourReminders", lang)}
        </h2>
        {list.data?.length === 0 && <p className="text-xl">{t("noReminders", lang)}</p>}
        <ul className="space-y-3">
          {list.data?.map((r) => (
            <li key={r.id} className="space-y-2 rounded-2xl border-2 border-white/40 p-4 text-xl">
              <p className="font-bold">{r.what[lang]}</p>
              <p>
                {t("remDue", lang)}: {dateWords(r.due_date, lang)} · {t(`rem_${r.status}`, lang)}
              </p>
              {r.status === "active" && r.next_send_at && (
                <p>
                  {t("remNext", lang)}: {whenWords(r.next_send_at, lang)} ·{" "}
                  {t(`channel_${r.channel}`, lang)}
                </p>
              )}
              {r.status === "active" && (
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => void cancel(r.id)}
                  aria-label={`${t("remCancel", lang)}: ${r.what[lang]}`}
                >
                  {t("remCancel", lang)}
                </button>
              )}
            </li>
          ))}
        </ul>
        {active && (
          <button type="button" className="btn btn-secondary" onClick={() => void stopAll()}>
            {t("remStopAll", lang)}
          </button>
        )}
      </section>
    </section>
  );
}
