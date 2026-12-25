import AxeBuilder from "@axe-core/playwright";
import { expect, type Browser, type Page } from "@playwright/test";

/** A browser of its own for each person, signed in through the real Keycloak page. */
export async function signIn(browser: Browser, username: string): Promise<Page> {
  const page = await (await browser.newContext()).newPage();
  await page.goto("/");
  await page.locator("#username").fill(username);
  await page.locator("#password").fill(process.env.DEMO_USER_PASSWORD!);
  await page.locator("#kc-login").click();
  await expect(page.getByText("Dữ liệu mô phỏng")).toBeVisible();
  return page;
}

/** Takes the next case. A new one can take a moment to come through Kafka. */
export async function claim(page: Page): Promise<string> {
  await expect(async () => {
    await page.getByRole("button", { name: "Lấy vụ tiếp theo" }).click();
    await page.waitForURL(/\/cases\/case_/, { timeout: 4_000 });
  }).toPass({ timeout: 40_000 });
  return page.url();
}

/** Presses the button and then the same one in the question that follows. */
export async function confirmStep(page: Page, name: string): Promise<void> {
  await page.getByRole("button", { name, exact: true }).first().click();
  await page.getByRole("dialog").getByRole("button", { name, exact: true }).click();
}

/** Fills in what the platform cannot know and saves it. */
export async function writeReport(page: Page, description: string): Promise<void> {
  await page.getByRole("navigation", { name: "Phần của vụ việc" }).getByRole("link", { name: "Báo cáo" }).click();
  await page.getByLabel(/^Khoản 2 Điều 28/).check();
  await page.getByLabel("Đã xong", { exact: true }).check();
  await page.getByLabel("IV.3. Mô tả sự việc").fill(description);
  await page.getByLabel("IV.4. Cơ sở nghi ngờ").fill("Không thấy lý do kinh doanh.");
  // Submitting sends the saved text, so it is not on offer while there is newer text.
  await expect(page.getByRole("button", { name: "Trình kiểm soát" })).toBeHidden();
  await page.getByRole("button", { name: "Lưu báo cáo" }).click();
  await expect(page.getByRole("button", { name: "Trình kiểm soát" })).toBeVisible();
}

export async function expectAccessible(page: Page): Promise<void> {
  const { violations } = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"]).analyze();
  expect(violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).slice(0, 3).join(" | ")}`)).toEqual([]);
}
