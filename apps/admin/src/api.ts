import { createClient } from "./generated/api";
import * as webauthn from "./webauthn";

/** The access token lives in memory only; the refresh token is an httpOnly cookie. */
let token: string | null = null;
export const signedIn = () => token !== null;

const DEVICE_KEY = "kural.admin.device"; // random per-browser key; the server keeps a hash
function deviceKey(): string {
  let k = localStorage.getItem(DEVICE_KEY);
  if (!k) {
    const b = crypto.getRandomValues(new Uint8Array(32));
    k = Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
    localStorage.setItem(DEVICE_KEY, k);
  }
  return k;
}
const csrfCookie = () =>
  document.cookie
    .split("; ")
    .find((c) => c.startsWith("kural_csrf="))
    ?.slice("kural_csrf=".length) ?? "";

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

async function send(path: string, init?: RequestInit, extra?: Record<string, string>) {
  return fetch(`/api${path}`, {
    ...init,
    credentials: "same-origin",
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...extra,
    },
  });
}

async function detailOf(r: Response): Promise<string> {
  try {
    const j = (await r.clone().json()) as { detail?: unknown };
    return typeof j.detail === "string" ? j.detail : "";
  } catch {
    return "";
  }
}

let refreshing: Promise<boolean> | null = null;
/** Rotate the refresh cookie for a new access token. One at a time: a second concurrent
 *  refresh would present an already-rotated token and the server would end the session. */
export function refresh(): Promise<boolean> {
  refreshing ??= (async () => {
    try {
      const r = await send(
        "/auth/refresh",
        { method: "POST" },
        {
          "X-Kural-Device": deviceKey(),
          "X-CSRF-Token": csrfCookie(),
        },
      );
      if (!r.ok) return false;
      token = ((await r.json()) as { access_token: string }).access_token;
      return true;
    } finally {
      refreshing = null;
    }
  })();
  return refreshing;
}

async function call<T>(path: string, init?: RequestInit, as?: "blob", retried = false): Promise<T> {
  const r = await send(path, init);
  if (r.status === 401 && !retried) {
    const d = await detailOf(r);
    // Sensitive actions (roles, review, signing) ask for the passkey again on this
    // session; anything else on 401 is an expired access token.
    if (d === "reauth_required" || d === "stepup_required") {
      await stepUp();
      return call<T>(path, init, as, true);
    }
    if (token && (await refresh())) return call<T>(path, init, as, true);
  }
  if (!r.ok) {
    throw new ApiError(r.status, (await detailOf(r)) || `HTTP ${r.status}`);
  }
  if (r.status === 204) return undefined as T;
  if (as === "blob") return (await r.blob()) as T;
  return (await r.json()) as T;
}

// Typed client generated from the API's OpenAPI schema (make gen-types).
export const client = createClient((method, path, body, as) =>
  call(path, { method, body: body === undefined ? undefined : JSON.stringify(body) }, as),
);

/** Sign in with a passkey (discoverable: the admin just touches the sensor). The API
 *  decides admin and Forge roles from the database, never from the client. */
export async function passkeySignIn(): Promise<void> {
  const o = await call<{ challenge_id: string; options: Record<string, unknown> }>(
    "/auth/passkey/login/options",
    { method: "POST" },
  );
  const credential = await webauthn.get(o.options);
  const r = await send(
    "/auth/passkey/login/verify",
    {
      method: "POST",
      body: JSON.stringify({ challenge_id: o.challenge_id, credential, device_label: "admin" }),
    },
    { "X-Kural-Device": deviceKey() },
  );
  if (!r.ok) throw new ApiError(r.status, (await detailOf(r)) || "passkey not accepted");
  token = ((await r.json()) as { access_token: string }).access_token;
}

/** Confirm it's still you with the passkey (needed to change roles, review, and — within
 *  a few minutes — to sign a skill). An SMS code never counts for signing. */
export async function stepUp(): Promise<void> {
  const o = await call<{ challenge_id: string; options: Record<string, unknown> }>(
    "/auth/reauth/options",
    { method: "POST" },
    undefined,
    true,
  );
  const credential = await webauthn.get(o.options);
  const r = await call<{ access_token: string }>(
    "/auth/reauth/verify",
    { method: "POST", body: JSON.stringify({ challenge_id: o.challenge_id, credential }) },
    undefined,
    true,
  );
  token = r.access_token;
}

/** Dev-only sign-in (the API refuses it outside development). */
export async function devLogin(display_name = "admin"): Promise<void> {
  const r = await call<{ access_token: string }>("/auth/dev-login", {
    method: "POST",
    body: JSON.stringify({ display_name, admin: true }),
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
  risk: Risk | null;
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

// ---------------------------------------------------------------- Forge community

export type ForgeRole = "contributor" | "reviewer" | "maintainer";
export type Lang = "ta" | "en" | "ml" | "te" | "kn";
export interface ForgeMe {
  handle: string | null;
  languages: Lang[];
  roles: string[];
  reputation: Record<string, number | null> | null;
}
export interface Member {
  user_id: string;
  handle: string;
  languages: Lang[];
  roles: ForgeRole[];
}
export interface SubmissionRow {
  id: string;
  skill_id: string;
  skill_version: number;
  author: string | null;
  status: string;
  needs_attention: boolean;
  you_are_author: boolean;
  created_at: string;
}
export interface RunReport {
  outcome: string;
  reason: string | null;
  step: string | null;
  extracted: Record<string, string>;
  write_target_found: boolean | null;
  blocked_hosts: string[];
}
export interface TestReport {
  passed: boolean;
  error?: string;
  control?: RunReport;
  drift_survived?: number;
  drift_total?: number;
  stops_before_writes?: boolean;
}
export interface Risk {
  hosts_added?: string[];
  hosts_removed?: string[];
  write_steps?: Record<string, string>[];
  risk_changes?: { step: string; from: string; to: string; direction: string }[];
  risk_lowered?: string[];
  write_steps_removed?: string[];
  lookup_steps_added?: string[];
  helper_dropped?: string[];
  helper_added?: string[];
  previous_unreadable?: boolean;
  secret_steps_added?: string[];
  secret_steps_removed?: string[];
  text_extracts_to_check?: string[];
  pii_spoken_in_full?: string[];
  first_version?: boolean;
  needs_attention?: boolean;
}
export interface ReviewRow {
  reviewer: string | null;
  verdict: string;
  checklist: Record<string, boolean>;
  minutes_confirmed: number | null;
  note: string;
  at: string;
}
export interface Submission {
  id: string;
  skill_id: string;
  skill_version: number;
  author: string | null;
  status: string;
  note: string;
  minutes_claimed: number;
  pii_findings: { kind: string; where: string; last4: string }[];
  risk: Risk;
  test_report: TestReport | null;
  reviews: ReviewRow[];
  you_are_author: boolean;
  created_at: string;
  yaml: string;
  diff: string;
  fixtures: { n: number; method: string; path: string; bytes: number }[];
  test_inputs: { slots: string[]; secret_steps: string[] };
}
export interface FixtureIn {
  method: "GET" | "POST";
  path: string;
  html: string;
}
export interface SubmissionIn {
  yaml: string;
  fixtures: FixtureIn[];
  test_inputs: { slots: Record<string, string>; secrets: Record<string, string> };
  note: string;
  minutes: number;
}
export const CHECKLIST = {
  tos_read: "The site's terms allow this kind of automation",
  official_domain: "Every host is the official site",
  no_personal_data: "Fixtures and test inputs are made up (no real person)",
  read_back_clear: "The confirmation says exactly what will be sent",
  tamil_checked: "The Tamil text is natural and correct",
  sandbox_checked: "I read the sandbox report and drift results",
} as const;
export type ChecklistKey = keyof typeof CHECKLIST;
export interface ReviewIn {
  verdict: "approve" | "changes" | "reject";
  checklist: Record<ChecklistKey, boolean>;
  minutes_confirmed: number | null;
  note: string;
}
export interface ReportRow {
  id: string;
  skill_id: string;
  skill_version: number | null;
  reason: string;
  status: string;
  resolution: string | null;
  created_at: string;
}
export interface Candidate {
  text: string;
  text_sha: string;
  suggested: boolean;
  approvals: number;
  rejected: boolean;
}
export interface TranslationEntry {
  entry: string;
  status: string;
  critical: boolean;
  needed: number;
  candidates: Candidate[];
}

const put = <T>(path: string, body: unknown) =>
  call<T>(path, { method: "PUT", body: JSON.stringify(body) });
const sub = (id: string) => `/forge/submissions/${encodeURIComponent(id)}`;

export const getForgeMe = () => call<ForgeMe>("/forge/me");
export const getMembers = () => call<Member[]>("/forge/members");
export const setMember = (user_id: string, m: Omit<Member, "user_id">) =>
  put<null>(`/forge/members/${encodeURIComponent(user_id)}`, m);
export const getHoursCsv = () => call<Blob>("/forge/me/hours.csv", undefined, "blob");
export const getSubmissions = () => call<SubmissionRow[]>("/forge/submissions");
export const getSubmission = (id: string) => call<Submission>(sub(id));
export const submitSkill = (b: SubmissionIn) => post<Submission>("/forge/submissions", b);
export const withdrawSubmission = (id: string) => post<null>(`${sub(id)}/withdraw`);
export const reviewSubmission = (id: string, b: ReviewIn) =>
  post<Submission>(`${sub(id)}/reviews`, b);
export const signSubmission = (id: string, approve_hosts: string[]) =>
  post<Submission>(`${sub(id)}/sign`, { approve_hosts });
export const pullSkill = (skill_id: string, reason: string) =>
  post<{ retired_versions: number }>(`/forge/skills/${encodeURIComponent(skill_id)}/pull`, {
    reason,
  });
export const getReports = () => call<ReportRow[]>("/forge/reports");
export const resolveReport = (id: string, resolution: string) =>
  post<null>(`/forge/reports/${encodeURIComponent(id)}/resolve`, { resolution });
export const getTranslations = (lang: Lang) =>
  call<TranslationEntry[]>(`/forge/translations/${lang}`);
export const reviewTranslation = (
  lang: Lang,
  b: { entry: string; text_sha: string; verdict: "approve" | "reject" | "suggest"; text?: string },
) => post<null>(`/forge/translations/${lang}/reviews`, b);
export const exportTranslations = (lang: Lang) =>
  call<Record<string, unknown>>(`/forge/translations/${lang}/export`);

// ---- explore runs and accessibility reports (docs/explore-mode.md, docs/a11y-reports.md)
export interface ExploreRunRow {
  id: string;
  origin: string;
  topics: string[];
  status: string;
  steps: { path: string; via: string }[];
  facts: { name: string; type: string; value: string }[];
  refused: number;
  report_id: string | null;
  created_at: string;
}
export interface A11yRow {
  id: string;
  host: string;
  url_path: string;
  trigger: string;
  skill_id: string | null;
  axe_ran: boolean;
  issues: number;
  created_at: string;
}
export interface A11yViolation {
  rule: string;
  impact: string;
  wcag: string[];
  help: string;
  help_url: string;
  count: number;
}
export interface A11yDetail extends Omit<A11yRow, "issues"> {
  violations: A11yViolation[];
  markdown: string;
}
const rep = (id: string) => `/admin/a11y-reports/${encodeURIComponent(id)}`;
export const getExploreRuns = () => call<ExploreRunRow[]>("/admin/explore/runs");
export const getExploreDraft = (id: string) =>
  call<{ yaml: string }>(`/admin/explore/runs/${encodeURIComponent(id)}/draft`);
export const getA11yReports = () => call<A11yRow[]>("/admin/a11y-reports");
export const getA11yReport = (id: string) => call<A11yDetail>(rep(id));
export const exportA11yReport = (id: string, format: "md" | "html" | "pdf") =>
  call<Blob>(`${rep(id)}/export?format=${format}`, undefined, "blob");
