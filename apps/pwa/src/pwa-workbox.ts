// Workbox options for the service worker, kept separate so a unit test pins the
// "app shell only" rule (src/sw-config.test.ts). Never add runtime caching: API
// responses carry user data.
export const workbox = {
  globPatterns: ["**/*.{js,css,html,woff2,svg,png,webmanifest}"],
  navigateFallback: "index.html",
  navigateFallbackDenylist: [/^\/api\//],
  runtimeCaching: [] as never[],
  cleanupOutdatedCaches: true,
  // Push/notification handlers for helpers (no caching logic in it).
  importScripts: ["push-sw.js"],
};
