import { expect, test } from "@playwright/test";

import { claim, confirmStep, expectAccessible, signIn } from "./helpers";

// Calls the real model, about 0.003 USD a run.
test.skip(process.env.LLM_ENABLED !== "true", "the assistant is off");

test("the assistant helps after an assessment and decides nothing", async ({ browser }) => {
  test.setTimeout(240_000);
  const lan = await signIn(browser, "lan.investigator");
  const address = await claim(lan);
  await expect(lan.getByRole("heading", { name: /Trợ lý AI/ })).toHaveCount(0);

  await lan.getByLabel("Chưa chắc", { exact: true }).check();
  await lan.getByLabel("Vì sao", { exact: true }).fill("Cần xem thêm lịch sử.");
  await confirmStep(lan, "Lưu nhận định");

  await expect(lan.getByRole("heading", { name: /Trợ lý AI/ })).toBeVisible();
  await expect(lan.getByRole("heading", { name: "Điều đáng ngờ" })).toBeVisible({ timeout: 90_000 });
  await expect(lan.getByRole("heading", { name: "Chưa biết" })).toBeVisible();
  // Its suggestion waits behind a click, and no token or bracket reaches the reader.
  await expect(lan.locator("#assistant details").filter({ hasText: "gợi ý kết luận" }).locator("p").first()).toBeHidden();
  await expect(lan.locator("#assistant")).not.toContainText(/TK_\d|KH_\d|\{E\d/);
  await expectAccessible(lan);

  await lan.getByLabel("Câu hỏi cho trợ lý").fill("Tài khoản này đã giao dịch với bao nhiêu bên?");
  await lan.getByRole("button", { name: "Hỏi", exact: true }).click();
  await expect(lan.getByText("Đang tìm trong bằng chứng…")).toBeVisible();
  await expect(lan.getByText("Đang tìm trong bằng chứng…")).toHaveCount(0, { timeout: 90_000 });
  await expect(lan.getByText("AI chưa trả lời được")).toHaveCount(0);

  // A point leads to the transfers it rests on.
  await lan.locator("#assistant summary", { hasText: "Dựa vào" }).first().click();
  const link = lan.locator("#assistant details[open] a", { hasText: "giao dịch" }).first();
  if (await link.count()) {
    await link.click();
    await expect(lan.locator("tr[data-marked=true]").first()).toBeVisible();
    await lan.goto(address);
  }

  await lan.getByLabel("Đáng ngờ, cần báo cáo").check();
  await lan.getByLabel("Lý do", { exact: true }).first().fill("Không thấy lý do kinh doanh.");
  await confirmStep(lan, "Lưu kết luận");
  await lan.getByRole("navigation", { name: "Phần của vụ việc" }).getByRole("link", { name: "Báo cáo" }).click();
  await lan.getByRole("button", { name: "Nhờ AI viết nháp" }).click();
  await expect(lan.getByText("Bản nháp của AI")).toBeVisible({ timeout: 90_000 });
  await expect(lan.getByLabel("IV.3. Mô tả sự việc")).toHaveValue("");
  await lan.getByRole("button", { name: "Chép vào báo cáo" }).click();
  await expect(lan.getByLabel("IV.3. Mô tả sự việc")).not.toHaveValue("");
  await expectAccessible(lan);
  if (process.env.SHOTS) await lan.screenshot({ path: `${process.env.SHOTS}/report.png`, fullPage: true });
  await lan.goto(address);
  if (process.env.SHOTS) await lan.screenshot({ path: `${process.env.SHOTS}/assistant.png`, fullPage: true });
});
