import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Announcer } from "../components/Announcer";
import { continueInApp, linkCode, listChannels, unlinkChannel } from "../lib/api";
import { useAuth } from "../lib/auth";
import { t } from "../lib/i18n";
import { useSettings } from "../lib/settings";

/** Linked channels (WhatsApp now, phone calls next). Linking needs a fresh passkey/OTP
 *  check: the code is shown here once and sent from the number being linked. Only the
 *  last 4 digits of a number are ever shown. */
export function Channels() {
  const { prefs } = useSettings();
  const lang = prefs.lang;
  const { withReauth } = useAuth();
  const qc = useQueryClient();
  const links = useQuery({ queryKey: ["channels"], queryFn: listChannels, gcTime: 0 });
  const [code, setCode] = useState<string | null>(null);
  const [said, setSaid] = useState("");

  async function newCode() {
    const r = await withReauth(() => linkCode("whatsapp"));
    setCode(r.code);
    // Digits spaced so a screen reader reads them one by one.
    setSaid(`${t("linkCodeIs", lang)}: ${r.code.split("").join(" ")}`);
  }

  async function unlink(id: string) {
    await unlinkChannel(id);
    await qc.invalidateQueries({ queryKey: ["channels"] });
  }

  return (
    <section aria-labelledby="channels-title" className="space-y-6">
      <h1 id="channels-title" className="text-3xl font-black">
        {t("channels", lang)}
      </h1>
      <p className="text-xl">{t("channelsIntro", lang)}</p>
      {links.data && links.data.length === 0 && <p className="text-xl">{t("noChannels", lang)}</p>}
      <ul className="space-y-3">
        {links.data?.map((l) => (
          <li key={l.id} className="flex flex-wrap items-center gap-4 text-xl">
            <span>
              {t(l.channel === "phone" ? "linkedPhone" : "linkedWhatsapp", lang)}{" "}
              {(l.last4 ?? "").split("").join(" ")}
            </span>
            <button type="button" className="btn btn-secondary" onClick={() => void unlink(l.id)}>
              {t("unlink", lang)}
            </button>
          </li>
        ))}
      </ul>
      <button type="button" className="btn btn-primary" onClick={() => void newCode()}>
        {t("linkWhatsapp", lang)}
      </button>
      {code && (
        <div className="space-y-2">
          <p className="text-xl">{t("linkCodeIs", lang)}</p>
          <p className="font-mono text-5xl tracking-[0.4em]" aria-hidden="true">
            {code}
          </p>
          <p className="text-xl">{t("linkCodeHow", lang)}</p>
        </div>
      )}
      <Announcer message={said} />
    </section>
  );
}

/** Opened from a WhatsApp "open the app" link: finds the run (for its owner only, once)
 *  and shows it, where the Guard's read-back or the secret form works as in v1. The link
 *  id is in the URL fragment, so it never reaches a server log; it is cleared at once. */
export function Continue() {
  const { prefs } = useSettings();
  const lang = prefs.lang;
  const navigate = useNavigate();
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    const id = new URLSearchParams(window.location.hash.slice(1)).get("l") ?? "";
    window.history.replaceState(null, "", window.location.pathname);
    if (!id) {
      setFailed(true);
      return;
    }
    continueInApp(id)
      .then((r) => navigate(`/run/${r.run_id}`, { replace: true }))
      .catch(() => setFailed(true));
  }, [navigate]);

  return (
    <section aria-labelledby="continue-title" className="space-y-4">
      <h1 id="continue-title" className="text-3xl font-black">
        {t("appName", lang)}
      </h1>
      <p role="status" className="text-2xl">
        {t(failed ? "continueExpired" : "continueOpening", lang)}
      </p>
    </section>
  );
}
