import { expect, test } from "@playwright/test";

import { confirmStep, expectAccessible, signIn } from "./helpers";

/** Ends with a returned draft being dropped, so the rules in force stay as they were. */
test("a manager tunes a rule, sees what it would do, and cannot approve it alone", async ({ browser }) => {
  test.setTimeout(180_000);
  const thu = await signIn(browser, "thu.manager");
  await thu.getByRole("link", { name: "Luật phát hiện" }).click();
  await thu.getByRole("button", { name: "Sửa luật" }).click();
  await thu.waitForURL(/\/rules\/\d+$/);
  const address = thu.url();
  await expectAccessible(thu);

  await thu.getByLabel("Chuyển cho rất nhiều người: Số người nhận trong 1 giờ từ").fill("20");
  await thu.getByRole("button", { name: "Lưu và chạy thử" }).click();
  await expect(thu.getByRole("heading", { name: "Kết quả chạy thử" })).toBeVisible({ timeout: 90_000 });
  await expect(thu.getByText("số người nhận trong 1 giờ: 10 → 20")).toBeVisible();
  await expectAccessible(thu);

  await thu.getByLabel("Lý do sửa").fill("Bớt cảnh báo.");
  await confirmStep(thu, "Gửi duyệt");
  await expect(thu.getByText("phải để quản lý khác duyệt")).toBeVisible();
  await expect(thu.getByRole("button", { name: "Duyệt và bật" })).toHaveCount(0);

  const binh = await signIn(browser, "binh.manager");
  await binh.goto(address);
  await expect(binh.getByText("Bớt cảnh báo.")).toBeVisible();
  await expect(binh.getByRole("button", { name: "Duyệt và bật" })).toBeVisible();
  await binh.getByText("Trả lại", { exact: true }).first().click();
  await binh.getByLabel("Cần sửa gì").fill("Nói rõ hơn.");
  await binh.getByRole("button", { name: "Trả lại", exact: true }).click();
  await expect(binh.getByRole("button", { name: "Duyệt và bật" })).toHaveCount(0);

  await thu.reload();
  await expect(thu.getByText("Nói rõ hơn.")).toBeVisible();
  await confirmStep(thu, "Bỏ bản nháp");
  await expect(thu.getByText("Đã bỏ").first()).toBeVisible();
});
