import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { createReminder, HttpError, reminderOffer, type ReminderOffer } from "../lib/api";
import { t, type Key } from "../lib/i18n";
import { useSettings } from "../lib/settings";

/** "Your bill is due on 18 December. Shall I remind you 2 days before?" under a run's
 *  result or a document's explanation. Nothing is created until the user says yes; the
 *  date is read on the server from the receipt or the document, never sent from here.
 *  A run's receipt is written just after the run ends, so a run is asked a few times. */
export function RemindOffer({
  kind,
  id,
  tries = 1,
}: {
  kind: "run" | "document";
  id: string;
  tries?: number;
}) {
  const { prefs } = useSettings();
  const lang = prefs.lang;
  const [offer, setOffer] = useState<ReminderOffer | null>(null);
  const [outcome, setOutcome] = useState<Key | null>(null);

  useEffect(() => {
    let live = true;
    setOffer(null);
    setOutcome(null);
    (async () => {
      for (let i = 0; i < tries && live; i++) {
        try {
          const o = await reminderOffer(kind, id);
          if (live) setOffer(o);
          return;
        } catch {
          if (i + 1 < tries) await new Promise((r) => setTimeout(r, 500));
        }
      }
    })();
    return () => {
      live = false;
    };
  }, [kind, id, tries]);

  if (!offer) return null;

  async function yes() {
    try {
      await createReminder(kind, id);
      setOutcome("remCreated");
    } catch (e) {
      const status = e instanceof HttpError ? e.status : 0;
      setOutcome(
        status === 409
          ? "remSetupFirst"
          : status === 422
            ? "remTooLate"
            : status === 429
              ? "remTooMany"
              : "remFailed",
      );
    }
  }

  return (
    <div className="space-y-3 rounded-2xl border-2 border-white/50 p-4">
      <p className="text-xl">{offer.say[lang]}</p>
      {outcome === null ? (
        <div className="flex flex-wrap gap-4">
          <button type="button" className="btn btn-primary" onClick={() => void yes()}>
            {t("remYes", lang)}
          </button>
          <button type="button" className="btn btn-secondary" onClick={() => setOffer(null)}>
            {t("remNo", lang)}
          </button>
        </div>
      ) : (
        <>
          <p role="status" className="text-xl">
            {t(outcome, lang)}
          </p>
          {outcome === "remSetupFirst" && (
            <Link to="/reminders" className="btn btn-secondary inline-block">
              {t("remOpenSettings", lang)}
            </Link>
          )}
        </>
      )}
    </div>
  );
}
