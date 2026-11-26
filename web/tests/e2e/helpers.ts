import { expect, type Page } from "@playwright/test";

export const MATCH = 3754251; // West Ham v Liverpool, 2 Jan 2016, dev split; first alert at ~10'

export async function startMatch(page: Page, speed = "20x"): Promise<void> {
  await page.goto("/");
  await page.locator(`button.card[data-match-id="${MATCH}"]`).first().click();
  await page.getByRole("dialog").getByLabel("Replay speed").selectOption({ label: speed });
  await page.getByRole("button", { name: "Start replay" }).click();
  await expect(page).toHaveURL(new RegExp(`#/match/${MATCH}`));
  await expect(page.locator(".clock .minute")).not.toHaveText("–");
}

export async function api<T>(page: Page, path: string, init?: { method?: string; body?: unknown }): Promise<T> {
  const r = await page.request.fetch(path, {
    method: init?.method ?? "GET",
    data: init?.body,
    headers: { "Content-Type": "application/json" },
  });
  expect(r.ok()).toBeTruthy();
  return (await r.json()) as T;
}
