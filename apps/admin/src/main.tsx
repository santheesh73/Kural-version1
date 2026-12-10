import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { refresh } from "./api";
import "./index.css";

async function boot() {
  // A live refresh cookie signs the admin straight back in; otherwise App asks for the
  // passkey.
  await refresh().catch(() => false);
  createRoot(document.getElementById("root") as HTMLElement).render(
    <StrictMode>
      <QueryClientProvider client={new QueryClient()}>
        <App />
      </QueryClientProvider>
    </StrictMode>,
  );
}
void boot();
