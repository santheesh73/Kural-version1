import { defineConfig } from "@playwright/test";

const chromium = process.env.CHROMIUM_PATH || undefined;

export default defineConfig({
  testDir: "./tests",
  timeout: 60_000,
  workers: 1,
  use: {
    baseURL: "http://localhost:5173",
    launchOptions: chromium ? { executablePath: chromium } : {},
  },
  webServer: [
    {
      command: "uv run uvicorn practice_site.app:app --port 8081",
      cwd: "..",
      url: "http://127.0.0.1:8081/healthz",
      reuseExistingServer: true,
    },
    {
      command: "./e2e/run-stack.sh",
      cwd: "..",
      url: "http://127.0.0.1:8000/readyz",
      reuseExistingServer: true,
      timeout: 60_000,
    },
    {
      command: "pnpm --filter @kural/pwa dev --port 5173 --strictPort",
      cwd: "..",
      url: "http://localhost:5173",
      reuseExistingServer: true,
    },
  ],
});
