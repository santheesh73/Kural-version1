import { createClient } from "./generated/api";

let token: string | null = null;

/** Error carrying the API's own (safe) refusal message, e.g. "a different admin must
 *  review this skill", so the admin sees *why* something was refused. */
export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

async function call<T>(path: string, init?: RequestInit, as?: "blob"): Promise<T> {
  const r = await fetch(`/api${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
  });
  if (!r.ok) {
    let detail = `HTTP ${r.status}`;
    try {
      const j = (await r.json()) as { detail?: unknown };
      if (typeof j.detail === "string") detail = j.detail;
    } catch {
      /* not JSON */
    }
    throw new ApiError(r.status, detail);
  }
  if (as === "blob") return (await r.blob()) as T;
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
export type Loc = Record<string, string>;
export interface RepairDetail extends RepairItem {
  run_id: string | null;
  old_locator: Loc | null;
  new_locator: Loc | null;
  evidence: {
    snapshot?: string;
    url_path?: string;
    check?: Record<string, unknown>;
  } | null;
  reviewed_at: string | null;
}
export interface AuditStatus {
  ok: boolean;
  events?: number;
  error?: string;
}
export interface Review {
  id: string;
  version: number;
  status: string;
  yaml: string;
  diff: string;
  hosts_missing_from_acl: string[];
  has_todo: boolean;
  you_are_author: boolean;
  solo_review_allowed: boolean;
}
export interface Recording {
  id: string;
  target_host: string;
  steps: number;
  status: string;
  draft_skill_id: string | null;
  created_at: string;
}
export interface Health {
  id: string;
  version: number;
  loads: boolean;
  hosts_missing_from_acl: string[];
  runs_7d: number;
  succeeded_7d: number;
  failed_7d: number;
  open_drifts: number;
}
export interface EvalRunRow {
  id: string;
  suite: string;
  git_sha: string | null;
  passed: boolean;
  metrics: Record<string, unknown>;
  created_at: string;
}
export interface Acl {
  current: string[];
  needed: string[];
  missing: string[];
}

const post = <T>(path: string, body?: unknown) =>
  call<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });
const sv = (id: string, v: number) => `/admin/skills/${encodeURIComponent(id)}/${v}`;

export const getSkills = () => call<SkillRow[]>("/admin/skills");
export const getRepairQueue = () => call<RepairItem[]>("/admin/repair-queue");
export const getRepairItem = (id: string) =>
  call<RepairDetail>(`/admin/repair-queue/${encodeURIComponent(id)}`);
export const getAudit = () => call<AuditStatus>("/admin/audit/verify");
export const getReview = (id: string, v: number) => call<Review>(`${sv(id, v)}/review`);
export const approveSkill = (id: string, v: number) =>
  post<{ status: string }>(`${sv(id, v)}/approve`);
export const rejectSkill = (id: string, v: number) =>
  post<{ status: string }>(`${sv(id, v)}/reject`);
export const retireSkill = (id: string, v: number) =>
  post<{ status: string }>(`${sv(id, v)}/retire`);
export const submitDraft = (yaml: string) =>
  post<{ id: string; version: number }>("/admin/skills/drafts", { yaml });
export const getRecordings = () => call<Recording[]>("/admin/forge/recordings");
export const uploadRecording = (rec: unknown) =>
  post<{ id: string; steps: number }>("/admin/forge/recordings", rec);
export const compileRecording = (id: string, skill_id: string, title_en: string) =>
  post<{ yaml: string }>(`/admin/forge/recordings/${encodeURIComponent(id)}/compile`, {
    skill_id,
    title_en,
  });
const rq = (id: string) => `/admin/repair-queue/${encodeURIComponent(id)}`;
export const proposeRepair = (id: string) => post<{ status: string }>(`${rq(id)}/propose`);
export const acceptRepair = (id: string) =>
  post<{ draft: { id: string; version: number } }>(`${rq(id)}/accept`);
export const dismissRepair = (id: string) => post<{ status: string }>(`${rq(id)}/dismiss`);
export const getHealth = () => call<Health[]>("/admin/health/skills");
export const getEvals = () => call<EvalRunRow[]>("/admin/evals");
export const getAcl = () => call<Acl>("/admin/acl");
