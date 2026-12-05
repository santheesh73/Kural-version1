import { expect, type Locator, type Page } from "@playwright/test";

export async function englishPrefs(page: Page): Promise<void> {
  await page.addInitScript(() => {
    if (!localStorage.getItem("kural.prefs"))
      localStorage.setItem(
        "kural.prefs",
        JSON.stringify({ lang: "en", rate: 1, digitByDigit: true }),
      );
  });
}

/** Dev-only sign-in as the seeded "dev" user (saved service number, consent given).
 *  Dev tokens can't be refreshed, so a full page reload signs out again. */
export async function signInDev(page: Page): Promise<void> {
  await page.goto("/welcome");
  await page.getByRole("button", { name: "Developer sign-in" }).click();
  await expect(page.getByRole("heading", { name: "Kural" })).toBeVisible();
}

/** Keyboard only: press Tab until `target` has focus (fails if it never does). */
export async function tabTo(page: Page, target: Locator, max = 60): Promise<void> {
  for (let i = 0; i < max; i++) {
    if (await target.evaluate((el) => el === document.activeElement).catch(() => false)) return;
    await page.keyboard.press("Tab");
  }
  throw new Error(`could not Tab to ${String(target)}`);
}

/** The in-memory access token, read from the app's own session module (Vite dev server
 *  serves it at a stable URL, so this is the same module instance the app uses). */
export async function accessToken(page: Page): Promise<string> {
  return page.evaluate(async () => {
    const m = (await import(/* @vite-ignore */ "/src/lib/session.ts")) as {
      accessToken: () => string | null;
    };
    return m.accessToken() ?? "";
  });
}
