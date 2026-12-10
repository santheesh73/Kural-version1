import { vapidKey } from "./api";
import { b64urlToBuf } from "./webauthn";

/** A Web Push subscription for this browser, or undefined where it isn't possible: no
 *  push support, no service worker (dev build), permission refused, or no server key.
 *  Used by helper pairing and by reminders. */
export async function pushSubscription(): Promise<PushSubscriptionJSON | undefined> {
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
