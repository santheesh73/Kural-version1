import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";
import { accessToken, englishPrefs, signInDev, tabTo } from "./helpers";

test.beforeEach(async ({ page }) => {
  await englishPrefs(page);
});

test("my bill: read skill end to end, then receipt replay", async ({ page }) => {
  await signInDev(page);
  await expect(page.getByRole("button", { name: "Hold to talk" })).toBeVisible();
  await page.getByLabel("Type instead").fill("my bill");
  await page.getByRole("button", { name: "Send" }).click();
  // One question at a time: Kural offers the saved service number by its last 4 only.
  await expect(page.getByRole("status")).toContainText("ending 9 0 1 2");
  await page.getByRole("button", { name: "Yes" }).click();
  await expect(page).toHaveURL(/\/run\//);
  await expect(page.getByRole("status")).toContainText("1234.50 rupees", { timeout: 30_000 });
  await expect(page.getByRole("status")).toContainText("ending in nine zero one two");
  await expect(page.getByRole("heading", { name: "Result" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Repeat" })).toBeVisible();
  await expect(page.getByRole("link", { name: "New request" })).toBeVisible();

  // The receipt is saved just after the result is spoken: revisit until it's listed.
  await expect(async () => {
    await page.getByRole("link", { name: "Home", exact: true }).click();
    await page.getByRole("link", { name: "Receipts" }).click();
    await expect(page.getByRole("button", { name: "What did you do?" }).first()).toBeVisible({
      timeout: 1_000,
    });
  }).toPass({ timeout: 15_000 });
  await page.getByRole("button", { name: "What did you do?" }).first().click();
  await expect(page.getByRole("status")).toContainText("I opened the website");
});

test("submit request: secret, rejects non-confirmation, succeeds on yes", async ({ page }) => {
  await signInDev(page);
  await page.getByLabel("Type instead").fill("submit a meter check request");
  await page.getByRole("button", { name: "Send" }).click();
  // Decline the saved number and say it instead (the text box doubles as the mic).
  await expect(page.getByRole("status")).toContainText("Shall I use your saved number");
  await page.getByRole("button", { name: "No" }).click();
  await expect(page.getByRole("status")).toContainText("12-digit service number");
  await page.getByLabel("Type instead").fill("1234 5678 9012");
  await page.getByRole("button", { name: "Send" }).click();

  const pin = page.getByLabel("Enter your secret PIN");
  await expect(pin).toBeVisible({ timeout: 30_000 });
  await pin.fill("4821");
  await page.getByRole("button", { name: "Submit" }).click();

  const dialog = page.getByRole("alertdialog");
  await expect(dialog).toBeVisible({ timeout: 30_000 });
  await expect(dialog).toContainText("ending in nine zero one two");
  await expect(dialog).toContainText("seconds left");
  await expect(dialog.getByRole("button", { name: "No" })).toBeFocused();
  // An ambiguous answer keeps the dialog open.
  await dialog.getByLabel("Or say / type your answer").fill("maybe");
  await dialog.getByRole("button", { name: "Send" }).click();
  await expect(dialog).toBeVisible();
  await dialog.getByRole("button", { name: "Yes" }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByRole("status")).toContainText("Your request was submitted", {
    timeout: 30_000,
  });
});

type OutboxMsg = { kind: string; code: string | null; link: string | null };

/** DEV ONLY: what the fake notifier "sent" to the helper (WhatsApp/push stand-in). */
async function lastSent(page: Page, kind: string): Promise<OutboxMsg> {
  const token = await accessToken(page);
  let found: OutboxMsg | undefined;
  await expect
    .poll(async () => {
      const r = await page.request.get("/api/dev/guardian/outbox", {
        headers: { Authorization: `Bearer ${token}` },
      });
      const all = (await r.json()) as OutboxMsg[];
      found = all.filter((m) => m.kind === kind).at(-1);
      return !!found;
    })
    .toBe(true);
  return found as OutboxMsg;
}

test("helper: pair on their own phone, then approve the payment by link, once", async ({
  page,
  browser,
}) => {
  // The helper uses a separate browser (their phone): no account, no session.
  const helperCtx = await browser.newContext();
  await helperCtx.addInitScript(() =>
    localStorage.setItem("kural.prefs", JSON.stringify({ lang: "en", rate: 1 })),
  );
  const helper = await helperCtx.newPage();

  // 1. The user adds a helper and reads them the code.
  await signInDev(page);
  await page.getByRole("link", { name: "Helper", exact: true }).click();
  // Re-runs against the same database: remove a helper left from before (voice revoke path).
  const remove = page.getByRole("button", { name: "Remove helper" });
  const phone = page.getByLabel("Helper's phone number");
  await expect(phone.or(remove)).toBeVisible();
  if (await remove.isVisible()) {
    await remove.click();
    await page.getByRole("button", { name: "Yes" }).click();
    await expect(page.getByRole("status")).toContainText("Your helper has been removed");
  }
  await phone.fill("9876500001");
  await page.getByRole("button", { name: "Add helper" }).click();
  const code = (await page.getByText(/^\d{6}$/).textContent()) ?? "";
  expect(code).toMatch(/^\d{6}$/);

  // 2. The helper enters their number + the code, then the WhatsApp OTP.
  await helper.goto("/helper");
  await helper.getByLabel("Phone number").fill("9876500001");
  await helper.getByLabel("Code they read to you").fill(code);
  await helper.getByRole("button", { name: "Send code" }).click();
  const otp = (await lastSent(page, "pair_otp")).code ?? "";
  await helper.getByLabel("Code sent to your WhatsApp").fill(otp);
  await helper.getByRole("button", { name: "Verify" }).click();
  await expect(helper.getByRole("status")).toContainText("Verified");

  // 3. Only the user's own yes makes it active (asked with the last 4 digits).
  const ask = page.getByRole("group", { name: /ending 0 0 0 1/ });
  await expect(ask).toBeVisible({ timeout: 15_000 });
  await ask.getByRole("button", { name: "Yes" }).click();
  await expect(page.getByRole("status")).toContainText("Your helper has been added");

  // 4. Irreversible payment: the user says yes, then waits for the helper.
  await page.getByRole("link", { name: "Home", exact: true }).click();
  await page.getByLabel("Type instead").fill("pay my electricity bill");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByRole("status")).toContainText("ending 9 0 1 2");
  await page.getByRole("button", { name: "Yes" }).click();
  const dialog = page.getByRole("alertdialog");
  await expect(dialog).toBeVisible({ timeout: 30_000 });
  await expect(dialog).toContainText("Pay electricity bill");
  await dialog.getByRole("button", { name: "Yes" }).click();
  await expect(page.getByRole("status")).toContainText("Waiting for your helper");

  // 5. The helper opens the signed link: masked values only, token kept out of the URL.
  const link = (await lastSent(page, "approval")).link ?? "";
  expect(link).toContain("/helper/approve#t=");
  await helper.goto(link);
  await expect(helper.getByText("••••9012")).toBeVisible();
  expect(helper.url()).not.toContain("#t=");
  expect(await new AxeBuilder({ page: helper }).analyze().then((r) => r.violations)).toEqual([]);
  await helper.getByRole("button", { name: "Approve" }).click();
  await expect(helper.getByRole("status")).toContainText("You approved");
  await expect(page.getByRole("status")).toContainText("Paid 1234.50 rupees", { timeout: 30_000 });

  // 6. The link works once (a fresh open, as from WhatsApp or a notification).
  await helper.goto("about:blank");
  await helper.goto(link);
  await expect(helper.getByRole("status")).toContainText("expired or was already used");
  await helperCtx.close();
});

test("stop: cancelling a run mid-way says so and offers a new request", async ({ page }) => {
  await signInDev(page);
  await page.getByLabel("Type instead").fill("submit a meter check request");
  await page.getByRole("button", { name: "Send" }).click();
  await page.getByRole("button", { name: "Yes" }).click();
  await expect(page.getByLabel("Enter your secret PIN")).toBeVisible({ timeout: 30_000 });
  await page.getByRole("button", { name: "Stop" }).click();
  await expect(page.getByRole("status")).toContainText("I have stopped");
  await expect(page.getByRole("link", { name: "New request" })).toBeVisible();
});

test.describe("keyboard only", () => {
  test("read: sign in, ask, answer the offer, hear the result", async ({ page }) => {
    await page.goto("/welcome");
    await tabTo(page, page.getByRole("button", { name: "Developer sign-in" }));
    await page.keyboard.press("Enter");
    await expect(page.getByRole("heading", { name: "Kural" })).toBeVisible();
    await tabTo(page, page.getByLabel("Type instead"));
    await page.keyboard.type("my bill");
    await page.keyboard.press("Enter");
    const yes = page.getByRole("button", { name: "Yes" });
    await expect(yes).toBeVisible();
    await tabTo(page, yes);
    await page.keyboard.press("Enter");
    await expect(page.getByRole("status")).toContainText("1234.50 rupees", { timeout: 30_000 });
    await tabTo(page, page.getByRole("link", { name: "New request" }));
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/\/$/);
  });

  test("write: secret + confirm with Tab/Enter only; focus stays in the dialog", async ({
    page,
  }) => {
    await page.goto("/welcome");
    await tabTo(page, page.getByRole("button", { name: "Developer sign-in" }));
    await page.keyboard.press("Enter");
    await tabTo(page, page.getByLabel("Type instead"));
    await page.keyboard.type("submit a meter check request");
    await page.keyboard.press("Enter");
    const yes = page.getByRole("button", { name: "Yes" });
    await expect(yes).toBeVisible();
    await tabTo(page, yes);
    await page.keyboard.press("Enter");

    const pin = page.getByLabel("Enter your secret PIN");
    await expect(pin).toBeVisible({ timeout: 30_000 });
    await tabTo(page, pin);
    await page.keyboard.type("4821");
    await page.keyboard.press("Enter");

    const dialog = page.getByRole("alertdialog");
    await expect(dialog).toBeVisible({ timeout: 30_000 });
    await expect(dialog.getByRole("button", { name: "No" })).toBeFocused();
    for (let i = 0; i < 10; i++) {
      await page.keyboard.press("Tab");
      expect(await dialog.evaluate((d) => d.contains(document.activeElement))).toBe(true);
    }
    await tabTo(page, dialog.getByRole("button", { name: "Yes" }));
    await page.keyboard.press("Enter");
    await expect(dialog).toBeHidden();
    await expect(page.getByRole("status")).toContainText("Your request was submitted", {
      timeout: 30_000,
    });
  });
});

test("passkey: sign up, consent, session survives reload, sign out, sign back in", async ({
  page,
}) => {
  // Chromium's virtual authenticator: a real WebAuthn ceremony against the real API.
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("WebAuthn.enable");
  await cdp.send("WebAuthn.addVirtualAuthenticator", {
    options: {
      protocol: "ctap2",
      transport: "internal",
      hasResidentKey: true,
      hasUserVerification: true,
      isUserVerified: true,
      automaticPresenceSimulation: true,
    },
  });

  await page.goto("/");
  await expect(page).toHaveURL(/\/welcome$/);
  await page.getByLabel("What should I call you?").fill(`Meena ${Date.now()}`);
  await page.getByRole("button", { name: "New account (fingerprint / PIN)" }).click();

  // New accounts must agree to the notice before anything runs.
  await expect(page.getByRole("heading", { name: "Your permission" })).toBeVisible();
  await expect(page.getByText("last 4")).toBeVisible();
  await page.getByLabel("Type instead").fill("yes");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByRole("heading", { name: "Kural" })).toBeVisible();

  // Access token is memory-only; the httpOnly refresh cookie restores the session.
  await page.reload();
  await expect(page.getByRole("heading", { name: "Kural" })).toBeVisible();
  const stored = await page.evaluate(() => JSON.stringify({ ...localStorage, ...sessionStorage }));
  expect(stored).not.toMatch(/eyJ[\w-]+\.[\w-]+\./); // no JWT in web storage

  await page.getByRole("link", { name: "Data & privacy" }).click();
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/welcome$/);
  await page.reload();
  await expect(page).toHaveURL(/\/welcome$/); // refresh cookie revoked

  await page.getByRole("button", { name: "I already have an account" }).click();
  await expect(page.getByRole("heading", { name: "Kural" })).toBeVisible();
});

test("axe (incl. color contrast) on every screen", async ({ page }) => {
  const check = async (label: string) => {
    await page.waitForLoadState("networkidle");
    const r = await new AxeBuilder({ page }).analyze();
    expect(r.violations, `${label}: ${JSON.stringify(r.violations.map((v) => v.id))}`).toEqual([]);
  };
  await page.goto("/welcome");
  await check("welcome");
  await page.getByRole("button", { name: "Developer sign-in" }).click();
  await expect(page.getByRole("heading", { name: "Kural" })).toBeVisible();
  await check("home");
  // In-app navigation: a reload would end the (non-refreshable) dev session.
  for (const name of [
    "Receipts",
    "Practice",
    "My details",
    "Helper",
    "Documents",
    "Reminders",
    "Channels",
    "Settings",
    "Data & privacy",
  ]) {
    await page.getByRole("link", { name, exact: true }).click();
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await check(name);
  }
  await page.getByRole("button", { name: "தமிழ்" }).click();
  await check("settings (ta)");
  await page.context().setOffline(true);
  await expect(page.getByRole("heading", { name: "இணைய இணைப்பு இல்லை" })).toBeVisible();
  await check("offline (ta)");
  await page.context().setOffline(false);
});
