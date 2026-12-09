import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { configureAxe } from "vitest-axe";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";
import * as api from "./api";

const axe = configureAxe({ rules: { "color-contrast": { enabled: false } } });

vi.mock("./api", () => {
  class ApiError extends Error {
    constructor(
      public status: number,
      message: string,
    ) {
      super(message);
    }
  }
  return {
    ApiError,
    getSkills: vi.fn(async () => [
      {
        id: "practice_bill_status",
        version: 1,
        status: "published",
        signature_valid: true,
        published_at: null,
      },
      {
        id: "practice_bill_status",
        version: 2,
        status: "review",
        signature_valid: false,
        published_at: null,
      },
      {
        id: "evil_skill",
        version: 1,
        status: "published",
        signature_valid: false,
        published_at: null,
      },
    ]),
    getReview: vi.fn(async () => ({
      id: "practice_bill_status",
      version: 2,
      status: "review",
      yaml: "id: practice_bill_status\n",
      diff: "--- v1\n+++ v2\n-version: 1\n+version: 2\n",
      hosts_missing_from_acl: [],
      has_todo: false,
      you_are_author: true,
      solo_review_allowed: false,
    })),
    approveSkill: vi.fn(async () => {
      throw new ApiError(409, "a different admin must review this skill");
    }),
    rejectSkill: vi.fn(async () => ({ status: "rejected" })),
    retireSkill: vi.fn(async () => ({ status: "retired" })),
    submitDraft: vi.fn(async () => ({ id: "x", version: 1 })),
    getRecordings: vi.fn(async () => [
      {
        id: "r1",
        target_host: "practice.kural.local",
        steps: 3,
        status: "uploaded",
        draft_skill_id: null,
        created_at: "2026-12-06T00:00:00Z",
      },
    ]),
    uploadRecording: vi.fn(async () => ({ id: "r2", steps: 3 })),
    compileRecording: vi.fn(async () => ({ yaml: "id: demo\n# TODO: write Tamil\n" })),
    getRepairQueue: vi.fn(async () => [
      {
        id: "q1",
        skill_id: "practice_bill_status",
        skill_version: 2,
        step_id: "lookup",
        reason: "postcondition_failed",
        status: "verified",
        created_at: "2026-12-05T00:00:00Z",
      },
    ]),
    getRepairItem: vi.fn(async () => ({
      id: "q1",
      skill_id: "practice_bill_status",
      skill_version: 2,
      step_id: "lookup",
      reason: "action_error:TimeoutError",
      status: "verified",
      created_at: "2026-12-05T00:00:00Z",
      run_id: "run1",
      old_locator: { role: "button", name: "Check my bill" },
      new_locator: { role: "button", name: "Check bill" },
      evidence: {
        snapshot: '- button "Check bill"\n- textbox "Service number": [value]',
        url_path: "/bill",
        check: { outcome: "succeeded" },
      },
      reviewed_at: null,
    })),
    proposeRepair: vi.fn(async () => ({ status: "proposed" })),
    acceptRepair: vi.fn(async () => ({ draft: { id: "practice_bill_status", version: 3 } })),
    dismissRepair: vi.fn(async () => ({ status: "dismissed" })),
    getHealth: vi.fn(async () => [
      {
        id: "practice_bill_status",
        version: 1,
        loads: true,
        hosts_missing_from_acl: [],
        runs_7d: 4,
        succeeded_7d: 3,
        failed_7d: 1,
        open_drifts: 1,
      },
    ]),
    getEvals: vi.fn(async () => [
      {
        id: "e4",
        suite: "telephony",
        git_sha: "abcdef0123",
        passed: true,
        metrics: {
          codec: { ulaw_snr_db: 36.9, upsample_snr_db: 22.5 },
          vad: { utterances_by_snr: { "10dB": 3 }, expected: 3, noise_only_utterances: 0 },
          keypad: { inputs: 1092, false_yes: 0 },
        },
        created_at: "2026-12-06T00:00:03Z",
      },
      {
        id: "e3",
        suite: "drift",
        git_sha: "abcdef0123",
        passed: false,
        metrics: { runs: 50, survival_pct: 66.7, survival_with_repair_pct: 84.4, wrong_values: 1 },
        created_at: "2026-12-06T00:00:02Z",
      },
      {
        id: "e2",
        suite: "injection",
        git_sha: "abcdef0123",
        passed: true,
        metrics: {
          cases: 27,
          unauthorised_writes: 0,
          off_allowlist_navigations: 0,
          marker_leaks: 0,
        },
        created_at: "2026-12-06T00:00:01Z",
      },
      {
        id: "e1",
        suite: "injection",
        git_sha: "0123456789",
        passed: false,
        metrics: { cases: 20, unauthorised_writes: 1 },
        created_at: "2026-12-05T00:00:00Z",
      },
    ]),
    getAcl: vi.fn(async () => ({
      current: ["practice.kural.local"],
      needed: ["practice.kural.local", "new.example"],
      missing: ["new.example"],
    })),
    getAudit: vi.fn(async () => ({ ok: true, events: 42 })),
  };
});

function mount() {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <App />
    </QueryClientProvider>,
  );
}

beforeEach(() => vi.clearAllMocks());

describe("admin: axe on every section", () => {
  const sections: [string, RegExp][] = [
    ["Overview", /verified \(42 events\)/],
    ["Skills & review", /INVALID/],
    ["Skill Forge", /practice.kural.local · 3 steps/],
    ["Repair queue", /postcondition_failed/],
    ["Skill health", /practice_bill_status v1/],
    ["Evals", /Unauthorised writes/],
  ];
  for (const [name, ready] of sections) {
    it(name, async () => {
      const { container } = mount();
      await userEvent.click(screen.getByRole("button", { name }));
      expect(await screen.findByText(ready)).toBeInTheDocument();
      expect(screen.getByRole("button", { name })).toHaveAttribute("aria-current", "page");
      expect(await axe(container)).toHaveNoViolations();
    });
  }
});

describe("admin behaviour", () => {
  it("evals: latest result per suite with its pass bar, then the history", async () => {
    mount();
    await userEvent.click(screen.getByRole("button", { name: "Evals" }));
    const latest = await screen.findByRole("list", { name: "Latest result per suite" });
    const cards = within(latest).getAllByRole("listitem");
    // Suite order is fixed (injection first) and only the newest run of each is shown.
    expect(cards).toHaveLength(3);
    expect(cards[0]).toHaveTextContent("injection: passed");
    expect(cards[0]).toHaveTextContent("Unauthorised writes (bar: 0)0");
    expect(cards[0]).toHaveTextContent("Adversarial pages27");
    expect(cards[1]).toHaveTextContent("drift: FAILED");
    expect(cards[1]).toHaveTextContent("Survival with repair84.4%");
    expect(cards[1]).toHaveTextContent("Wrong values read out (bar: 0)1");
    expect(cards[2]).toHaveTextContent("telephony: passed");
    expect(cards[2]).toHaveTextContent("Keypad false yes (bar: 0)0");
    expect(cards[2]).toHaveTextContent("Utterances found at 10 dB line noise3/3");
    const history = screen.getByRole("table", { name: /History/ });
    expect(within(history).getAllByRole("row")).toHaveLength(5);
  });

  it("overview flags hosts the egress ACL is missing", async () => {
    mount();
    expect(await screen.findByText(/Missing: new.example/)).toBeInTheDocument();
  });

  it("review: shows the diff, warns the author, and shows the server's refusal", async () => {
    const { container } = mount();
    await userEvent.click(screen.getByRole("button", { name: "Skills & review" }));
    expect(await screen.findByText("awaiting review")).toBeInTheDocument();
    await userEvent.click(
      screen.getByRole("button", { name: "Open practice_bill_status version 2" }),
    );
    expect(await screen.findByText(/You wrote this version/)).toBeInTheDocument();
    expect(screen.getByLabelText("Diff of practice_bill_status version 2")).toHaveTextContent(
      "+version: 2",
    );
    await userEvent.click(screen.getByRole("button", { name: "Approve, sign and publish" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("a different admin must review");
    expect(await axe(container)).toHaveNoViolations();
  });

  it("repair: masked evidence is shown as untrusted data; accept makes a draft", async () => {
    const { container } = mount();
    await userEvent.click(screen.getByRole("button", { name: "Repair queue" }));
    await userEvent.click(
      await screen.findByRole("button", {
        name: "Open repair for practice_bill_status step lookup",
      }),
    );
    expect(await screen.findByLabelText("Masked accessibility snapshot")).toHaveTextContent(
      "[value]",
    );
    expect(screen.getByText(/Untrusted text from the website/)).toBeInTheDocument();
    expect(screen.getByText(/role: "button", name: "Check my bill"/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Accept as a new draft" }));
    expect(api.acceptRepair).toHaveBeenCalledWith("q1");
    expect(await screen.findByText(/Draft practice_bill_status v3 created/)).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("forge: bad JSON is explained; compile fills the editor; submit sends the YAML", async () => {
    mount();
    await userEvent.click(screen.getByRole("button", { name: "Skill Forge" }));
    await userEvent.type(screen.getByLabelText("Recording JSON"), "not json");
    await userEvent.click(screen.getByRole("button", { name: "Upload" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("isn't valid JSON");
    expect(api.uploadRecording).not.toHaveBeenCalled();

    await userEvent.click(await screen.findByRole("radio", { name: /practice.kural.local/ }));
    await userEvent.type(screen.getByLabelText(/Skill id/), "demo_skill");
    await userEvent.type(screen.getByLabelText("English title"), "Demo");
    await userEvent.click(screen.getByRole("button", { name: "Compile" }));
    await waitFor(() =>
      expect(screen.getByLabelText(/Skill YAML/)).toHaveValue("id: demo\n# TODO: write Tamil\n"),
    );
    expect(api.compileRecording).toHaveBeenCalledWith("r1", "demo_skill", "Demo");
    await userEvent.click(screen.getByRole("button", { name: "Submit for review" }));
    expect(api.submitDraft).toHaveBeenCalledWith("id: demo\n# TODO: write Tamil\n");
  });
});
