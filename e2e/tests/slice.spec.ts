import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() =>
    localStorage.setItem("kural.prefs", JSON.stringify({ lang: "en", rate: 1, digitByDigit: true })),
  );
});

test("my bill: read skill end to end, then receipt replay", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("button", { name: "Hold to talk" })).toBeVisible();
  await page.getByLabel("Type instead (dev)").fill("my bill");
  await page.getByRole("button", { name: "Send" }).click();
  // One question at a time: Kural offers the saved service number by its last 4 only.
  await expect(page.getByRole("status")).toContainText("ending 9 0 1 2");
  await page.getByRole("button", { name: "Yes" }).click();
  await expect(page).toHaveURL(/\/run\//);
  await expect(page.getByRole("status")).toContainText("1234.50 rupees", { timeout: 30_000 });
  await expect(page.getByRole("status")).toContainText("ending in nine zero one two");
  await expect(page.getByRole("heading", { name: "Result" })).toBeVisible();

  await page.getByRole("link", { name: "Receipts" }).click();
  await page.getByRole("button", { name: "What did you do?" }).first().click();
  await expect(page.getByRole("status")).toContainText("I opened the website");
});

test("submit request: secret, rejects non-confirmation, succeeds on yes", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Type instead (dev)").fill("submit a meter check request");
  await page.getByRole("button", { name: "Send" }).click();
  // Decline the saved number and say it instead (the text box doubles as the mic).
  await expect(page.getByRole("status")).toContainText("Shall I use your saved number");
  await page.getByRole("button", { name: "No" }).click();
  await expect(page.getByRole("status")).toContainText("12-digit service number");
  await page.getByLabel("Type instead (dev)").fill("1234 5678 9012");
  await page.getByRole("button", { name: "Send" }).click();

  const pin = page.getByLabel("Enter your secret PIN");
  await expect(pin).toBeVisible({ timeout: 30_000 });
  await pin.fill("4821");
  await page.getByRole("button", { name: "Submit" }).click();

  const dialog = page.getByRole("alertdialog");
  await expect(dialog).toBeVisible({ timeout: 30_000 });
  await expect(dialog).toContainText("ending in nine zero one two");
  await expect(page.getByRole("button", { name: "No" })).toBeFocused();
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

test("axe (incl. color contrast) on home, practice, settings", async ({ page }) => {
  for (const path of ["/", "/practice", "/settings", "/receipts"]) {
    await page.goto(path);
    await page.waitForLoadState("networkidle");
    const r = await new AxeBuilder({ page }).analyze();
    expect(r.violations, `${path}: ${JSON.stringify(r.violations.map((v) => v.id))}`).toEqual([]);
  }
});
