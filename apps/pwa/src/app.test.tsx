import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { configureAxe } from "vitest-axe";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";
import { ConfirmDialog } from "./components/ConfirmDialog";
import { SecretEntry } from "./components/SecretEntry";
import type { RunEvent } from "./generated/contracts";
import { SettingsProvider } from "./lib/settings";
import { initial, reduce, Run } from "./screens/Run";

// jsdom has no canvas, so color-contrast is checked in the real-browser E2E instead.
const axe = configureAxe({ rules: { "color-contrast": { enabled: false } } });

let emit: (e: RunEvent) => void = () => {};

const docView = vi.hoisted(() => ({
  document: {
    id: "d1",
    user_id: "u1",
    source: "upload",
    mime: "application/pdf",
    pages: 1,
    language: null,
    doc_type: "bill",
    created_at: "2026-12-05T10:00:00Z",
    retention_until: "2026-12-12T10:00:00Z",
  },
  explanation: {
    ta: "இது ஒரு பில். செலுத்த வேண்டிய தொகை ₹1,234.50.",
    en: "This is a bill. Amount due ₹1,234.50.",
  },
  facts: {
    doc_type: "bill",
    fields: [
      {
        name: "amount_due",
        label: { ta: "செலுத்த வேண்டிய தொகை", en: "Amount due" },
        type: "amount",
        value: "1234.50",
        spoken: {
          ta: "ஆயிரத்து இருநூற்று முப்பத்து நான்கு ரூபாய் ஐம்பது பைசா",
          en: "1,234 rupees 50 paise",
        },
        page: 1,
        bbox: [0.1, 0.2, 0.3, 0.25],
        where: { ta: "பக்கம் 1, மேல் இடது", en: "page 1, top left" },
        confidence: 1,
        unsure: false,
        conflict: false,
      },
      {
        name: "consumer_number",
        label: { ta: "நுகர்வோர் எண்", en: "Consumer number" },
        type: "id",
        value: "••••3456",
        spoken: { ta: "கடைசி நான்கு இலக்கங்கள் 3 4 5 6", en: "ending 3 4 5 6" },
        page: 1,
        bbox: [0.1, 0.3, 0.3, 0.35],
        where: { ta: "பக்கம் 1, மேல் இடது", en: "page 1, top left" },
        confidence: 0.6,
        unsure: true,
        conflict: false,
      },
    ],
  },
  unsure: true,
}));

// Hoisted with the mocks: vi.mock factories run before the module body.
const { MockHttpError } = vi.hoisted(() => ({
  MockHttpError: class extends Error {
    constructor(public status: number) {
      super(`HTTP ${status}`);
    }
  },
}));
const rem = vi.hoisted(() => ({
  offer: {
    source_kind: "document",
    source_id: "d1",
    field: "due_date",
    due_date: "2026-12-18",
    what: { ta: "உங்கள் பில்", en: "Your bill" },
    say: {
      ta: "உங்கள் பில்: கடைசி தேதி 18 டிசம்பர் 2026. 2 நாள் முன்பு நினைவூட்டட்டுமா?",
      en: "Your bill: due on 18 December 2026. Shall I remind you 2 days before?",
    },
  },
  createStatus: 200,
}));

const formFix = vi.hoisted(() => {
  const fields = [
    ["applicant_name", "applicant", "Full name", "text", null, "Kumar Selvam"],
    ["mobile", "applicant", "Mobile number", "digits", null, "••••3210"],
    ["course", "studies", "Course", "enum", ["ug", "pg", "diploma"], null],
    ["income_certificate", "documents", "Income certificate", "file", null, null],
  ] as const;
  const view = (mode: "asking" | "review", current: string | null) => ({
    id: "f1",
    skill_id: "practice_scholarship_apply",
    title: { ta: "கல்வி உதவித்தொகை விண்ணப்பம்", en: "Scholarship application" },
    status: "open",
    mode,
    current,
    answered: mode === "review" ? 4 : 2,
    total: 4,
    sections: [
      {
        id: "applicant",
        title: { ta: "விண்ணப்பதாரர்", en: "Applicant" },
        fields: ["applicant_name", "mobile"],
      },
      { id: "studies", title: { ta: "படிப்பு", en: "Studies" }, fields: ["course"] },
      { id: "documents", title: { ta: "ஆவணங்கள்", en: "Documents" }, fields: ["income_certificate"] },
    ],
    fields: fields.map(([name, section, label, type, choices, value]) => ({
      name,
      section,
      label: { ta: label, en: label },
      ask: { ta: `${label}?`, en: `What is the ${label.toLowerCase()}?` },
      type,
      optional: false,
      choices,
      answered: mode === "review" || value !== null,
      value_masked: mode === "review" ? (value ?? (type === "file" ? "[PDF]" : "pg")) : value,
    })),
    expires_at: "2026-12-17T10:00:00Z",
    run_id: null,
    say: { ta: "கேள்வி 3 / 4.", en: "Question 3 of 4. Which course?" },
    event: "asked",
  });
  return { view, mode: "asking" as "asking" | "review" };
});

// Auth state the App sees; each test can flip it (signed out, no consent, ...).
const auth = vi.hoisted(() => ({
  state: {
    status: "signed_in" as "loading" | "signed_out" | "signed_in",
    me: {
      id: "u1",
      display_name: "Test",
      lang: "ta" as const,
      is_admin: false,
      has_otp_phone: true,
      consent_granted: true,
    },
    reauthPending: null as ((ok: boolean) => void) | null,
  },
}));
vi.mock("./lib/auth", () => ({
  AuthProvider: ({ children }: { children: ReactNode }) => children,
  useAuth: () => ({
    ...auth.state,
    reload: vi.fn(async () => {}),
    withReauth: <T,>(fn: () => Promise<T>) => fn(),
  }),
}));

vi.mock("./lib/api", () => ({
  ReauthRequired: class extends Error {},
  HttpError: MockHttpError,
  listForms: vi.fn(async () => [
    {
      id: "f1",
      skill_id: "practice_scholarship_apply",
      title: { ta: "கல்வி உதவித்தொகை விண்ணப்பம்", en: "Scholarship application" },
      answered: 2,
      total: 4,
      expires_at: "2026-12-17T10:00:00Z",
    },
  ]),
  getForm: vi.fn(async () =>
    formFix.view(formFix.mode, formFix.mode === "review" ? null : "course"),
  ),
  answerForm: vi.fn(async () => formFix.view("asking", "income_certificate")),
  sayToForm: vi.fn(async () => formFix.view("asking", "income_certificate")),
  formBack: vi.fn(async () => formFix.view("asking", "mobile")),
  formSkip: vi.fn(async () => formFix.view("asking", "course")),
  formChange: vi.fn(async () => formFix.view("asking", "mobile")),
  formAttach: vi.fn(async () => formFix.view("review", null)),
  submitForm: vi.fn(async () => ({ run_id: "r1", form: formFix.view("review", null) })),
  discardForm: vi.fn(async () => undefined),
  runStatus: vi.fn(async () => ({ skill_id: "practice_bill_status", status: "succeeded" })),
  reportSkill: vi.fn(async () => ({ status: "open" })),
  reminderOffer: vi.fn(async (kind: string) => {
    if (kind === "run") throw new MockHttpError(404);
    return rem.offer;
  }),
  createReminder: vi.fn(async () => {
    if (rem.createStatus !== 200) throw new MockHttpError(rem.createStatus);
    return {};
  }),
  listReminders: vi.fn(async () => [
    {
      id: "rm1",
      source_kind: "document",
      what: { ta: "உங்கள் பில்", en: "Your bill" },
      due_date: "2026-12-18",
      days_before: 2,
      channel: "push",
      status: "active",
      next_send_at: "2026-12-16T04:30:00Z",
      created_at: "2026-12-09T06:00:00Z",
    },
  ]),
  cancelReminder: vi.fn(async () => undefined),
  stopAllReminders: vi.fn(async () => ({ cancelled: 1 })),
  reminderSettings: vi.fn(async () => ({
    channel: "push",
    quiet_start: "21:00",
    quiet_end: "08:00",
    weekly_digest: false,
    safe_word_set: false,
    push_on: true,
    whatsapp_on: false,
  })),
  saveReminderSettings: vi.fn(async () => undefined),
  setSafeWord: vi.fn(async () => undefined),
  setReminderPush: vi.fn(async () => undefined),
  clearReminderPush: vi.fn(async () => undefined),
  cancelRun: vi.fn(async () => undefined),
  tts: vi.fn(async () => new Blob()),
  socket: vi.fn(),
  signUp: vi.fn(async () => {}),
  signIn: vi.fn(async () => {}),
  signOut: vi.fn(async () => {}),
  otpRequest: vi.fn(async () => ({})),
  otpVerify: vi.fn(async () => {}),
  reauthPasskey: vi.fn(async () => {}),
  reauthOtp: vi.fn(async () => {}),
  consentState: vi.fn(async () => ({
    current_version: "v1",
    granted: false,
    granted_at: null,
    notice: { ta: "அறிவிப்பு உரை", en: "Notice text" },
  })),
  grantConsent: vi.fn(async () => ({})),
  withdrawConsent: vi.fn(async () => ({})),
  listProfile: vi.fn(async () => [
    { field: "service_number", last4: "9012", updated_at: "2026-12-05T10:00:00Z" },
  ]),
  setProfile: vi.fn(async () => ({})),
  deleteProfile: vi.fn(async () => undefined),
  pairGuardian: vi.fn(async () => ({
    guardian_id: "g1",
    pairing_code: "482913",
    say: { ta: "குறியீடு 4 8 2 9 1 3", en: "The code is 4 8 2 9 1 3" },
  })),
  getGuardian: vi.fn(async () => null),
  guardianActivity: vi.fn(async () => [
    { run_id: "r1", step_id: "pay", status: "approved", created_at: "2026-12-05T10:00:00Z" },
  ]),
  confirmGuardian: vi.fn(async () => ({ status: "active", say: { ta: "சேர்ந்தார்", en: "Paired" } })),
  revokeGuardian: vi.fn(async () => ({ status: "revoked", say: { ta: "நீக்கினேன்", en: "Removed" } })),
  askHelperForSecret: vi.fn(async () => ({ status: "asked" })),
  helperPairStart: vi.fn(async () => ({ ticket: "tk" })),
  helperPairVerify: vi.fn(async () => ({ status: "verified" })),
  vapidKey: vi.fn(async () => ({ public_key: "" })),
  viewLink: vi.fn(async () => ({
    kind: "approve",
    for_name: "Amma",
    summary: { ta: "கட்டணம் ••••9012", en: "Pay electricity bill. ••••9012" },
    expires_at: "2026-12-05T10:05:00Z",
    run_id: "r1",
    step_id: "pay",
  })),
  decideLink: vi.fn(async () => ({ status: "approved" })),
  helperSecret: vi.fn(async () => undefined),
  listDevices: vi.fn(async () => [
    {
      id: "d1",
      label: "phone",
      created_at: "2026-12-05T10:00:00Z",
      last_seen_at: null,
      current: true,
      passkeys: 1,
    },
    {
      id: "d2",
      label: "computer",
      created_at: "2026-12-05T10:00:00Z",
      last_seen_at: null,
      current: false,
      passkeys: 1,
    },
  ]),
  revokeDevice: vi.fn(async () => undefined),
  setOtpPhone: vi.fn(async () => ({})),
  deleteAccount: vi.fn(async () => ({})),
  startRun: vi.fn(async () => ({ status: "started", run_id: "r1" })),
  confirmStep: vi.fn(async () => ({ confirmed: true, status: "token_issued" })),
  submitSecret: vi.fn(async () => undefined),
  listReceipts: vi.fn(async () => [
    {
      run_id: "r1",
      skill_id: "practice_bill_status",
      started_at: "2026-12-05T10:00:00Z",
      ended_at: "2026-12-05T10:00:05Z",
      outcome: "succeeded",
      spoken_summary: { ta: "கட்டணம் 1234.50", en: "Bill is 1234.50" },
      actions: [],
    },
  ]),
  replay: vi.fn(async () => ({ say: { ta: "செய்தேன்", en: "I opened the website." } })),
  openEvents: (_id: string, cb: (e: RunEvent) => void) => {
    emit = cb;
    return () => {};
  },
  devLogin: vi.fn(async () => {}),
  listChannels: vi.fn(async () => [
    {
      id: "c1",
      channel: "whatsapp",
      last4: "3210",
      linked_at: "2026-12-05T10:00:00Z",
      method: "link_code",
    },
  ]),
  linkCode: vi.fn(async () => ({ channel: "whatsapp", code: "482193", expires_in_s: 600 })),
  unlinkChannel: vi.fn(async () => undefined),
  phonePinStatus: vi.fn(async () => ({ set: false, locked: false })),
  setPhonePin: vi.fn(async (pin: string) => {
    if (pin === "111111") throw new Error("422");
  }),
  listDocuments: vi.fn(async () => [
    {
      id: "d1",
      source: "upload",
      doc_type: "bill",
      pages: 1,
      created_at: "2026-12-05T10:00:00Z",
      retention_until: "2026-12-12T10:00:00Z",
    },
  ]),
  uploadDocument: vi.fn(async (b64: string) => {
    if (b64.length < 4) throw new Error("422");
    return docView;
  }),
  getDocument: vi.fn(async () => docView),
  deleteDocument: vi.fn(async () => undefined),
  continueInApp: vi.fn(async (link: string) => {
    if (link === "expired-link-id-000") throw new Error("404");
    return { run_id: "r9" };
  }),
}));

function wrap(ui: ReactNode, path = "/") {
  const qc = new QueryClient();
  return render(
    <QueryClientProvider client={qc}>
      <SettingsProvider>
        <MemoryRouter initialEntries={[path]}>{ui}</MemoryRouter>
      </SettingsProvider>
    </QueryClientProvider>,
  );
}

let logSpy: ReturnType<typeof vi.spyOn>;
beforeEach(() => {
  localStorage.clear();
  auth.state.status = "signed_in";
  auth.state.me.consent_granted = true;
  auth.state.reauthPending = null;
  logSpy = vi.spyOn(console, "log");
});

describe("accessibility: axe on every screen", () => {
  const screens: [string, RegExp | null][] = [
    ["/", null],
    ["/receipts", /1234.50/],
    ["/practice", null],
    ["/settings", null],
    ["/run/r1", null],
    ["/profile", /9 0 1 2/],
    ["/guardian", /Helper's phone number|உதவியாளரின் கைபேசி எண்/],
    ["/helper", null],
    ["/helper/approve", /••••9012/],
    ["/helper/secret", /••••9012/],
    ["/privacy", /computer/],
    ["/channels", /3 2 1 0/],
    ["/documents", /Hear again|மீண்டும் கேள்/],
    ["/reminders", /Your bill|உங்கள் பில்/],
    ["/forms", /Scholarship application|கல்வி உதவித்தொகை விண்ணப்பம்/],
    ["/form/f1", /^What is the course\?$|^Course\?$/],
  ];
  for (const [path, ready] of screens) {
    for (const lang of ["ta", "en"] as const) {
      it(`no violations on ${path} (${lang})`, async () => {
        localStorage.setItem("kural.prefs", JSON.stringify({ lang }));
        const { container } = wrap(<App />, path);
        if (ready) await screen.findByText(ready);
        expect(await axe(container)).toHaveNoViolations();
      });
    }
  }

  it("welcome screen (signed out) has no violations", async () => {
    auth.state.status = "signed_out";
    const { container } = wrap(<App />, "/");
    await screen.findByRole("heading", { name: /வரவேற்கிறோம்|Welcome/ });
    expect(await axe(container)).toHaveNoViolations();
  });

  it("consent screen has no violations and shows the notice", async () => {
    auth.state.me.consent_granted = false;
    const { container } = wrap(<App />, "/");
    await screen.findByText("அறிவிப்பு உரை");
    expect(await axe(container)).toHaveNoViolations();
  });

  it("offline screen in Tamil has no violations", async () => {
    const on = vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
    const { container } = wrap(<App />, "/");
    expect(screen.getByRole("heading", { name: "இணைய இணைப்பு இல்லை" })).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
    on.mockRestore();
  });

  it("re-auth dialog has no violations and traps focus", async () => {
    auth.state.reauthPending = vi.fn();
    const user = userEvent.setup();
    const { container } = wrap(<App />, "/settings");
    const dialog = screen.getByRole("dialog");
    expect(await axe(container)).toHaveNoViolations();
    for (let i = 0; i < 6; i++) {
      await user.tab();
      expect(dialog.contains(document.activeElement)).toBe(true);
    }
    await user.keyboard("{Escape}");
    expect(auth.state.reauthPending).toHaveBeenCalledWith(false);
  });

  it("confirm dialog and secret entry have no violations", async () => {
    const { container } = wrap(
      <>
        <SecretEntry label="PIN" lang="en" onSubmit={async () => {}} />
        <ConfirmDialog readBack="Submit request?" lang="en" onAnswer={() => {}} />
      </>,
    );
    expect(await axe(container)).toHaveNoViolations();
  });

  it("all buttons and inputs have accessible names", () => {
    wrap(<App />, "/settings");
    const all = [
      ...screen.getAllByRole("button"),
      ...screen.getAllByRole("radio"),
      ...screen.getAllByRole("checkbox"),
      ...screen.getAllByRole("combobox"),
      ...screen.getAllByRole("slider"),
    ];
    for (const el of all) {
      expect(el).toHaveAccessibleName();
    }
  });
});

describe("status announcer", () => {
  it("progress goes to a polite live region", async () => {
    wrap(
      <Routes>
        <Route path="/run/:runId" element={<Run />} />
      </Routes>,
      "/run/r1",
    );
    act(() =>
      emit({ type: "progress.say", run_id: "r1", seq: 1, say: { ta: "படிக்கிறேன்", en: "Reading" } }),
    );
    const live = screen.getByRole("status");
    expect(live).toHaveAttribute("aria-live", "polite");
    expect(live).toHaveTextContent("படிக்கிறேன்");
  });
});

describe("confirmation dialog", () => {
  it("focuses No first, traps focus, Escape answers no", async () => {
    const onAnswer = vi.fn();
    const user = userEvent.setup();
    wrap(<ConfirmDialog readBack="Submit?" lang="en" onAnswer={onAnswer} />);
    const dialog = screen.getByRole("alertdialog");
    expect(dialog).toHaveAttribute("aria-modal", "true");
    expect(screen.getByRole("button", { name: "No" })).toHaveFocus();
    for (let i = 0; i < 8; i++) {
      await user.tab();
      expect(dialog.contains(document.activeElement)).toBe(true);
    }
    await user.tab({ shift: true });
    expect(dialog.contains(document.activeElement)).toBe(true);
    await user.keyboard("{Escape}");
    expect(onAnswer).toHaveBeenLastCalledWith("No");
  });

  it("keyboard Yes and typed answer", async () => {
    const onAnswer = vi.fn();
    const user = userEvent.setup();
    wrap(<ConfirmDialog readBack="Submit?" lang="en" onAnswer={onAnswer} />);
    screen.getByRole("button", { name: "Yes" }).focus();
    await user.keyboard("{Enter}");
    expect(onAnswer).toHaveBeenLastCalledWith("yes");
    await user.type(screen.getByLabelText(/say \/ type/i), "சரி{Enter}");
    expect(onAnswer).toHaveBeenLastCalledWith("சரி");
  });
});

describe("secret entry", () => {
  it("numeric one-time-code field, cleared after submit, never logged", async () => {
    const onSubmit = vi.fn(async () => {});
    const user = userEvent.setup();
    wrap(<SecretEntry label="PIN" lang="en" onSubmit={onSubmit} />);
    const input = screen.getByLabelText("PIN") as HTMLInputElement;
    expect(input).toHaveAttribute("autocomplete", "one-time-code");
    expect(input).toHaveAttribute("inputmode", "numeric");
    expect(input).toHaveAttribute("type", "password");
    await user.type(input, "482913");
    await user.click(screen.getByRole("button", { name: "Submit" }));
    expect(onSubmit).toHaveBeenCalledWith("482913");
    expect(input.value).toBe("");
    expect(logSpy).not.toHaveBeenCalled();
    expect(document.body.innerHTML).not.toContain("482913");
  });
});

describe("run reducer", () => {
  it("handles confirm → result flow", () => {
    const r = reduce("en");
    let s = r(initial, {
      type: "confirm.required",
      run_id: "r",
      seq: 1,
      step_id: "submit",
      read_back: { ta: "சமர்ப்பிக்கலாமா?", en: "Shall I submit?" },
    });
    expect(s.confirm?.readBack).toBe("Shall I submit?");
    s = r(s, { type: "local.confirmDone", message: "Working" });
    expect(s.confirm).toBeNull();
    s = r(s, { type: "result.ready", run_id: "r", seq: 2, speak: { ta: "x", en: "Done" } });
    expect(s.result).toBe("Done");
    s = r(s, { type: "run.blocked", run_id: "r", seq: 3, reason: "not_confirmed" });
    expect(s.done).toBe(true);
  });

  it("practice flow starts a run from the button", async () => {
    const user = userEvent.setup();
    wrap(<App />, "/practice");
    const [billBtn] = screen.getAllByRole("button", { name: /bill|பில்/i });
    if (!billBtn) throw new Error("missing button");
    await user.click(billBtn);
    const api = await import("./lib/api");
    await waitFor(() => expect(api.startRun).toHaveBeenCalled());
  });

  it("answers Kural's yes/no question with the conversation id", async () => {
    const user = userEvent.setup();
    const api = await import("./lib/api");
    const start = vi.mocked(api.startRun);
    start.mockResolvedValueOnce({
      status: "needs_input",
      dialog_id: "d".repeat(32),
      expect: "profile_offer",
      say: { ta: "சேமித்த எண்?", en: "Shall I use your saved number ending 9 0 1 2?" },
    });
    start.mockResolvedValueOnce({ status: "started", run_id: "r2" });
    wrap(<App />, "/practice");
    const [billBtn] = screen.getAllByRole("button", { name: /bill|பில்/i });
    if (!billBtn) throw new Error("missing button");
    await user.click(billBtn);
    const yes = await screen.findByRole("button", { name: /^(Yes|ஆம்)$/ });
    expect(screen.getByRole("group")).toBeInTheDocument();
    await user.click(yes);
    await waitFor(() =>
      expect(start).toHaveBeenLastCalledWith("yes", expect.anything(), "d".repeat(32), undefined),
    );
  });
});

describe("routing and auth", () => {
  it("signed-out users land on welcome; no main nav", async () => {
    auth.state.status = "signed_out";
    wrap(<App />, "/receipts");
    await screen.findByRole("heading", { name: /வரவேற்கிறோம்/ });
    expect(screen.queryByRole("navigation")).toBeNull();
  });

  it("consent: 'yes' typed grants consent; other words don't", async () => {
    auth.state.me.consent_granted = false;
    const user = userEvent.setup();
    const api = await import("./lib/api");
    wrap(<App />, "/");
    await screen.findByText("அறிவிப்பு உரை");
    const box = screen.getByLabelText("தட்டச்சு செய்யவும்");
    await user.type(box, "maybe{Enter}");
    expect(api.grantConsent).not.toHaveBeenCalled();
    await user.type(box, "ஆம்{Enter}");
    await waitFor(() => expect(api.grantConsent).toHaveBeenCalledWith("v1", "text"));
  });

  it("dev sign-in is offered in dev builds", async () => {
    auth.state.status = "signed_out";
    const user = userEvent.setup();
    const api = await import("./lib/api");
    wrap(<App />, "/welcome");
    await user.click(await screen.findByRole("button", { name: "டெவலப்பர் உள்நுழைவு" }));
    expect(api.devLogin).toHaveBeenCalled();
  });
});

describe("profile shows last 4 only", () => {
  it("lists masked values and clears the typed value after saving", async () => {
    localStorage.setItem("kural.prefs", JSON.stringify({ lang: "en" }));
    const user = userEvent.setup();
    const api = await import("./lib/api");
    wrap(<App />, "/profile");
    expect(await screen.findByText(/ending in 9 0 1 2/)).toBeInTheDocument();
    const input = screen.getByLabelText("Value") as HTMLInputElement;
    await user.type(input, "123456789012");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(api.setProfile).toHaveBeenCalledWith("service_number", "123456789012"),
    );
    expect(input.value).toBe("");
    expect(document.body.innerHTML).not.toContain("123456789012");
  });
});

describe("channels (v2)", () => {
  it("shows only the last 4 digits, issues a link code and unlinks", async () => {
    localStorage.setItem("kural.prefs", JSON.stringify({ lang: "en" }));
    const user = userEvent.setup();
    const api = await import("./lib/api");
    wrap(<App />, "/channels");
    expect(await screen.findByText(/WhatsApp, ending 3 2 1 0/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Link WhatsApp" }));
    expect(await screen.findByText("482193")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Your link code: 4 8 2 1 9 3");
    await user.click(screen.getByRole("button", { name: "Unlink" }));
    await waitFor(() => expect(api.unlinkChannel).toHaveBeenCalledWith("c1"));
  });

  it("sets a phone PIN behind re-auth, clears the field, and says when one is refused", async () => {
    localStorage.setItem("kural.prefs", JSON.stringify({ lang: "en" }));
    const user = userEvent.setup();
    const api = await import("./lib/api");
    wrap(<App />, "/channels");
    expect(await screen.findByText("No PIN yet.")).toBeInTheDocument();
    const field = screen.getByLabelText("New PIN") as HTMLInputElement;
    expect(field.type).toBe("password");
    await user.type(field, "111111");
    await user.click(screen.getByRole("button", { name: "Save PIN" }));
    expect(await screen.findByText(/wasn't accepted/)).toBeInTheDocument();
    expect(field.value).toBe("");
    await user.type(field, "48a2619");
    expect(field.value).toBe("482619");
    await user.click(screen.getByRole("button", { name: "Save PIN" }));
    await waitFor(() => expect(api.setPhonePin).toHaveBeenLastCalledWith("482619"));
    expect(await screen.findByText("PIN saved.")).toBeInTheDocument();
    expect(document.body.innerHTML).not.toContain("482619");
  });

  it("a phone link code says to call and key it in", async () => {
    localStorage.setItem("kural.prefs", JSON.stringify({ lang: "en" }));
    const user = userEvent.setup();
    const api = await import("./lib/api");
    wrap(<App />, "/channels");
    await user.click(await screen.findByRole("button", { name: "Link phone calls" }));
    await waitFor(() => expect(api.linkCode).toHaveBeenLastCalledWith("phone"));
    expect(await screen.findByText(/call Kural from the number/)).toBeInTheDocument();
  });

  it("an app link opens its run and clears the id from the address", async () => {
    const api = await import("./lib/api");
    window.history.replaceState(null, "", "/continue#l=good-link-id-123456");
    wrap(<App />, "/continue");
    await waitFor(() => expect(api.continueInApp).toHaveBeenCalledWith("good-link-id-123456"));
    expect(window.location.hash).toBe("");
    await waitFor(() => expect(screen.queryByText(/Opening|திறக்கிறேன்/)).not.toBeInTheDocument());
  });

  it("an expired link says so", async () => {
    localStorage.setItem("kural.prefs", JSON.stringify({ lang: "en" }));
    window.history.replaceState(null, "", "/continue#l=expired-link-id-000");
    wrap(<App />, "/continue");
    expect(await screen.findByText(/has expired or isn't yours/)).toBeInTheDocument();
  });
});

describe("documents (v2)", () => {
  it("uploads a PDF, reads out the grounded explanation, and marks unsure fields", async () => {
    localStorage.setItem("kural.prefs", JSON.stringify({ lang: "en" }));
    const user = userEvent.setup();
    const api = await import("./lib/api");
    wrap(<App />, "/documents");
    const input = (await screen.findByLabelText("Choose a file")) as HTMLInputElement;
    await user.upload(input, new File(["%PDF-1.7 test"], "bill.pdf", { type: "application/pdf" }));
    await waitFor(() => expect(api.uploadDocument).toHaveBeenCalled());
    expect(vi.mocked(api.uploadDocument).mock.calls.at(-1)?.[1]).toBe("upload");
    // Shown in the result card and said through the live region.
    expect(await screen.findAllByText("This is a bill. Amount due ₹1,234.50.")).toHaveLength(2);
    expect(
      screen.getByRole("button", { name: /Consumer number: ••••3456 \(not sure\)/ }),
    ).toBeInTheDocument();
    // Ids reach the screen masked only.
    expect(document.body.innerHTML).not.toMatch(/\d{5,}/);
  });

  it("tapping a value says where on the page it came from", async () => {
    localStorage.setItem("kural.prefs", JSON.stringify({ lang: "en" }));
    const user = userEvent.setup();
    wrap(<App />, "/documents");
    await user.click(await screen.findByRole("button", { name: "Hear again" }));
    await user.click(await screen.findByRole("button", { name: /Amount due: 1234.50/ }));
    expect(
      await screen.findByText("Amount due: 1,234 rupees 50 paise. page 1, top left."),
    ).toBeInTheDocument();
  });

  it("deletes a document and says so", async () => {
    localStorage.setItem("kural.prefs", JSON.stringify({ lang: "en" }));
    const user = userEvent.setup();
    const api = await import("./lib/api");
    wrap(<App />, "/documents");
    await user.click(await screen.findByRole("button", { name: "Delete" }));
    await waitFor(() => expect(api.deleteDocument).toHaveBeenCalledWith("d1"));
    expect(await screen.findByText("Document deleted.")).toBeInTheDocument();
  });

  it("a refused file is said plainly", async () => {
    localStorage.setItem("kural.prefs", JSON.stringify({ lang: "en" }));
    const user = userEvent.setup();
    wrap(<App />, "/documents");
    const input = (await screen.findByLabelText("Choose a file")) as HTMLInputElement;
    await user.upload(input, new File([""], "empty.pdf", { type: "application/pdf" }));
    expect(await screen.findByText(/couldn't read that/)).toBeInTheDocument();
  });
});

describe("reminders (v2)", () => {
  it("a document's due date is offered; nothing is set until yes", async () => {
    localStorage.setItem("kural.prefs", JSON.stringify({ lang: "en" }));
    rem.createStatus = 200;
    const user = userEvent.setup();
    const api = await import("./lib/api");
    vi.mocked(api.createReminder).mockClear();
    wrap(<App />, "/documents");
    await user.click(await screen.findByRole("button", { name: "Hear again" }));
    expect(
      await screen.findByText(
        "Your bill: due on 18 December 2026. Shall I remind you 2 days before?",
      ),
    ).toBeInTheDocument();
    expect(api.createReminder).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Yes, remind me" }));
    // Only the source goes to the server, never a date.
    await waitFor(() => expect(api.createReminder).toHaveBeenCalledWith("document", "d1"));
    expect(await screen.findByText("Reminder set.")).toBeInTheDocument();
  });

  it("without a safe word or somewhere to send it, points to the settings", async () => {
    localStorage.setItem("kural.prefs", JSON.stringify({ lang: "en" }));
    rem.createStatus = 409;
    const user = userEvent.setup();
    wrap(<App />, "/documents");
    await user.click(await screen.findByRole("button", { name: "Hear again" }));
    await user.click(await screen.findByRole("button", { name: "Yes, remind me" }));
    expect(await screen.findByText(/First set up reminders/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open reminder settings" })).toHaveAttribute(
      "href",
      "/reminders",
    );
    rem.createStatus = 200;
  });

  it("form copilot: one question per screen, choices as buttons, a file field", async () => {
    localStorage.setItem("kural.prefs", JSON.stringify({ lang: "en" }));
    formFix.mode = "asking";
    const user = userEvent.setup();
    const api = await import("./lib/api");
    wrap(<App />, "/form/f1");
    expect(
      await screen.findByRole("heading", { name: "Question 3 of 4: Course" }),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "pg" }));
    await waitFor(() => expect(api.answerForm).toHaveBeenCalledWith("f1", "pg"));
    expect(
      await screen.findByRole("heading", { name: "Question 4 of 4: Income certificate" }),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Attach a file")).toHaveAttribute(
      "accept",
      "application/pdf,image/png,image/jpeg",
    );
    await user.click(screen.getByRole("button", { name: "Back" }));
    await waitFor(() => expect(api.formBack).toHaveBeenCalledWith("f1"));
  });

  it("form review: answers by section, masked, change one, then fill (starts a run)", async () => {
    localStorage.setItem("kural.prefs", JSON.stringify({ lang: "en" }));
    formFix.mode = "review";
    const user = userEvent.setup();
    const api = await import("./lib/api");
    const { container } = wrap(<App />, "/form/f1");
    expect(await screen.findByRole("heading", { name: "Check your answers" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Applicant" })).toBeInTheDocument();
    expect(screen.getByText("••••3210")).toBeInTheDocument();
    expect(screen.getByText("[PDF]")).toBeInTheDocument();
    expect(container.textContent).not.toContain("9876543210");
    expect(await axe(container)).toHaveNoViolations();
    await user.click(screen.getByRole("button", { name: "Change: Mobile number" }));
    await waitFor(() => expect(api.formChange).toHaveBeenCalledWith("f1", "mobile"));
    formFix.mode = "asking";
  });

  it("form review: Fill in the form only calls submit", async () => {
    localStorage.setItem("kural.prefs", JSON.stringify({ lang: "en" }));
    formFix.mode = "review";
    const user = userEvent.setup();
    const api = await import("./lib/api");
    wrap(<App />, "/form/f1");
    await user.click(await screen.findByRole("button", { name: "Fill in the form" }));
    await waitFor(() => expect(api.submitForm).toHaveBeenCalledWith("f1"));
    formFix.mode = "asking";
  });

  it("lists reminders in India time, cancels one, stops all", async () => {
    localStorage.setItem("kural.prefs", JSON.stringify({ lang: "en" }));
    const user = userEvent.setup();
    const api = await import("./lib/api");
    wrap(<App />, "/reminders");
    expect(await screen.findByText("Your bill")).toBeInTheDocument();
    expect(screen.getByText(/Due: 18 December 2026/)).toBeInTheDocument();
    expect(screen.getByText(/Reminder on: 16 December.*10:00/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Cancel: Your bill" }));
    await waitFor(() => expect(api.cancelReminder).toHaveBeenCalledWith("rm1"));
    await user.click(screen.getByRole("button", { name: "Stop all reminders" }));
    expect(await screen.findByText("Reminders stopped.")).toBeInTheDocument();
  });

  it("sets the safe word (then clears the field) and saves quiet hours", async () => {
    localStorage.setItem("kural.prefs", JSON.stringify({ lang: "en" }));
    const user = userEvent.setup();
    const api = await import("./lib/api");
    wrap(<App />, "/reminders");
    expect(await screen.findByText("You haven't set a safe word yet.")).toBeInTheDocument();
    const field = screen.getByLabelText("New safe word (1 to 3 words)");
    await user.type(field, "blue river");
    await user.click(screen.getByRole("button", { name: "Save word" }));
    await waitFor(() => expect(api.setSafeWord).toHaveBeenCalledWith("blue river"));
    expect(field).toHaveValue("");
    await user.click(screen.getByLabelText("A list of coming due dates every Monday morning"));
    await user.click(screen.getByRole("button", { name: "Save settings" }));
    await waitFor(() =>
      expect(api.saveReminderSettings).toHaveBeenCalledWith({
        channel: "push",
        quiet_start: "21:00",
        quiet_end: "08:00",
        weekly_digest: true,
      }),
    );
  });
});

describe("run screen extras", () => {
  it("guardian pending, download link and stop", async () => {
    localStorage.setItem("kural.prefs", JSON.stringify({ lang: "en" }));
    const user = userEvent.setup();
    const api = await import("./lib/api");
    wrap(
      <Routes>
        <Route path="/run/:runId" element={<Run />} />
      </Routes>,
      "/run/r1",
    );
    act(() => emit({ type: "guardian.pending", run_id: "r1", seq: 1, step_id: "pay" }));
    expect(screen.getByText("Waiting for your helper to approve.")).toBeInTheDocument();
    act(() =>
      emit({ type: "guardian.result", run_id: "r1", seq: 2, step_id: "pay", decision: "approved" }),
    );
    expect(screen.getByRole("status")).toHaveTextContent("Your helper approved.");
    act(() =>
      emit({
        type: "download.ready",
        run_id: "r1",
        seq: 2,
        data: { ref: "f", url: "/files/f?u=1&exp=1&sig=x" },
      }),
    );
    expect(screen.getByRole("link", { name: "Open the file" })).toHaveAttribute(
      "href",
      "/api/files/f?u=1&exp=1&sig=x",
    );
    await user.click(screen.getByRole("button", { name: "Stop" }));
    expect(api.cancelRun).toHaveBeenCalledWith("r1");
    expect(screen.getByRole("status")).toHaveTextContent("Okay, I have stopped.");
    expect(screen.getByRole("link", { name: "New request" })).toBeInTheDocument();
  });

  it("report a problem: a fixed reason for the run's skill, axe clean", async () => {
    localStorage.setItem("kural.prefs", JSON.stringify({ lang: "en" }));
    const user = userEvent.setup();
    const api = await import("./lib/api");
    const { container } = wrap(
      <Routes>
        <Route path="/run/:runId" element={<Run />} />
      </Routes>,
      "/run/r1",
    );
    act(() =>
      emit({ type: "result.ready", run_id: "r1", seq: 1, speak: { ta: "சரி", en: "Done" } }),
    );
    await user.click(
      await screen.findByRole("button", { name: "Report a problem with this task" }),
    );
    await user.click(screen.getByRole("radio", { name: "It said something wrong" }));
    expect(await axe(container)).toHaveNoViolations();
    await user.click(screen.getByRole("button", { name: "Send report" }));
    expect(api.reportSkill).toHaveBeenCalledWith("practice_bill_status", "wrong_answer");
    expect(await screen.findByText("Thank you. The Kural team will check it.")).toBeInTheDocument();
  });

  it("explore runs (Kural's own flow) have no skill to report", async () => {
    const api = await import("./lib/api");
    vi.mocked(api.runStatus).mockResolvedValueOnce({ skill_id: "_explore", status: "succeeded" });
    wrap(
      <Routes>
        <Route path="/run/:runId" element={<Run />} />
      </Routes>,
      "/run/r1",
    );
    act(() =>
      emit({ type: "result.ready", run_id: "r1", seq: 1, speak: { ta: "சரி", en: "Done" } }),
    );
    await waitFor(() => expect(api.runStatus).toHaveBeenCalledWith("r1"));
    expect(screen.queryByRole("button", { name: /Report a problem|சிக்கல்/ })).toBeNull();
  });

  it("ignores download links that aren't our own file path", () => {
    const s = reduce("en")(initial, {
      type: "download.ready",
      run_id: "r",
      seq: 1,
      data: { url: "https://evil.example/x" },
    });
    expect(s.download).toBeNull();
  });

  it("CAPTCHA: shows the site's picture and audio, text answer, helper option, axe clean", async () => {
    localStorage.setItem("kural.prefs", JSON.stringify({ lang: "en" }));
    const user = userEvent.setup();
    const api = await import("./lib/api");
    const { container } = wrap(
      <Routes>
        <Route path="/run/:runId" element={<Run />} />
      </Routes>,
      "/run/r1",
    );
    act(() =>
      emit({
        type: "captcha.required",
        run_id: "r1",
        seq: 1,
        step_id: "captcha",
        input_kind: "text",
        label: { ta: "புதிரின் விடை", en: "Puzzle answer" },
        speak: { ta: "புதிர்", en: "This website asks for a puzzle. I won't solve it." },
        data: { image: "/files/i?u=1&exp=1&sig=x", audio: "/files/a?u=1&exp=1&sig=y" },
      }),
    );
    expect(screen.getByRole("status")).toHaveTextContent("I won't solve it.");
    expect(screen.getByRole("heading", { name: "Website puzzle" })).toBeInTheDocument();
    expect(
      screen.getByRole("img", { name: "Puzzle picture from the website (letters to read)" }),
    ).toHaveAttribute("src", "/api/files/i?u=1&exp=1&sig=x");
    expect(container.querySelector("audio")).toHaveAttribute("src", "/api/files/a?u=1&exp=1&sig=y");
    // No push-to-talk while the answer field is open (typing only, like a secret).
    expect(screen.queryByRole("button", { name: /hold to talk/i })).toBeNull();
    expect(await axe(container)).toHaveNoViolations();

    const box = screen.getByLabelText("Puzzle answer") as HTMLInputElement;
    expect(box).toHaveAttribute("type", "text");
    expect(box).toHaveAttribute("inputmode", "text");
    expect(box).toHaveAttribute("autocomplete", "off");
    await user.click(screen.getByRole("button", { name: "Ask my helper to type it" }));
    expect(api.askHelperForSecret).toHaveBeenCalledWith("r1", "captcha");
    await user.type(box, "K7R2Q");
    await user.click(screen.getByRole("button", { name: "Submit" }));
    expect(api.submitSecret).toHaveBeenCalledWith("r1", "captcha", "K7R2Q");
    expect(box.value).toBe("");
    expect(screen.queryByRole("img", { name: /Puzzle picture/ })).toBeNull();
  });

  it("CAPTCHA media from anywhere but our own signed file path is ignored", () => {
    const s = reduce("en")(initial, {
      type: "captcha.required",
      run_id: "r",
      seq: 1,
      step_id: "captcha",
      data: { image: "https://evil.example/x.png", audio: "javascript:alert(1)" },
    });
    expect(s.captcha).toEqual({ stepId: "captcha", label: "", image: null, audio: null });
    const blocked = reduce("en")(s, { type: "run.blocked", run_id: "r", seq: 2 });
    expect(blocked.captcha).toBeNull();
  });

  it("confirm dialog shows a countdown", () => {
    const at = new Date(Date.now() + 60_000).toISOString();
    wrap(<ConfirmDialog readBack="Submit?" lang="en" onAnswer={() => {}} expiresAt={at} />);
    expect(screen.getByText(/seconds left/)).toBeInTheDocument();
  });
});

describe("i18n", () => {
  it("every key has Tamil and English text", async () => {
    const { KEYS, t } = await import("./lib/i18n");
    for (const k of KEYS) {
      expect(t(k, "ta").trim()).not.toBe("");
      expect(t(k, "en").trim()).not.toBe("");
    }
  });
});

describe("helper (guardian)", () => {
  const active = {
    id: "g1",
    status: "active",
    last4: "0001",
    paired_at: "2026-12-05T10:00:00Z",
    push: false,
    say: null,
  };

  it("user removes their helper with a yes; the helper's number shows last 4 only", async () => {
    const api = await import("./lib/api");
    vi.mocked(api.getGuardian).mockResolvedValue(active as never);
    localStorage.setItem("kural.prefs", JSON.stringify({ lang: "en" }));
    wrap(<App />, "/guardian");
    expect(await screen.findByText(/0 0 0 1/)).toBeInTheDocument();
    expect(screen.getByText(/Approved/i)).toBeInTheDocument(); // activity list
    await userEvent.click(screen.getByRole("button", { name: "Remove helper" }));
    await userEvent.click(screen.getByRole("button", { name: "Yes" }));
    await waitFor(() =>
      expect(vi.mocked(api.revokeGuardian)).toHaveBeenCalledWith("g1", "yes", undefined),
    );
    vi.mocked(api.getGuardian).mockResolvedValue(null);
  });

  it("after the helper verifies, the user is asked and a yes confirms", async () => {
    const api = await import("./lib/api");
    vi.mocked(api.getGuardian).mockResolvedValue({
      ...active,
      status: "helper_verified",
      say: { ta: "முடிவு 0 0 0 1 சரியா?", en: "Add the helper ending 0 0 0 1?" },
    } as never);
    localStorage.setItem("kural.prefs", JSON.stringify({ lang: "en" }));
    wrap(<App />, "/guardian");
    expect(await screen.findByRole("group", { name: /ending 0 0 0 1/ })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Yes" }));
    await waitFor(() =>
      expect(vi.mocked(api.confirmGuardian)).toHaveBeenCalledWith("g1", "yes", undefined),
    );
    vi.mocked(api.getGuardian).mockResolvedValue(null);
  });

  it("approval link: token read from the fragment, then removed from the address bar", async () => {
    const api = await import("./lib/api");
    window.history.replaceState(null, "", "/helper/approve#t=TOK123");
    localStorage.setItem("kural.prefs", JSON.stringify({ lang: "en" }));
    wrap(<App />, "/helper/approve");
    expect(await screen.findByText(/••••9012/)).toBeInTheDocument();
    expect(window.location.hash).toBe("");
    expect(vi.mocked(api.viewLink)).toHaveBeenCalledWith("TOK123", "approve");
    await userEvent.click(screen.getByRole("button", { name: "Approve" }));
    expect(vi.mocked(api.decideLink)).toHaveBeenCalledWith("TOK123", "approve");
    expect(screen.getByRole("status")).toHaveTextContent("You approved");
    // One decision per link: the buttons are gone.
    expect(screen.queryByRole("button", { name: "Deny" })).toBeNull();
  });

  it("CAPTCHA help link: shows only the puzzle and sends the typed answer", async () => {
    const api = await import("./lib/api");
    vi.mocked(api.viewLink).mockResolvedValueOnce({
      kind: "secret",
      for_name: "Amma",
      summary: { ta: "மின் கட்டணம். புதிரின் விடை", en: "Electricity bill. Puzzle answer" },
      expires_at: "2026-12-05T10:05:00Z",
      run_id: "r1",
      step_id: "captcha",
      challenge: { image: "/files/i?u=1&exp=1&sig=x", audio: "https://evil.example/a.mp3" },
    });
    window.history.replaceState(null, "", "/helper/secret#t=CAP");
    localStorage.setItem("kural.prefs", JSON.stringify({ lang: "en" }));
    const { container } = wrap(<App />, "/helper/secret");
    const box = await screen.findByLabelText("Electricity bill. Puzzle answer");
    expect(screen.getByRole("img", { name: /Puzzle picture/ })).toHaveAttribute(
      "src",
      "/api/files/i?u=1&exp=1&sig=x",
    );
    expect(container.querySelector("audio")).toBeNull(); // off-origin audio dropped
    expect(box).toHaveAttribute("type", "text");
    expect(screen.getByText(/the website is asking for a puzzle/)).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
    await userEvent.type(box, "K7R2Q");
    await userEvent.click(screen.getByRole("button", { name: /submit/i }));
    expect(vi.mocked(api.helperSecret)).toHaveBeenCalledWith("r1", "captcha", "CAP", "K7R2Q");
  });

  it("secret link: value goes straight to the secret endpoint and is cleared", async () => {
    const api = await import("./lib/api");
    window.history.replaceState(null, "", "/helper/secret#t=SEC");
    localStorage.setItem("kural.prefs", JSON.stringify({ lang: "en" }));
    wrap(<App />, "/helper/secret");
    const box = await screen.findByLabelText(/••••9012/);
    await userEvent.type(box, "4821");
    await userEvent.click(screen.getByRole("button", { name: /submit/i }));
    expect(vi.mocked(api.helperSecret)).toHaveBeenCalledWith("r1", "pay", "SEC", "4821");
    expect(logSpy).not.toHaveBeenCalledWith(expect.stringContaining("4821"));
    expect(document.body.innerHTML).not.toContain("4821");
  });
});
