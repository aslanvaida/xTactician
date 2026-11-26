import { expect, test, type Page } from "@playwright/test";
import { MATCH, api, startMatch } from "./helpers";

// Screenshot review set (docs/screenshots/). Not an assertion suite: run with
// `npx playwright test screenshots` after the e2e suite.
const OUT = "../docs/screenshots";
test.describe.configure({ mode: "serial" });

async function setTheme(page: Page, theme: "dark" | "light") {
  await page.addInitScript((t) => localStorage.setItem("xt-theme", t), theme);
}

test("prepare: replay at max speed, then pause at 35:00", async ({ page }) => {
  await startMatch(page, "max");
  await api(page, `/api/matches/${MATCH}/control`, { method: "POST", body: { action: "pause" } });
  await api(page, `/api/matches/${MATCH}/control`, { method: "POST", body: { action: "seek", value: 2100 } });
  await expect(page.locator(".clock .minute")).toHaveText("35'", { timeout: 30_000 });
});

for (const theme of ["dark", "light"] as const) {
  test(`screens (${theme})`, async ({ page }) => {
    await setTheme(page, theme);
    await page.goto("/");
    await expect(page.locator("button.card").first()).toBeVisible();
    await page.screenshot({ path: `${OUT}/lobby-${theme}.png` });

    await page.goto(`/#/match/${MATCH}?team=40`);
    await expect(page.locator(".feed .card").first()).toBeVisible({ timeout: 30_000 });
    await page.waitForTimeout(1500);
    await page.screenshot({ path: `${OUT}/live-${theme}.png` });
    await page.screenshot({ path: `${OUT}/live-full-${theme}.png`, fullPage: true });

    await page.locator(".feed .cites .fn").first().click();
    await expect(page.getByRole("dialog", { name: "Evidence" })).toBeVisible();
    await page.waitForTimeout(600);
    await page.screenshot({ path: `${OUT}/evidence-${theme}.png` });
    await page.keyboard.press("Escape");

    await page.goto(`/#/match/${MATCH}?team=40&tab=scouting`);
    await expect(page.locator(".dists figure").first()).toBeVisible();
    await page.waitForTimeout(800);
    await page.screenshot({ path: `${OUT}/scouting-${theme}.png`, fullPage: true });

    await page.goto(`/#/match/${MATCH}?team=40&tab=hood`);
    await expect(page.locator(".wf .row").nth(3)).toBeVisible({ timeout: 20_000 });
    await page.getByRole("button", { name: "Recompute in-process" }).click();
    await expect(page.locator(".det .mark")).toHaveText(/identical/, { timeout: 30_000 });
    await page.screenshot({ path: `${OUT}/hood-${theme}.png`, fullPage: true });
  });
}

for (const theme of ["dark", "light"] as const) {
  test(`recap at full time (${theme})`, async ({ page }) => {
    await api(page, `/api/matches/${MATCH}/control`, { method: "POST", body: { action: "speed", value: 0 } });
    await api(page, `/api/matches/${MATCH}/control`, { method: "POST", body: { action: "resume" } });
    await setTheme(page, theme);
    await page.goto(`/#/match/${MATCH}?team=40&tab=recap`);
    await expect(page.locator(".recap .summary")).toBeVisible({ timeout: 120_000 });
    await page.waitForTimeout(600);
    await page.screenshot({ path: `${OUT}/recap-${theme}.png`, fullPage: true });
  });
}

test("mobile live view (single column)", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`/#/match/${MATCH}?team=40`);
  await expect(page.locator(".clock .minute")).toBeVisible();
  await page.waitForTimeout(1200);
  await page.screenshot({ path: `${OUT}/live-mobile-dark.png` });
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
});
