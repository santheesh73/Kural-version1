/**
 * Session handling (phase 4 API):
 * - the 15-min access token lives in memory only (never localStorage/sessionStorage);
 * - the refresh token is an httpOnly SameSite=Strict cookie the page can't read;
 * - refresh needs the readable `kural_csrf` cookie echoed in `X-CSRF-Token` and this
 *   device's random key in `X-Kural-Device` (the server stores only its hash);
 * - refreshes are serialised across tabs (Web Locks) and within a tab (one promise),
 *   because a second concurrent refresh would present a rotated token and the server
 *   would (correctly) revoke the whole session family.
 */

const DEVICE_KEY = "kural.device"; // random per-browser key; not a secret on its own
const BASE = "/api";

let access: string | null = null;
let inflight: Promise<boolean> | null = null;
const listeners = new Set<(signedIn: boolean) => void>();

export function deviceKey(): string {
  let k = localStorage.getItem(DEVICE_KEY);
  if (!k || k.length < 22) {
    const b = new Uint8Array(32);
    crypto.getRandomValues(b);
    k = btoa(String.fromCharCode(...b))
      .replace(/\+/g, "-")
      .replace(/\//g, "_")
      .replace(/=+$/, "");
    localStorage.setItem(DEVICE_KEY, k);
  }
  return k;
}

export const accessToken = () => access;
export const signedIn = () => access !== null;

export function onAuthChange(fn: (signedIn: boolean) => void): () => void {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

export function setAccess(token: string | null): void {
  const was = access !== null;
  access = token;
  if (was !== (token !== null)) listeners.forEach((fn) => fn(token !== null));
}

function csrfCookie(): string {
  const m = document.cookie.match(/(?:^|;\s*)kural_csrf=([^;]+)/);
  return m?.[1] ? decodeURIComponent(m[1]) : "";
}

export function authHeaders(): Record<string, string> {
  return { "X-Kural-Device": deviceKey(), "X-CSRF-Token": csrfCookie() };
}

async function doRefresh(): Promise<boolean> {
  if (!csrfCookie()) {
    setAccess(null);
    return false;
  }
  const r = await fetch(`${BASE}/auth/refresh`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...authHeaders() },
    credentials: "same-origin",
  });
  if (!r.ok) {
    setAccess(null);
    return false;
  }
  setAccess(((await r.json()) as { access_token: string }).access_token);
  return true;
}

/** Get a fresh access token from the refresh cookie. Single-flight per tab and,
 *  where the browser supports Web Locks, across tabs. */
export function refresh(): Promise<boolean> {
  if (inflight) return inflight;
  const locks = (navigator as Navigator & { locks?: LockManager }).locks;
  const run = locks ? (async () => await locks.request("kural.refresh", doRefresh))() : doRefresh();
  inflight = run.finally(() => {
    inflight = null;
  });
  return inflight;
}
