import { expect, test } from "@playwright/test";
import { MATCH, api, startMatch } from "./helpers";

test.describe.configure({ mode: "serial" });

test("lobby hides scores and disables training matches", async ({ page }) => {
  const matches = await api<Record<string, unknown>[]>(page, "/api/matches");
  const keys = new Set(matches.flatMap((m) => Object.keys(m)));
  for (const k of ["home_score", "away_score", "score", "result"]) expect(keys.has(k)).toBe(false);
  await page.goto("/");
  const card = page.locator(`button.card[data-match-id="${MATCH}"]`);
  await expect(card).toContainText("West Ham United");
  await expect(card).not.toContainText(/\d\s*[-–:]\s*\d/); // no score pattern
  await page.getByRole("button", { name: /^show 190$/ }).click();
  const train = page.getByLabel("Training matches (disabled)").locator("button.card");
  await expect(train.first()).toBeDisabled();
  await expect(train.first()).toHaveAttribute("title", /ADR-008/);
});

test("20x until the first alert; a citation opens the same value", async ({ page }) => {
  await startMatch(page, "20x");
  const card = page.locator(".feed .card").first();
  await expect(card).toBeVisible({ timeout: 120_000 });
  const stripValue = (await card.locator(".strip p").innerText()).match(/^([\d.]+) xT/)?.[1];
  expect(stripValue).toBeTruthy();
  await card.locator(".cites .fn", { hasText: "alert evidence" }).first().click();
  const drawer = page.getByRole("dialog", { name: "Evidence" });
  await expect(drawer.locator(".value")).toHaveText(stripValue!);
  await expect(drawer).toContainText("Hot (Redis, live)");
  await page.keyboard.press("Escape");
  await expect(drawer).toBeHidden();
});

test("a suggested question gets a structured answer with citations", async ({ page }) => {
  await page.goto(`/#/match/${MATCH}?team=40`);
  await page.locator(".chips .chip").first().click();
  const answer = page.locator(".answers li").first();
  await expect(answer).toBeVisible();
  await expect(answer.locator(".chip").first()).toHaveText(/verified|template fallback|insufficient evidence|repaired/);
  expect(await answer.locator(".cites li").count()).toBeGreaterThan(0);
  await expect(answer.locator(".obs")).not.toBeEmpty();
});

test("seeking backwards rolls the clock, score and alerts back", async ({ page }) => {
  await page.goto(`/#/match/${MATCH}?team=40`);
  await expect(page.locator(".feed .card").first()).toBeVisible({ timeout: 60_000 });
  await api(page, `/api/matches/${MATCH}/control`, { method: "POST", body: { action: "pause" } });
  await api(page, `/api/matches/${MATCH}/control`, { method: "POST", body: { action: "seek", value: 300 } });
  await expect(page.locator(".clock .minute")).toHaveText(/^[1-6]'$/, { timeout: 20_000 });
  await expect(page.locator(".board .goals")).toHaveText("0:0");
  await expect(page.locator(".feed .card")).toHaveCount(0);
  await expect(page.locator(".feed .empty")).toContainText("needs 10 match-minutes");
  await api(page, `/api/matches/${MATCH}/control`, { method: "POST", body: { action: "resume" } });
});

test("the determinism check shows matching fingerprints", async ({ page }) => {
  await api(page, `/api/matches/${MATCH}/control`, { method: "POST", body: { action: "speed", value: 0 } });
  await page.goto(`/#/match/${MATCH}?team=40&tab=hood`);
  await expect(page.locator(".clock .minute")).toHaveText(/^(1[5-9]|[2-9]\d)'|\+/, { timeout: 30_000 });
  await page.getByRole("button", { name: "Re-run to here at max speed" }).click();
  await expect(page.locator(".det .mark")).toHaveText(/identical/, { timeout: 60_000 });
  const hashes = await page.locator(".det code").allInnerTexts();
  expect(hashes[0]).toBe(hashes[1]);
  await api(page, `/api/matches/${MATCH}/control`, { method: "POST", body: { action: "resume" } });
});

test("chaos 429 gives a degraded answer within 3 s", async ({ page }) => {
  await page.goto(`/#/match/${MATCH}?team=40&tab=hood`);
  await page.getByRole("button", { name: "Inject 429" }).click();
  const res = page.locator(".chaos .res");
  await expect(res).toContainText("template fallback");
  await expect(res).toContainText("degraded: true");
  const latency = Number((await res.locator(".num").innerText()).replace(/[^\d]/g, ""));
  expect(latency).toBeLessThan(3000);
});

test("the scouting as-of banner equals the match date", async ({ page }) => {
  await page.goto(`/#/match/${MATCH}?team=40&tab=scouting`);
  await expect(page.locator(".banner")).toContainText("before 2 Jan 2016; nothing on or after this date");
});

test("the full-time recap is gated until the final whistle, then labels weak labels", async ({ page }) => {
  await api(page, `/api/matches/${MATCH}/control`, { method: "POST", body: { action: "pause" } });
  await api(page, `/api/matches/${MATCH}/control`, { method: "POST", body: { action: "seek", value: 1200 } });
  await page.goto(`/#/match/${MATCH}?team=40&tab=recap`);
  await expect(page.locator(".recap .gated")).toContainText("final whistle", { timeout: 30_000 });
  await expect(page.locator(".recap .weak")).toContainText("Weak labels, not ground truth");
  await expect(page.locator(".recap .items")).toHaveCount(0);

  await api(page, `/api/matches/${MATCH}/control`, { method: "POST", body: { action: "speed", value: 0 } });
  await api(page, `/api/matches/${MATCH}/control`, { method: "POST", body: { action: "resume" } });
  await expect(page.locator(".recap .summary")).toBeVisible({ timeout: 120_000 });
  const recap = await api<{ available: boolean; items: unknown[]; summary: { n_alerts: number } }>(page, `/api/matches/${MATCH}/recap`);
  expect(recap.available).toBe(true);
  await expect(page.locator(".recap .items > li")).toHaveCount(recap.summary.n_alerts);
  await expect(page.locator(".recap .summary")).toContainText("base rate");
});
