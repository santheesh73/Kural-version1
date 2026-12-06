import { describe, expect, it } from "vitest";
import { workbox } from "./pwa-workbox";

describe("service worker caches the app shell only", () => {
  it("no runtime caching, /api excluded, shell file types only", () => {
    expect(workbox.runtimeCaching).toEqual([]);
    expect(workbox.navigateFallbackDenylist.some((r) => r.test("/api/receipts"))).toBe(true);
    for (const g of workbox.globPatterns) expect(g).not.toMatch(/json/);
  });
});
