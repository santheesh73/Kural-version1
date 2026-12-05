import { createClient } from "./generated/api";

let token: string | null = null;

async function call<T>(path: string, init?: RequestInit, as?: "blob"): Promise<T> {
  const r = await fetch(`/api${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
  });
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  if (as === "blob") return (await r.blob()) as T; // e.g. /voice/tts audio
  return (await r.json()) as T;
}

// Typed client generated from the API's OpenAPI schema (make gen-types).
export const client = createClient((method, path, body, as) =>
  call(path, { method, body: body === undefined ? undefined : JSON.stringify(body) }, as),
);

export async function devLogin(): Promise<void> {
  // Dev-only admin login. Production: passkeys (/auth/passkey/*) + admin role.
  const r = await call<{ access_token: string }>("/auth/dev-login", {
    method: "POST",
    body: JSON.stringify({ display_name: "admin", admin: true }),
  });
  token = r.access_token;
}

export interface SkillRow {
  id: string;
  version: number;
  status: string;
  signature_valid: boolean;
  published_at: string | null;
}
export interface RepairItem {
  id: string;
  skill_id: string;
  skill_version: number;
  step_id: string;
  reason: string;
  status: string;
  created_at: string;
}
export interface AuditStatus {
  ok: boolean;
  events?: number;
  error?: string;
}

export const getSkills = () => call<SkillRow[]>("/admin/skills");
export const getRepairQueue = () => call<RepairItem[]>("/admin/repair-queue");
export const getAudit = () => call<AuditStatus>("/admin/audit/verify");
