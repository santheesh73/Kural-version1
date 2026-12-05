import { act, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AuthProvider, useAuth } from "./auth";

const m = vi.hoisted(() => ({
  refreshOk: true,
  listeners: [] as ((b: boolean) => void)[],
  me: vi.fn(),
}));

vi.mock("./session", () => ({
  refresh: vi.fn(async () => m.refreshOk),
  onAuthChange: (fn: (b: boolean) => void) => {
    m.listeners.push(fn);
    return () => undefined;
  },
}));
vi.mock("./api", () => ({
  ReauthRequired: class ReauthRequired extends Error {},
  me: m.me,
}));

let ctx: ReturnType<typeof useAuth>;
function Probe() {
  ctx = useAuth();
  return <p>{ctx.status}</p>;
}

beforeEach(() => {
  m.refreshOk = true;
  m.listeners = [];
  m.me.mockReset();
  m.me.mockResolvedValue({ id: "u", consent_granted: true });
});

describe("AuthProvider", () => {
  it("restores the session from the refresh cookie on load", async () => {
    render(
      <AuthProvider>
        <Probe />
      </AuthProvider>,
    );
    await screen.findByText("signed_in");
    expect(ctx.me).toMatchObject({ id: "u" });
  });

  it("is signed out when refresh fails, and follows sign-out events", async () => {
    m.refreshOk = false;
    render(
      <AuthProvider>
        <Probe />
      </AuthProvider>,
    );
    await screen.findByText("signed_out");
    act(() => m.listeners.forEach((f) => f(true)));
    await screen.findByText("signed_in");
    act(() => m.listeners.forEach((f) => f(false)));
    await screen.findByText("signed_out");
  });

  it("withReauth asks once, then retries; cancelling rethrows", async () => {
    const { ReauthRequired } = await import("./api");
    render(
      <AuthProvider>
        <Probe />
      </AuthProvider>,
    );
    await screen.findByText("signed_in");

    const fn = vi.fn().mockRejectedValueOnce(new ReauthRequired()).mockResolvedValueOnce("ok");
    let p!: Promise<unknown>;
    act(() => {
      p = ctx.withReauth(fn);
    });
    await waitFor(() => expect(ctx.reauthPending).not.toBeNull());
    act(() => ctx.reauthPending?.(true));
    await expect(p).resolves.toBe("ok");
    expect(fn).toHaveBeenCalledTimes(2);

    const fn2 = vi.fn().mockRejectedValue(new ReauthRequired());
    act(() => {
      p = ctx.withReauth(fn2);
    });
    await waitFor(() => expect(ctx.reauthPending).not.toBeNull());
    act(() => ctx.reauthPending?.(false));
    await expect(p).rejects.toBeInstanceOf(ReauthRequired);
    expect(fn2).toHaveBeenCalledTimes(1);
  });

  it("other errors pass straight through (no re-auth prompt)", async () => {
    render(
      <AuthProvider>
        <Probe />
      </AuthProvider>,
    );
    await screen.findByText("signed_in");
    await expect(ctx.withReauth(() => Promise.reject(new Error("boom")))).rejects.toThrow("boom");
    expect(ctx.reauthPending).toBeNull();
  });
});
