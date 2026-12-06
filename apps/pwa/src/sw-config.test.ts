import { describe, expect, it } from "vitest";
import pushSw from "../public/push-sw.js?raw";
import { workbox } from "./pwa-workbox";

describe("service worker caches the app shell only", () => {
  it("no runtime caching, /api excluded, shell file types only", () => {
    expect(workbox.runtimeCaching).toEqual([]);
    expect(workbox.navigateFallbackDenylist.some((r) => r.test("/api/receipts"))).toBe(true);
    for (const g of workbox.globPatterns) expect(g).not.toMatch(/json/);
  });

  it("the imported push handler never caches and only opens our own links", () => {
    expect(workbox.importScripts).toEqual(["push-sw.js"]);
    expect(pushSw).not.toMatch(/caches\.|fetch\(/);
    expect(pushSw).toContain("startsWith(self.location.origin)");
  });
});
