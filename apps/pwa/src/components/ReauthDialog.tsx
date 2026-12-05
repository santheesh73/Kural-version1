import { useRef, useState } from "react";
import { otpRequest, reauthOtp, reauthPasskey } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useFocusTrap } from "../lib/focusTrap";
import { t } from "../lib/i18n";
import { useSettings } from "../lib/settings";
import { supported as passkeySupported } from "../lib/webauthn";

/** Shown when the server answers "reauth_required" for a sensitive change. The user
 *  proves it's them again (passkey, or a phone code); the change is then retried once. */
export function ReauthDialog() {
  const { reauthPending, me } = useAuth();
  if (!reauthPending) return null;
  return <Inner done={reauthPending} hasPhone={!!me?.has_otp_phone} />;
}

function Inner({ done, hasPhone }: { done: (ok: boolean) => void; hasPhone: boolean }) {
  const { prefs } = useSettings();
  const lang = prefs.lang;
  const ref = useRef<HTMLDivElement>(null);
  const first = useRef<HTMLButtonElement>(null);
  const onKeyDown = useFocusTrap(ref, first, () => done(false));
  const [phone, setPhone] = useState("");
  const [code, setCode] = useState("");
  const [sent, setSent] = useState(false);
  const [msg, setMsg] = useState("");

  const attempt = async (fn: () => Promise<void>) => {
    try {
      await fn();
      done(true);
    } catch {
      setMsg(t("signInFailed", lang));
    }
  };

  return (
    <div className="fixed inset-0 flex items-center justify-center overflow-y-auto bg-black/90 p-4">
      {/* eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions */}
      <div
        ref={ref}
        role="dialog"
        aria-modal="true"
        aria-labelledby="reauth-title"
        aria-describedby="reauth-intro"
        onKeyDown={onKeyDown}
        className="w-full max-w-xl space-y-6 rounded-3xl border-4 border-yellow-300 bg-black p-6"
      >
        <h2 id="reauth-title" className="text-3xl font-bold">
          {t("reauthTitle", lang)}
        </h2>
        <p id="reauth-intro" className="text-xl">
          {t("reauthIntro", lang)}
        </p>
        {passkeySupported() && (
          <button
            ref={first}
            type="button"
            className="btn btn-primary w-full"
            onClick={() => void attempt(reauthPasskey)}
          >
            {t("usePasskey", lang)}
          </button>
        )}
        {hasPhone && (
          <form
            className="space-y-3"
            onSubmit={(e) => {
              e.preventDefault();
              if (!sent) {
                void otpRequest(phone).then(() => {
                  setSent(true);
                  setMsg(t("codeSent", lang));
                });
              } else void attempt(() => reauthOtp(phone, code));
            }}
          >
            <label className="block text-xl">
              {t("phone", lang)}
              <input
                value={phone}
                onChange={(e) => setPhone(e.target.value)}
                inputMode="tel"
                autoComplete="tel"
                className="mt-1 min-h-12 w-full rounded-xl bg-white px-3 text-xl text-black"
              />
            </label>
            {sent && (
              <label className="block text-xl">
                {t("code", lang)}
                <input
                  value={code}
                  onChange={(e) => setCode(e.target.value)}
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  className="mt-1 min-h-12 w-full rounded-xl bg-white px-3 text-xl text-black"
                />
              </label>
            )}
            <button type="submit" className="btn btn-secondary w-full">
              {sent ? t("verify", lang) : t("sendCode", lang)}
            </button>
          </form>
        )}
        <p role="status" className="min-h-8 text-xl">
          {msg}
        </p>
        <button type="button" className="btn btn-secondary w-full" onClick={() => done(false)}>
          {t("cancel", lang)}
        </button>
      </div>
    </div>
  );
}
