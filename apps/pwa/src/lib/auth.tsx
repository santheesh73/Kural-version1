import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import type { MeView } from "../generated/api";
import { me as fetchMe, ReauthRequired } from "./api";
import { onAuthChange, refresh } from "./session";

type Status = "loading" | "signed_out" | "signed_in";

interface Ctx {
  status: Status;
  me: MeView | null;
  /** Reload /me (e.g. after granting consent). */
  reload: () => Promise<void>;
  /** Run a sensitive change; if the server wants a fresh passkey/OTP check, ask for it
   *  and retry once. */
  withReauth: <T>(fn: () => Promise<T>) => Promise<T>;
  reauthPending: ((ok: boolean) => void) | null;
}

const AuthCtx = createContext<Ctx>({
  status: "loading",
  me: null,
  reload: async () => {},
  withReauth: (fn) => fn(),
  reauthPending: null,
});

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<Status>("loading");
  const [me, setMe] = useState<MeView | null>(null);
  const [reauthPending, setReauthPending] = useState<((ok: boolean) => void) | null>(null);

  const reload = useCallback(async () => {
    try {
      setMe(await fetchMe());
      setStatus("signed_in");
    } catch {
      setMe(null);
      setStatus("signed_out");
    }
  }, []);

  useEffect(() => {
    // On load: the access token is memory-only, so restore it from the refresh cookie.
    void refresh().then((ok) => (ok ? reload() : setStatus("signed_out")));
    return onAuthChange((inNow) => {
      if (inNow) void reload();
      else {
        setMe(null);
        setStatus("signed_out");
      }
    });
  }, [reload]);

  const withReauth = useCallback(async <T,>(fn: () => Promise<T>): Promise<T> => {
    try {
      return await fn();
    } catch (e) {
      if (!(e instanceof ReauthRequired)) throw e;
      const ok = await new Promise<boolean>((resolve) => setReauthPending(() => resolve));
      setReauthPending(null);
      if (!ok) throw e;
      return fn();
    }
  }, []);

  return (
    <AuthCtx.Provider value={{ status, me, reload, withReauth, reauthPending }}>
      {children}
    </AuthCtx.Provider>
  );
}

export const useAuth = () => useContext(AuthCtx);
