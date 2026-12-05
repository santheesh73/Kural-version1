import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { App } from "./App";
import { devLogin, hasToken } from "./lib/api";
import { SettingsProvider } from "./lib/settings";
import "./index.css";

const qc = new QueryClient({ defaultOptions: { queries: { retry: 1 } } });

async function boot() {
  // Dev only: passkey (WebAuthn) login is the production path (TODO).
  if (import.meta.env.DEV && !hasToken()) await devLogin();
  if ("serviceWorker" in navigator && import.meta.env.PROD) {
    await navigator.serviceWorker.register("/sw.js");
  }
  createRoot(document.getElementById("root") as HTMLElement).render(
    <StrictMode>
      <QueryClientProvider client={qc}>
        <SettingsProvider>
          <BrowserRouter>
            <App />
          </BrowserRouter>
        </SettingsProvider>
      </QueryClientProvider>
    </StrictMode>,
  );
}

void boot();
