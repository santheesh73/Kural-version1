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
    signedIn: vi.fn(() => true),
    passkeySignIn: vi.fn(async () => undefined),
    devLogin: vi.fn(async () => undefined),
    CHECKLIST: {
      tos_read: "The site's terms allow this kind of automation",
      official_domain: "Every host is the official site",
      no_personal_data: "Fixtures and test inputs are made up (no real person)",
      read_back_clear: "The confirmation says exactly what will be sent",
      tamil_checked: "The Tamil text is natural and correct",
      sandbox_checked: "I read the sandbox report and drift results",
    },
    getForgeMe: vi.fn(async () => ({
      handle: "nss_rev",
      languages: ["ta", "ml"],
      roles: ["contributor", "maintainer", "reviewer"],
      reputation: {
        submitted: 2,
        accepted: 1,
        reviews: 3,
        review_agreement: 1,
        minutes_confirmed: 45,
      },
    })),
    getHoursCsv: vi.fn(async () => new Blob(["a,b\n"])),
    getSubmissions: vi.fn(async () => [
      {
        id: "s1",
        skill_id: "nss_bus_pass",
        skill_version: 1,
        author: "nss_author",
        status: "in_review",
        needs_attention: true,
        you_are_author: false,
        created_at: "2026-12-09T00:00:00Z",
      },
      {
        id: "s2",
        skill_id: "nss_ration",
        skill_version: 2,
        author: "nss_author",
        status: "approved",
        needs_attention: true,
        you_are_author: false,
        created_at: "2026-12-09T00:00:00Z",
      },
    ]),
    getSubmission: vi.fn(async (id: string) => ({
      id,
      skill_id: id === "s1" ? "nss_bus_pass" : "nss_ration",
      skill_version: id === "s1" ? 1 : 2,
      author: "nss_author",
      status: id === "s1" ? "in_review" : "approved",
      note: "",
      minutes_claimed: 30,
      pii_findings: [],
      risk: {
        hosts_added: ["tnsta.example.gov.in"],
        text_extracts_to_check: ["pass_status"],
        first_version: id === "s1",
        needs_attention: true,
      },
      test_report: {
        passed: true,
        control: {
          outcome: "succeeded",
          reason: null,
          step: null,
          extracted: { pass_status: "Active" },
          write_target_found: null,
          blocked_hosts: ["tracker.example"],
        },
        drift_survived: 6,
        drift_total: 9,
        stops_before_writes: false,
      },
      reviews: [],
      you_are_author: false,
      created_at: "2026-12-09T00:00:00Z",
      yaml: "id: nss_bus_pass\n",
      diff: "+id: nss_bus_pass",
      fixtures: [{ n: 0, method: "GET", path: "/", bytes: 120 }],
      test_inputs: { slots: ["pass_number"], secret_steps: [] },
    })),
    submitSkill: vi.fn(async () => ({
      id: "s3",
      skill_id: "demo",
      skill_version: 1,
      status: "testing",
    })),
    withdrawSubmission: vi.fn(async () => null),
    reviewSubmission: vi.fn(async () => ({ status: "approved" })),
    signSubmission: vi.fn(async () => ({
      skill_id: "nss_ration",
      skill_version: 2,
      status: "published",
    })),
    getMembers: vi.fn(async () => [
      { user_id: "u1", handle: "nss_author", languages: ["ta"], roles: ["contributor"] },
    ]),
    setMember: vi.fn(async () => null),
    getReports: vi.fn(async () => [
      {
        id: "rp1",
        skill_id: "nss_bus_pass",
        skill_version: 1,
        reason: "wrong_answer",
        status: "open",
        resolution: null,
        created_at: "2026-12-09T00:00:00Z",
      },
    ]),
    resolveReport: vi.fn(async () => null),
    pullSkill: vi.fn(async () => ({ retired_versions: 1 })),
    getTranslations: vi.fn(async () => [
      {
        entry: "yes_words",
        status: "draft",
        critical: true,
        needed: 2,
        candidates: [
          {
            text: "അതെ",
            text_sha: "a".repeat(64),
            suggested: false,
            approvals: 1,
            rejected: false,
          },
        ],
      },
    ]),
    reviewTranslation: vi.fn(async () => null),
    exportTranslations: vi.fn(async () => ({})),
    getExploreRuns: vi.fn(async () => [
      {
        id: "e1",
        origin: "http://practice.kural.local:8081",
        topics: ["last date"],
        status: "found",
        steps: [
          { path: "/notices", via: "" },
          { path: "/notices/last-date", via: "Bill payment last date extended" },
        ],
        facts: [{ name: "due_date", type: "date", value: "2026-12-24" }],
        refused: 2,
        report_id: null,
        created_at: "2026-12-10T00:00:00Z",
      },
    ]),
    getExploreDraft: vi.fn(async () => ({ yaml: "# Draft\nid: explore_practice_x\n" })),
    getA11yReports: vi.fn(async () => [
      {
        id: "a1",
        host: "practice.kural.local",
        url_path: "/notices",
        trigger: "explore",
        skill_id: null,
        axe_ran: true,
        issues: 1,
        created_at: "2026-12-10T00:00:00Z",
      },
    ]),
    getA11yReport: vi.fn(async () => ({
      id: "a1",
      host: "practice.kural.local",
      url_path: "/notices",
      trigger: "explore",
      skill_id: null,
      axe_ran: true,
      created_at: "2026-12-10T00:00:00Z",
      markdown: "",
      violations: [
        {
          rule: "image-alt",
          impact: "critical",
          wcag: ["1.1.1"],
          help: "Images must have alternate text",
          help_url: "",
          count: 2,
        },
      ],
    })),
    exportA11yReport: vi.fn(async () => new Blob(["x"])),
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
    ["Community", /You: nss_rev/],
    ["Translations", /yes_words · draft/],
    ["Reports", /Said something wrong/],
    ["Members", /^nss_author$/],
    ["Explore runs", /2 request\(s\) refused/],
    ["Accessibility reports", /Explore mode struggled/],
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
  it("explore: a run that found something becomes a draft to finish in Community", async () => {
    const { container } = mount();
    await userEvent.click(screen.getByRole("button", { name: "Explore runs" }));
    await userEvent.click(await screen.findByRole("button", { name: "Make a skill draft" }));
    expect(api.getExploreDraft).toHaveBeenCalledWith("e1");
    expect(await screen.findByRole("textbox", { name: "Draft YAML" })).toHaveValue(
      "# Draft\nid: explore_practice_x\n",
    );
    expect(await axe(container)).toHaveNoViolations();
  });

  it("accessibility: shows the issues with their WCAG criteria", async () => {
    const { container } = mount();
    await userEvent.click(screen.getByRole("button", { name: "Accessibility reports" }));
    await userEvent.click(await screen.findByRole("button", { name: "Show report" }));
    const issues = await screen.findByRole("list", { name: "Issues" });
    expect(issues).toHaveTextContent("image-alt (critical, WCAG 1.1.1)");
    expect(await axe(container)).toHaveNoViolations();
  });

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

  it("review: a lowered risk, a lookup click and a dropped helper are shown as an alert (K-06)", async () => {
    const base = await api.getReview("practice_bill_status", 2);
    vi.mocked(api.getReview).mockResolvedValueOnce({
      ...base,
      you_are_author: false,
      risk: {
        needs_attention: true,
        risk_changes: [{ step: "submit", from: "write", to: "read", direction: "lowered" }],
        risk_lowered: ["submit"],
        lookup_steps_added: ["submit"],
        helper_dropped: ["submit"],
        secret_steps_removed: ["otp"],
        hosts_added: ["evil.example"],
      },
    });
    const { container } = mount();
    await userEvent.click(screen.getByRole("button", { name: "Skills & review" }));
    await userEvent.click(
      await screen.findByRole("button", { name: "Open practice_bill_status version 2" }),
    );
    const box = (await screen.findAllByRole("alert")).find((el) =>
      el.textContent?.includes("NEEDS ATTENTION"),
    ) as HTMLElement;
    expect(box).toBeDefined();
    expect(box).toHaveTextContent("NEEDS ATTENTION");
    expect(box).toHaveTextContent("Risk LOWERED");
    expect(box).toHaveTextContent("submit: write → read");
    expect(box).toHaveTextContent("Submit-named clicks allowed as read");
    expect(box).toHaveTextContent("Helper approval dropped from: submit");
    expect(box).toHaveTextContent("Secret steps removed: otp");
    expect(box).toHaveTextContent("New hosts");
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

  it("sign-in: passkey first; nothing else shows until signed in", async () => {
    vi.mocked(api.signedIn).mockReturnValueOnce(false);
    const { container } = mount();
    expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Sign in with passkey" }));
    expect(api.passkeySignIn).toHaveBeenCalled();
    expect(await screen.findByRole("navigation", { name: "Admin sections" })).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("community: approve needs every checklist item; the risk and sandbox are shown", async () => {
    const { container } = mount();
    await userEvent.click(screen.getByRole("button", { name: "Community" }));
    await userEvent.click(await screen.findByRole("button", { name: "Open nss_bus_pass v1" }));
    expect(
      await screen.findByText(/New hosts \(a maintainer must approve each\):/),
    ).toBeInTheDocument();
    expect(screen.getByText(/Tried to reach other hosts/).closest("li")).toHaveTextContent(
      /tracker.example/,
    );
    expect(screen.getByText(/Survived page changes: 6 of 9/)).toBeInTheDocument();
    const save = screen.getByRole("button", { name: "Save review" });
    expect(save).toBeDisabled();
    for (const box of screen.getAllByRole("checkbox")) await userEvent.click(box);
    expect(save).toBeEnabled();
    await userEvent.click(save);
    expect(api.reviewSubmission).toHaveBeenCalledWith(
      "s1",
      expect.objectContaining({ verdict: "approve", minutes_confirmed: 30 }),
    );
    expect(await screen.findByText(/Review saved/)).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("community: signing names each new host before the passkey check", async () => {
    mount();
    await userEvent.click(screen.getByRole("button", { name: "Community" }));
    await userEvent.click(await screen.findByRole("button", { name: "Open nss_ration v2" }));
    const sign = await screen.findByRole("button", { name: "Confirm with passkey and sign" });
    expect(sign).toBeDisabled();
    await userEvent.click(screen.getByRole("checkbox", { name: "tnsta.example.gov.in" }));
    await userEvent.click(sign);
    expect(api.signSubmission).toHaveBeenCalledWith("s2", ["tnsta.example.gov.in"]);
    expect(await screen.findByText(/nss_ration v2: Signed and published/)).toBeInTheDocument();
  });

  it("translations: approval is sent with the exact text's hash", async () => {
    mount();
    await userEvent.click(screen.getByRole("button", { name: "Translations" }));
    await userEvent.click(await screen.findByRole("button", { name: "Approve “അതെ”" }));
    expect(api.reviewTranslation).toHaveBeenCalledWith("ml", {
      entry: "yes_words",
      text_sha: "a".repeat(64),
      verdict: "approve",
    });
  });

  it("members and reports call the API with fixed choices only", async () => {
    mount();
    await userEvent.click(screen.getByRole("button", { name: "Members" }));
    await userEvent.click(await screen.findByRole("button", { name: "Edit nss_author" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "reviewer" }));
    await userEvent.click(screen.getByRole("button", { name: "Save member" }));
    expect(api.setMember).toHaveBeenCalledWith("u1", {
      handle: "nss_author",
      roles: ["contributor", "reviewer"],
      languages: ["ta"],
    });
    await userEvent.click(screen.getByRole("button", { name: "Reports" }));
    await userEvent.click(await screen.findByRole("button", { name: "Mark fixed" }));
    expect(api.resolveReport).toHaveBeenCalledWith("rp1", "fixed");
  });
});
