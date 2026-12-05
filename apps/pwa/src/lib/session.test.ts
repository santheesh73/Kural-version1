import { beforeEach, describe, expect, it, vi } from "vitest";

describe("session", () => {
  beforeEach(() => {
    vi.resetModules();
    localStorage.clear();
    document.cookie = "kural_csrf=c5rf; path=/";
  });

  it("device key is stable, random and long enough for the API", async () => {
    const s = await import("./session");
    const k = s.deviceKey();
    expect(k).toMatch(/^[A-Za-z0-9_-]{22,128}$/);
    expect(s.deviceKey()).toBe(k);
  });

  it("refresh is single-flight and sends CSRF + device headers; token stays in memory", async () => {
    let resolve!: (r: Response) => void;
    const fetchMock = vi.fn(() => new Promise<Response>((r) => (resolve = r)));
    vi.stubGlobal("fetch", fetchMock);
    const s = await import("./session");
    const a = s.refresh();
    const b = s.refresh();
    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    resolve(new Response(JSON.stringify({ access_token: "tok" }), { status: 200 }));
    expect(await a).toBe(true);
    expect(await b).toBe(true);
    const init = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    const headers = init[1].headers as Record<string, string>;
    expect(headers["X-CSRF-Token"]).toBe("c5rf");
    expect(headers["X-Kural-Device"]).toBe(s.deviceKey());
    expect(s.accessToken()).toBe("tok");
    // Never persisted: only the device key and prefs live in storage.
    expect(JSON.stringify({ ...localStorage, ...sessionStorage })).not.toContain("tok");
    vi.unstubAllGlobals();
  });

  it("failed refresh signs out and notifies listeners", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response("", { status: 401 })),
    );
    const s = await import("./session");
    s.setAccess("old");
    const seen: boolean[] = [];
    s.onAuthChange((b) => seen.push(b));
    expect(await s.refresh()).toBe(false);
    expect(s.accessToken()).toBeNull();
    expect(seen).toContain(false);
    vi.unstubAllGlobals();
  });
});
