import { useState } from "react";
import { devLogin, passkeySignIn } from "./api";
import { Feedback, btn, btnPrimary, reason } from "./screens/ui";

/** Admins and Forge members sign in with a passkey. The dev button exists only in a
 *  development build, and the API refuses dev sign-in outside development anyway. */
export function SignIn({ onDone }: { onDone: () => void }) {
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const go = async (fn: () => Promise<void>) => {
    setErr("");
    setBusy(true);
    try {
      await fn();
      onDone();
    } catch (e) {
      setErr(e instanceof DOMException ? "The passkey prompt was closed. Try again." : reason(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <main className="mx-auto max-w-md space-y-4 p-6">
      <h1 className="text-2xl font-bold">Kural Skill Forge</h1>
      <p>Sign in with the passkey on this device or your security key.</p>
      <button
        type="button"
        className={btnPrimary}
        disabled={busy}
        onClick={() => void go(passkeySignIn)}
      >
        Sign in with passkey
      </button>
      {import.meta.env.DEV && (
        <p>
          <button
            type="button"
            className={btn}
            disabled={busy}
            onClick={() => void go(() => devLogin())}
          >
            Dev sign-in (development only)
          </button>
        </p>
      )}
      <Feedback ok="" err={err} />
    </main>
  );
}
