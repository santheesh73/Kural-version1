import { useState } from "react";
import { Announcer } from "../components/Announcer";
import { devLogin, otpRequest, otpVerify, signIn, signUp } from "../lib/api";
import { t } from "../lib/i18n";
import { useSettings } from "../lib/settings";
import { speak } from "../lib/speech";
import { supported as passkeySupported } from "../lib/webauthn";

// The dev sign-in button exists only in dev builds (the API also refuses it outside dev).
const DEV = import.meta.env.DEV || import.meta.env.VITE_DEV_LOGIN === "1";

/** Onboarding: pick a language, then create a passkey (new) or sign in (passkey, or a
 *  one-time code to a registered phone). No passwords anywhere. */
export function Welcome() {
  const { prefs, setPrefs } = useSettings();
  const lang = prefs.lang;
  const [name, setName] = useState("");
  const [mode, setMode] = useState<"start" | "otp">("start");
  const [phone, setPhone] = useState("");
  const [code, setCode] = useState("");
  const [sent, setSent] = useState(false);
  const [msg, setMsg] = useState("");
  const canPasskey = passkeySupported();

  const say = (m: string) => {
    setMsg(m);
    speak(m, lang, prefs.rate, { server: prefs.serverVoice });
  };
  const attempt = async (fn: () => Promise<void>) => {
    try {
      await fn(); // success flips the auth state; the router moves on by itself
    } catch {
      say(t("signInFailed", lang));
    }
  };

  return (
    <section aria-labelledby="welcome-title" className="space-y-8">
      <h1 id="welcome-title" className="text-4xl font-black">
        {t("welcome", lang)}
      </h1>
      <p className="text-2xl">{t("welcomeIntro", lang)}</p>

      <fieldset className="space-y-2">
        <legend className="text-2xl font-bold">{t("chooseLanguage", lang)}</legend>
        <div className="grid grid-cols-2 gap-4">
          {(["ta", "en"] as const).map((l) => (
            <button
              key={l}
              type="button"
              lang={l}
              aria-pressed={lang === l}
              className={`btn ${lang === l ? "btn-primary" : "btn-secondary"}`}
              onClick={() => setPrefs({ ...prefs, lang: l })}
            >
              {l === "ta" ? "தமிழ்" : "English"}
            </button>
          ))}
        </div>
      </fieldset>

      {mode === "start" && (
        <>
          {!canPasskey && <p className="text-xl">{t("noPasskeySupport", lang)}</p>}
          {canPasskey && (
            <form
              className="space-y-3"
              onSubmit={(e) => {
                e.preventDefault();
                if (name.trim()) void attempt(() => signUp(name.trim(), lang));
              }}
            >
              <label htmlFor="display-name" className="block text-2xl">
                {t("yourName", lang)}
              </label>
              <input
                id="display-name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                autoComplete="nickname"
                maxLength={64}
                required
                className="min-h-12 w-full rounded-xl bg-white px-3 text-xl text-black"
              />
              <p id="passkey-help" className="text-lg">
                {t("passkeyHelp", lang)}
              </p>
              <button
                type="submit"
                aria-describedby="passkey-help"
                className="btn btn-primary w-full"
              >
                {t("createPasskey", lang)}
              </button>
            </form>
          )}
          <div className="grid gap-4">
            {canPasskey && (
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => void attempt(signIn)}
              >
                {t("haveAccount", lang)}
              </button>
            )}
            <button type="button" className="btn btn-secondary" onClick={() => setMode("otp")}>
              {t("useCode", lang)}
            </button>
            {DEV && (
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => void attempt(() => devLogin(name.trim() || "dev"))}
              >
                {t("devSignIn", lang)}
              </button>
            )}
          </div>
        </>
      )}

      {mode === "otp" && (
        <form
          className="space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            if (!sent) {
              // The server always says "accepted": whether a number is registered is never revealed.
              void otpRequest(phone)
                .then(() => {
                  setSent(true);
                  say(t("codeSent", lang));
                })
                .catch(() => say(t("connectionError", lang)));
            } else void attempt(() => otpVerify(phone, code));
          }}
        >
          <label htmlFor="otp-phone" className="block text-2xl">
            {t("phone", lang)}
          </label>
          <input
            id="otp-phone"
            value={phone}
            onChange={(e) => setPhone(e.target.value)}
            inputMode="tel"
            autoComplete="tel"
            required
            className="min-h-12 w-full rounded-xl bg-white px-3 text-xl text-black"
          />
          {sent && (
            <>
              <label htmlFor="otp-code" className="block text-2xl">
                {t("code", lang)}
              </label>
              <input
                id="otp-code"
                value={code}
                onChange={(e) => setCode(e.target.value)}
                inputMode="numeric"
                autoComplete="one-time-code"
                required
                className="min-h-12 w-full rounded-xl bg-white px-3 text-xl text-black"
              />
            </>
          )}
          <button type="submit" className="btn btn-primary w-full">
            {sent ? t("verify", lang) : t("sendCode", lang)}
          </button>
          <button
            type="button"
            className="btn btn-secondary w-full"
            onClick={() => setMode("start")}
          >
            {t("cancel", lang)}
          </button>
        </form>
      )}
      <Announcer message={msg} />
    </section>
  );
}
