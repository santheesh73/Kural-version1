import { createClient, type StartRunResponse } from "../generated/api";
import type { Bilingual, Receipt, RunEvent } from "../generated/contracts";

const BASE = "/api";
let token: string | null = sessionStorage.getItem("kural.session");

export function setToken(t: string) {
  token = t;
  sessionStorage.setItem("kural.session", t);
}
export const hasToken = () => token !== null;

async function call<T>(path: string, init?: RequestInit, as?: "blob"): Promise<T> {
  const r = await fetch(BASE + path, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
  });
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  if (as === "blob") return (await r.blob()) as T; // e.g. /voice/tts audio
  return (r.status === 204 ? undefined : await r.json()) as T;
}

// Typed client generated from the API's OpenAPI schema (make gen-types).
export const client = createClient((method, path, body, as) =>
  call(path, { method, body: body === undefined ? undefined : JSON.stringify(body) }, as),
);

// "Stop" at any point: the executor checks before every action and no token is
// minted afterwards.
export const cancelRun = (runId: string) => client.cancelRun(runId);

export async function devLogin(): Promise<void> {
  const r = await call<{ access_token: string }>("/auth/dev-login", {
    method: "POST",
    body: JSON.stringify({ display_name: "dev" }),
  });
  setToken(r.access_token);
}

export type StartResult = StartRunResponse;

// Starts a run, or answers Kural's question when `dialogId` is set (one question at a
// time: saved-value offer, missing detail, "did you mean ...?").
export const startRun = (utterance: string, lang: "ta" | "en", dialogId?: string) =>
  client.startRun({ utterance, lang, ...(dialogId ? { dialog_id: dialogId } : {}) });

export const confirmStep = (runId: string, stepId: string, utterance: string) =>
  call<{ confirmed: boolean; status: string; say?: Bilingual }>(
    `/runs/${runId}/steps/${stepId}/confirm`,
    { method: "POST", body: JSON.stringify({ utterance }) },
  );

// The secret is sent once, directly; callers must clear their copy right after.
export const submitSecret = (runId: string, stepId: string, value: string) =>
  call<undefined>(`/runs/${runId}/steps/${stepId}/secret`, {
    method: "POST",
    body: JSON.stringify({ value }),
  });

export const listReceipts = () => call<Receipt[]>("/receipts");
export const replay = (runId: string) => call<{ say: Bilingual }>(`/receipts/${runId}/replay`);

export function openEvents(runId: string, onEvent: (e: RunEvent) => void): () => void {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  // Token goes in the subprotocol header, not the URL (keeps it out of access logs).
  const ws = new WebSocket(`${proto}://${location.host}${BASE}/runs/${runId}/events`, [
    "kural.bearer",
    token ?? "",
  ]);
  ws.onmessage = (m) => onEvent(JSON.parse(String(m.data)) as RunEvent);
  return () => ws.close();
}
