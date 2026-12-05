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
vi.mock("./lib/api", () => ({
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
  devLogin: vi.fn(),
  hasToken: () => true,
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
  logSpy = vi.spyOn(console, "log");
});

describe("accessibility: axe on every screen", () => {
  for (const path of ["/", "/receipts", "/practice", "/settings", "/run/r1"]) {
    it(`no violations on ${path}`, async () => {
      const { container } = wrap(<App />, path);
      if (path === "/receipts") await screen.findByText(/1234.50/);
      expect(await axe(container)).toHaveNoViolations();
    });
  }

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
    for (const el of [...screen.getAllByRole("button"), ...screen.getAllByRole("radio")]) {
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
      expect(start).toHaveBeenLastCalledWith("yes", expect.anything(), "d".repeat(32)),
    );
  });
});
