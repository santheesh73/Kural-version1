import { useEffect, useRef, useState, type FormEvent } from "react";
import { Announcer } from "../components/Announcer";
import type { LinkView } from "../generated/api";
import {
  decideLink,
  helperPairStart,
  helperPairVerify,
  helperSecret,
  vapidKey,
  viewLink,
} from "../lib/api";
import { t } from "../lib/i18n";
import { useSettings } from "../lib/settings";
import { b64urlToBuf } from "../lib/webauthn";

/** The link token lives in the URL fragment (never sent to a server). Read it once and
 *  drop it from the address bar/history so it isn't left lying around. */
function useLinkToken(): string {
  const [token] = useState(() => new URLSearchParams(location.hash.slice(1)).get("t") ?? "");
  useEffect(() => {
    if (location.hash) history.replaceState(null, "", location.pathname);
  }, []);
  return token;
}

function helperFile(u: string | undefined): string | null {
  return typeof u === "string" && u.startsWith("/files/") ? `/api${u}` : null;
}

const input = "min-h-12 w-full rounded-xl bg-white px-3 text-xl text-black";

async function pushSubscription(): Promise<PushSubscriptionJSON | undefined> {
  // Optional: only where the browser supports it and the SW is installed (prod build).
  if (!("serviceWorker" in navigator) || !("PushManager" in window)) return undefined;
  const reg = await navigator.serviceWorker.getRegistration();
  if (!reg) return undefined;
  if ((await Notification.requestPermission()) !== "granted") return undefined;
  const { public_key } = await vapidKey();
  if (!public_key) return undefined;
  const sub = await reg.pushManager.subscribe({
    userVisibleOnly: true,
    applicationServerKey: b64urlToBuf(public_key),
  });
  return sub.toJSON();
}

/** Helper pairing: phone + the code the user read out, then the WhatsApp OTP. */
export function HelperPair() {
  const { prefs } = useSettings();
  const lang = prefs.lang;
  const [phone, setPhone] = useState("");
  const [code, setCode] = useState("");
  const [otp, setOtp] = useState("");
  const [ticket, setTicket] = useState<string | null>(null);
  const [notify, setNotify] = useState(true);
  const [done, setDone] = useState(false);
  const [msg, setMsg] = useState("");

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    try {
      if (!ticket) {
        setTicket((await helperPairStart(phone.trim(), code.trim())).ticket ?? null);
        setMsg(t("codeSent", lang));
      } else {
        const push = notify ? await pushSubscription().catch(() => undefined) : undefined;
        await helperPairVerify(ticket, otp.trim(), push);
        setDone(true);
        setMsg(t("helperVerified", lang));
      }
    } catch {
      setMsg(t("helperFailed", lang));
    }
  };

  return (
    <section aria-labelledby="helper-title" className="space-y-6">
      <h1 id="helper-title" className="text-3xl font-black">
        {t("helperTitle", lang)}
      </h1>
      {!done && (
        <form className="space-y-3" onSubmit={(e) => void submit(e)}>
          <p className="text-xl">{t("helperPairIntro", lang)}</p>
          <label htmlFor="h-phone" className="block text-xl">
            {t("phone", lang)}
          </label>
          <input
            id="h-phone"
            value={phone}
            onChange={(e) => setPhone(e.target.value)}
            inputMode="tel"
            autoComplete="tel"
            required
            disabled={!!ticket}
            className={input}
          />
          <label htmlFor="h-code" className="block text-xl">
            {t("pairingCodeLabel", lang)}
          </label>
          <input
            id="h-code"
            value={code}
            onChange={(e) => setCode(e.target.value)}
            inputMode="numeric"
            autoComplete="off"
            maxLength={6}
            required
            disabled={!!ticket}
            className={input}
          />
          {ticket && (
            <>
              <label htmlFor="h-otp" className="block text-xl">
                {t("otpLabel", lang)}
              </label>
              <input
                id="h-otp"
                value={otp}
                onChange={(e) => setOtp(e.target.value)}
                inputMode="numeric"
                autoComplete="one-time-code"
                maxLength={6}
                required
                className={input}
              />
              <label className="flex min-h-12 items-center gap-3 text-xl">
                <input
                  type="checkbox"
                  className="h-8 w-8"
                  checked={notify}
                  onChange={(e) => setNotify(e.target.checked)}
                />
                {t("notifyMe", lang)}
              </label>
            </>
          )}
          <button type="submit" className="btn btn-primary w-full">
            {ticket ? t("verify", lang) : t("sendCode", lang)}
          </button>
        </form>
      )}
      <Announcer message={msg} />
    </section>
  );
}

/** Approve or deny ONE step. Shows only masked values; the link works once. */
export function HelperApprove() {
  const { prefs } = useSettings();
  const lang = prefs.lang;
  const token = useLinkToken();
  const [view, setView] = useState<LinkView | null>(null);
  const [msg, setMsg] = useState("");
  const [done, setDone] = useState(false);

  useEffect(() => {
    viewLink(token, "approve")
      .then(setView)
      .catch(() => setMsg(t("linkInvalid", lang)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token]);

  const decide = async (d: "approve" | "deny") => {
    try {
      await decideLink(token, d);
      setMsg(t(d === "approve" ? "approvedDone" : "deniedDone", lang));
    } catch {
      setMsg(t("linkInvalid", lang));
    }
    setDone(true);
  };

  return (
    <section aria-labelledby="approve-title" className="space-y-6">
      <h1 id="approve-title" className="text-3xl font-black">
        {t("helperTitle", lang)}
      </h1>
      {view && !done && (
        <>
          <p className="text-2xl">
            <strong>{view.for_name}</strong> {t("approveIntro", lang)}
          </p>
          <p className="rounded-2xl border-4 border-yellow-300 p-4 text-2xl">
            {view.summary[lang]}
          </p>
          <div className="grid grid-cols-2 gap-4">
            <button
              type="button"
              className="btn btn-primary h-20 text-2xl"
              onClick={() => void decide("approve")}
            >
              {t("approve", lang)}
            </button>
            <button
              type="button"
              className="btn btn-danger h-20 text-2xl"
              onClick={() => void decide("deny")}
            >
              {t("deny", lang)}
            </button>
          </div>
        </>
      )}
      <Announcer message={msg} />
    </section>
  );
}

/** Type ONE secret (e.g. an OTP that came to the helper's phone) for the user. */
export function HelperSecret() {
  const { prefs } = useSettings();
  const lang = prefs.lang;
  const token = useLinkToken();
  const ref = useRef<HTMLInputElement>(null);
  const [view, setView] = useState<LinkView | null>(null);
  const [msg, setMsg] = useState("");
  const [done, setDone] = useState(false);

  useEffect(() => {
    viewLink(token, "secret")
      .then(setView)
      .catch(() => setMsg(t("linkInvalid", lang)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token]);

  const send = async (e: FormEvent) => {
    e.preventDefault();
    const el = ref.current;
    if (!el?.value || !view) return;
    const v = el.value;
    el.value = ""; // uncontrolled + cleared: the value is never kept in React state
    try {
      await helperSecret(view.run_id, view.step_id, token, v);
      setMsg(t("secretSent", lang));
    } catch {
      setMsg(t("linkInvalid", lang));
    }
    setDone(true);
  };

  // A CAPTCHA the user asked for help with: only signed same-origin API file links.
  const challenge = view?.challenge
    ? {
        image: helperFile(view.challenge.image),
        audio: helperFile(view.challenge.audio),
      }
    : null;

  return (
    <section aria-labelledby="hsecret-title" className="space-y-6">
      <h1 id="hsecret-title" className="text-3xl font-black">
        {t("helperTitle", lang)}
      </h1>
      {view && !done && (
        <form className="space-y-4" onSubmit={(e) => void send(e)}>
          <p className="text-2xl">
            <strong>{view.for_name}</strong>{" "}
            {t(challenge ? "captchaHelperIntro" : "secretIntro", lang)}
          </p>
          {challenge?.image && (
            <img
              src={challenge.image}
              alt={t("captchaPicture", lang)}
              className="w-full max-w-md rounded-xl border-4 border-yellow-300 bg-white"
            />
          )}
          {challenge?.audio && (
            <figure className="space-y-2">
              <figcaption className="text-2xl">{t("captchaAudio", lang)}</figcaption>
              {/* eslint-disable-next-line jsx-a11y/media-has-caption -- the site's audio puzzle: a transcript would be the answer; the picture and the helper are the alternatives */}
              <audio controls src={challenge.audio} className="w-full" />
            </figure>
          )}
          <label htmlFor="h-secret" className="block text-2xl">
            {view.summary[lang]}
          </label>
          <input
            ref={ref}
            id="h-secret"
            type={challenge ? "text" : "password"}
            inputMode={challenge ? "text" : "numeric"}
            autoComplete={challenge ? "off" : "one-time-code"}
            autoCapitalize="off"
            autoCorrect="off"
            spellCheck={false}
            className="min-h-16 w-full rounded-xl bg-white px-4 text-4xl tracking-widest text-black"
          />
          <button type="submit" className="btn btn-primary w-full">
            {t("submit", lang)}
          </button>
        </form>
      )}
      <Announcer message={msg} />
    </section>
  );
}
