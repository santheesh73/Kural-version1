import {
  createClient,
  type DocumentView,
  type FormDraft,
  type FormView,
  type ReminderOffer,
  type ReminderSettings,
  type ReminderSettingsView,
  type ReminderView,
  type StartRunResponse,
} from "../generated/api";
import type { Bilingual, Receipt, RunEvent } from "../generated/contracts";
import { accessToken, authHeaders, refresh, setAccess } from "./session";
import * as webauthn from "./webauthn";

const BASE = "/api";

/** The server wants a fresh passkey/OTP check before this change (sensitive action). */
export class ReauthRequired extends Error {
  constructor() {
    super("reauth_required");
  }
}
export class HttpError extends Error {
  constructor(public status: number) {
    super(`HTTP ${status}`);
  }
}

async function send(path: string, init: RequestInit, extra: Record<string, string>) {
  const token = accessToken();
  return fetch(BASE + path, {
    ...init,
    credentials: "same-origin",
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...extra,
    },
  });
}

/** Authenticated call. On 401 the access token is refreshed once (serialised) and the
 *  call retried; "reauth_required" surfaces as ReauthRequired for the UI to handle. */
export async function call<T>(
  path: string,
  init: RequestInit = {},
  as?: "blob",
  extra: Record<string, string> = {},
): Promise<T> {
  let r = await send(path, init, extra);
  if (r.status === 401) {
    const detail = await r
      .clone()
      .json()
      .then((b: { detail?: string }) => b.detail)
      .catch(() => undefined);
    if (detail === "reauth_required") throw new ReauthRequired();
    if (await refresh()) r = await send(path, init, extra);
  }
  if (!r.ok) throw new HttpError(r.status);
  if (as === "blob") return (await r.blob()) as T; // e.g. /voice/tts audio
  return (
    r.status === 204 || r.status === 202 ? await r.json().catch(() => undefined) : await r.json()
  ) as T;
}

// Typed client generated from the API's OpenAPI schema (make gen-types).
export const client = createClient((method, path, body, as) =>
  call(path, { method, body: body === undefined ? undefined : JSON.stringify(body) }, as),
);

// ------------------------------------------------------------------ auth

const post = (path: string, body: unknown, extra: Record<string, string> = {}) =>
  call<Record<string, unknown>>(
    path,
    { method: "POST", body: JSON.stringify(body) },
    undefined,
    extra,
  );

function adopt(r: Record<string, unknown>): void {
  setAccess(String(r.access_token));
}

const label = () => (navigator.userAgent.includes("Mobile") ? "phone" : "computer");

/** New account: create a passkey (PIN / fingerprint / face on this device). */
export async function signUp(displayName: string, lang: "ta" | "en"): Promise<void> {
  const o = await post("/auth/passkey/register/options", { display_name: displayName });
  const credential = await webauthn.create(o.options as Record<string, unknown>);
  adopt(
    await post(
      "/auth/passkey/register/verify",
      {
        challenge_id: o.challenge_id,
        credential,
        display_name: displayName,
        device_label: label(),
        lang,
      },
      authHeaders(),
    ),
  );
}

/** Sign in with a passkey already on this device (no username needed). */
export async function signIn(): Promise<void> {
  const o = await post("/auth/passkey/login/options", {});
  const credential = await webauthn.get(o.options as Record<string, unknown>);
  adopt(
    await post(
      "/auth/passkey/login/verify",
      { challenge_id: o.challenge_id, credential, device_label: label() },
      authHeaders(),
    ),
  );
}

/** OTP fallback: always "accepted" (the server never says whether a number exists). */
export const otpRequest = (phone: string) => post("/auth/otp/request", { phone });
export async function otpVerify(phone: string, code: string): Promise<void> {
  adopt(await post("/auth/otp/verify", { phone, code, device_label: label() }, authHeaders()));
}

/** Fresh check before a sensitive change (profile, devices, delete account). */
export async function reauthPasskey(): Promise<void> {
  const o = await post("/auth/reauth/options", {});
  const credential = await webauthn.get(o.options as Record<string, unknown>);
  adopt(await post("/auth/reauth/verify", { challenge_id: o.challenge_id, credential }));
}
export async function reauthOtp(phone: string, code: string): Promise<void> {
  adopt(await post("/auth/reauth/otp", { phone, code }));
}

export async function signOut(): Promise<void> {
  try {
    await call("/auth/logout", { method: "POST" }, undefined, authHeaders());
  } finally {
    setAccess(null);
  }
}

/** Dev/test only (the API answers 404 in prod). */
export async function devLogin(name = "dev"): Promise<void> {
  adopt(await post("/auth/dev-login", { display_name: name }));
}

// ------------------------------------------------------------------ account

export const me = () => client.me();
export const consentState = () => client.getConsent();
export const grantConsent = (version: string, channel: "voice" | "touch" | "text") =>
  client.grantConsent({ version, channel });
export const withdrawConsent = () => client.withdrawConsent();
export const listDevices = () => client.devices();
export const revokeDevice = (id: string) => client.revokeDevice(id);
export const listProfile = () => client.getProfile();
export const setProfile = (field: string, value: string) => client.putProfile(field, { value });
export const deleteProfile = (field: string) => client.deleteProfile(field);
export const setOtpPhone = (phone: string) => client.setOtpPhone({ phone });
// v2 channels: links never carry the number, only its last 4 digits.
export const listChannels = () => client.myChannels();
export const linkCode = (channel: "whatsapp" | "phone") => client.linkCode({ channel });
export const unlinkChannel = (id: string) => client.unlink(id);
export const continueInApp = (link: string) => client.continueInApp({ link });
export const phonePinStatus = () => client.pinStatus();
export const setPhonePin = (pin: string) => client.setPin({ pin });
// ------------------------------------------------------------------ documents (v2)
export type { DocumentView };
export const listDocuments = () => client.listDocuments();
export const uploadDocument = (content_b64: string, source: "upload" | "photo") =>
  client.upload({ content_b64, source });
export const getDocument = (id: string) => client.getDocument(id);
export const deleteDocument = (id: string) => client.deleteDocument(id);

// ------------------------------------------------------------------ form copilot (v2)
// Answers are checked by the signed skill's rules on the server. "Fill the form" only
// creates a run: nothing is sent until the Guard has read the whole form back.
export type { FormDraft, FormView };
export const listForms = () => client.listDrafts();
export const startForm = (skill_id: string, lang: "ta" | "en") =>
  client.startForm({ skill_id, lang });
export const getForm = (id: string) => client.getForm(id);
export const answerForm = (id: string, value: string) => client.answer(id, { value });
export const sayToForm = (id: string, value: string) => client.say(id, { value });
export const formBack = (id: string) => client.back(id);
export const formSkip = (id: string) => client.skip(id);
export const formChange = (id: string, field: string) => client.change(id, { field });
export const formAttach = (id: string, content_b64: string) => client.attach(id, { content_b64 });
export const submitForm = (id: string) => client.submit(id);
export const discardForm = (id: string) => client.discard(id);

// ------------------------------------------------------------------ reminders (v2)
// The due date is never sent from here: the server reads it from the run's receipt or
// the document's facts, so a page or a client can't plant one.
export type { ReminderOffer, ReminderSettings, ReminderSettingsView, ReminderView };
export const runStatus = (id: string) => client.runStatus(id);
/** Report a skill that misbehaved: a fixed reason only (free text could carry personal
 *  data); the skill comes from the user's own run on the server side of the lookup. */
export const reportSkill = (
  skill_id: string,
  reason: "wrong_answer" | "unsafe" | "broken" | "other",
) => client.forgeReport(skill_id, { reason });
export const reminderOffer = (source_kind: "run" | "document", source_id: string) =>
  client.reminderOffer({ source_kind, source_id });
export const createReminder = (
  source_kind: "run" | "document",
  source_id: string,
  days_before?: number,
) => client.createReminder({ source_kind, source_id, days_before });
export const listReminders = () => client.listReminders();
export const cancelReminder = (id: string) => client.cancelReminder(id);
export const stopAllReminders = () => client.stopAllReminders();
export const reminderSettings = () => client.reminderSettings();
export const saveReminderSettings = (s: ReminderSettings) => client.saveReminderSettings(s);
export const setSafeWord = (word: string) => client.setSafeWord({ word });
export const setReminderPush = (subscription: PushSubscriptionJSON) =>
  client.setReminderPush({ subscription: subscription as Record<string, unknown> });
export const clearReminderPush = () => client.clearReminderPush();
export const deleteAccount = () => client.deleteAccount({ confirm: true });
// ------------------------------------------------------------------ helper (guardian)

export interface Said {
  status: string;
  say?: Bilingual;
}
export const getGuardian = () => client.getGuardian();
export const guardianActivity = () => client.activity();
export const pairGuardian = (helperContact: string) =>
  call<{ guardian_id: string; pairing_code: string; say: Bilingual }>("/guardians/pair", {
    method: "POST",
    body: JSON.stringify({ helper_contact: helperContact }),
  });
const answer = (utterance: string, confidence?: number | null) =>
  JSON.stringify(
    confidence != null ? { utterance, spoken: true, confidence } : { utterance, spoken: false },
  );
export const confirmGuardian = (id: string, utterance: string, confidence?: number | null) =>
  call<Said>(`/guardians/${id}/confirm`, { method: "POST", body: answer(utterance, confidence) });
export const revokeGuardian = (id: string, utterance: string, confidence?: number | null) =>
  call<Said>(`/guardians/${id}/revoke`, { method: "POST", body: answer(utterance, confidence) });
export const askHelperForSecret = (runId: string, stepId: string) =>
  call<Said>(`/runs/${runId}/steps/${stepId}/secret/helper`, { method: "POST" });

// Helper-side calls: no account; authorised only by a ticket or a signed link token,
// which is always sent in a POST body/header (never in a URL).
export const helperPairStart = (phone: string, code: string) =>
  client.helperPairStart({ phone, code });
export const helperPairVerify = (ticket: string, otp: string, push?: PushSubscriptionJSON) =>
  client.helperPairVerify({
    ticket,
    otp,
    ...(push ? { push: push as Record<string, unknown> } : {}),
  });
export const vapidKey = () => client.vapid();
export const viewLink = (token: string, kind: "approve" | "secret") =>
  client.viewLink({ token, kind });
export const decideLink = (token: string, decision: "approve" | "deny") =>
  client.decide({ token, decision });
export async function helperSecret(
  runId: string,
  stepId: string,
  token: string,
  value: string,
): Promise<void> {
  const r = await fetch(`${BASE}/runs/${runId}/steps/${stepId}/secret`, {
    method: "POST",
    credentials: "omit",
    headers: { "Content-Type": "application/json", "X-Guardian-Link": token },
    body: JSON.stringify({ value }),
  });
  if (!r.ok) throw new HttpError(r.status);
}

// ------------------------------------------------------------------ runs

// "Stop" at any point: the executor checks before every action and no token is
// minted afterwards.
export const cancelRun = (runId: string) => client.cancelRun(runId);

export type StartResult = StartRunResponse;

// Starts a run, or answers Kural's question when `dialogId` is set (one question at a
// time: saved-value offer, missing detail, "did you mean ...?").
export const startRun = (
  utterance: string,
  lang: "ta" | "en",
  dialogId?: string,
  confidence?: number | null,
) =>
  client.startRun({
    utterance,
    lang,
    ...(dialogId ? { dialog_id: dialogId } : {}),
    ...(confidence != null ? { confidence } : {}),
  });

export const confirmStep = (
  runId: string,
  stepId: string,
  utterance: string,
  spoken?: { confidence: number | null },
) =>
  call<{ confirmed: boolean; status: string; say?: Bilingual }>(
    `/runs/${runId}/steps/${stepId}/confirm`,
    {
      method: "POST",
      body: JSON.stringify(
        spoken
          ? { utterance, spoken: true, confidence: spoken.confidence ?? undefined }
          : { utterance },
      ),
    },
  );

// The secret is sent once, directly; callers must clear their copy right after.
export const submitSecret = (runId: string, stepId: string, value: string) =>
  call<undefined>(`/runs/${runId}/steps/${stepId}/secret`, {
    method: "POST",
    body: JSON.stringify({ value }),
  });

export const listReceipts = () => call<Receipt[]>("/receipts");
export const replay = (runId: string) => call<{ say: Bilingual }>(`/receipts/${runId}/replay`);

/** Server text-to-speech (numbers rewritten for listening). */
export const tts = (text: string, lang: "ta" | "en", rate: number, spellOut = false) =>
  call<Blob>(
    "/voice/tts",
    { method: "POST", body: JSON.stringify({ text, lang, rate, spell_out: spellOut }) },
    "blob",
  );

function wsUrl(path: string): string {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  return `${proto}://${location.host}${BASE}${path}`;
}

/** Token goes in the subprotocol header, never the URL (keeps it out of access logs). */
export function socket(path: string): WebSocket {
  return new WebSocket(wsUrl(path), ["kural.bearer", accessToken() ?? ""]);
}

export function openEvents(runId: string, onEvent: (e: RunEvent) => void): () => void {
  let closed = false;
  let ws: WebSocket;
  const connect = (retry: boolean) => {
    ws = socket(`/runs/${runId}/events`);
    ws.onmessage = (m) => onEvent(JSON.parse(String(m.data)) as RunEvent);
    ws.onclose = (e) => {
      // 4401 = token expired mid-run: refresh once and reconnect (events replay by seq).
      if (!closed && retry && e.code === 4401) void refresh().then((ok) => ok && connect(false));
    };
  };
  connect(true);
  return () => {
    closed = true;
    ws.close();
  };
}
