/// <reference types="vitest" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { VitePWA } from "vite-plugin-pwa";
import { workbox } from "./src/pwa-workbox";

export default defineConfig({
  plugins: [
    react(),
    tailwindcss(),
    // Workbox service worker: precaches the app SHELL only (HTML, JS, CSS, fonts,
    // manifest). There is deliberately no runtime caching: API responses can contain
    // user data and always go to the network; /api is excluded from the navigation
    // fallback too. Offline, the shell loads and shows the offline screen.
    VitePWA({
      strategies: "generateSW",
      injectRegister: null, // registered in main.tsx (prod only)
      registerType: "autoUpdate",
      manifest: false, // public/manifest.webmanifest
      workbox,
    }),
  ],
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: process.env.KURAL_API ?? "http://localhost:8000",
        ws: true,
        rewrite: (p) => p.replace(/^\/api/, ""),
      },
    },
  },
  test: { environment: "jsdom", globals: true, setupFiles: ["./src/test-setup.ts"] },
});
