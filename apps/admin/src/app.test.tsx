import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { configureAxe } from "vitest-axe";
import { describe, expect, it, vi } from "vitest";
import { App } from "./App";

const axe = configureAxe({ rules: { "color-contrast": { enabled: false } } });

vi.mock("./api", () => ({
  getSkills: async () => [
    {
      id: "practice_bill_status",
      version: 1,
      status: "published",
      signature_valid: true,
      published_at: null,
    },
    { id: "evil_skill", version: 1, status: "draft", signature_valid: false, published_at: null },
  ],
  getRepairQueue: async () => [
    {
      id: "1",
      skill_id: "practice_bill_status",
      skill_version: 1,
      step_id: "lookup",
      reason: "postcondition_failed",
      status: "open",
      created_at: "2026-12-05T00:00:00Z",
    },
  ],
  getAudit: async () => ({ ok: true, events: 42 }),
}));

describe("admin", () => {
  it("renders skills, repair queue and audit status accessibly", async () => {
    const { container } = render(
      <QueryClientProvider client={new QueryClient()}>
        <App />
      </QueryClientProvider>,
    );
    expect(await screen.findByText("INVALID")).toBeInTheDocument();
    expect(await screen.findByText(/postcondition_failed/)).toBeInTheDocument();
    expect(await screen.findByRole("status")).toHaveTextContent("verified (42 events)");
    expect(await axe(container)).toHaveNoViolations();
  });
});
