import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { Announcer } from "../components/Announcer";
import {
  continueInApp,
  linkCode,
  listChannels,
  phonePinStatus,
  setPhonePin,
  unlinkChannel,
} from "../lib/api";
import { useAuth } from "../lib/auth";
import { t } from "../lib/i18n";
import { useSettings } from "../lib/settings";

/** Linked channels (WhatsApp and phone calls) and the phone PIN. Linking needs a fresh passkey/OTP
 *  check: the code is shown here once and sent from the number being linked. Only the
 *  last 4 digits of a number are ever shown. */
export function Channels() {
  const { prefs } = useSettings();
  const lang = prefs.lang;
  const { withReauth } = useAuth();
  const qc = useQueryClient();
  const links = useQuery({ queryKey: ["channels"], queryFn: listChannels, gcTime: 0 });
  const pin = useQuery({ queryKey: ["phone-pin"], queryFn: phonePinStatus, gcTime: 0 });
  const [code, setCode] = useState<{ code: string; channel: "whatsapp" | "phone" } | null>(null);
  const [said, setSaid] = useState("");
  const [newPin, setNewPin] = useState("");
  const [pinMsg, setPinMsg] = useState<"phonePinSaved" | "phonePinRejected" | null>(null);

  async function newCode(channel: "whatsapp" | "phone") {
    const r = await withReauth(() => linkCode(channel));
    setCode({ code: r.code, channel });
    // Digits spaced so a screen reader reads them one by one.
    setSaid(`${t("linkCodeIs", lang)}: ${r.code.split("").join(" ")}`);
  }

  async function savePin(e: FormEvent) {
    e.preventDefault();
    try {
      // Setting a PIN needs a fresh passkey/OTP check: it unlocks personal tasks on calls.
      await withReauth(() => setPhonePin(newPin));
      setPinMsg("phonePinSaved");
      await qc.invalidateQueries({ queryKey: ["phone-pin"] });
    } catch {
      setPinMsg("phonePinRejected");
    } finally {
      setNewPin(""); // never keep the PIN in memory longer than the request
    }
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
      <div className="flex flex-wrap gap-4">
        <button type="button" className="btn btn-primary" onClick={() => void newCode("whatsapp")}>
          {t("linkWhatsapp", lang)}
        </button>
        <button type="button" className="btn btn-primary" onClick={() => void newCode("phone")}>
          {t("linkPhone", lang)}
        </button>
      </div>
      {code && (
        <div className="space-y-2">
          <p className="text-xl">{t("linkCodeIs", lang)}</p>
          <p className="font-mono text-5xl tracking-[0.4em]" aria-hidden="true">
            {code.code}
          </p>
          <p className="text-xl">
            {t(code.channel === "phone" ? "linkCodePhoneHow" : "linkCodeHow", lang)}
          </p>
        </div>
      )}
      <section aria-labelledby="pin-title" className="space-y-3">
        <h2 id="pin-title" className="text-2xl font-black">
          {t("phonePin", lang)}
        </h2>
        <p className="text-xl">{t("phonePinIntro", lang)}</p>
        {pin.data && (
          <p className="text-xl">
            {t(
              pin.data.locked ? "phonePinLocked" : pin.data.set ? "phonePinSet" : "phonePinNotSet",
              lang,
            )}
          </p>
        )}
        <form onSubmit={(e) => void savePin(e)} className="flex flex-wrap items-end gap-4">
          <label className="flex flex-col text-xl">
            {t("newPhonePin", lang)}
            <input
              type="password"
              inputMode="numeric"
              autoComplete="off"
              pattern="[0-9]{4,6}"
              minLength={4}
              maxLength={6}
              required
              value={newPin}
              onChange={(e) => setNewPin(e.target.value.replace(/\D/g, ""))}
              className="min-h-12 rounded-xl bg-white px-3 text-xl text-black"
            />
          </label>
          <button type="submit" className="btn btn-primary">
            {t("savePhonePin", lang)}
          </button>
        </form>
        {pinMsg && (
          <p role="status" className="text-xl">
            {t(pinMsg, lang)}
          </p>
        )}
      </section>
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
