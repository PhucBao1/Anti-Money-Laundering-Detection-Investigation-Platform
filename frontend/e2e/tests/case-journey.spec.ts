import { expect, test } from "@playwright/test";

import { claim, confirmStep, expectAccessible, signIn, writeReport } from "./helpers";

test("a case goes from the queue to a filed report through four people", async ({ browser }) => {
  const lan = await signIn(browser, "lan.investigator");
  await expectAccessible(lan);
  const address = await claim(lan);
  await expect(lan.getByRole("heading", { name: "Vì sao cần xem" })).toBeVisible();
  await expect(lan.getByRole("heading", { name: "Dòng tiền" })).toBeVisible();
  await expectAccessible(lan);

  // The scores stay hidden until the investigator has an opinion of their own.
  await expect(lan.getByRole("heading", { name: "Điểm của hệ thống" })).toHaveCount(0);
  await lan.getByLabel("Đáng ngờ", { exact: true }).check();
  await lan.getByLabel("Vì sao", { exact: true }).fill("Tiền đi vòng rồi quay về đúng tài khoản cũ.");
  await confirmStep(lan, "Lưu nhận định");
  await expect(lan.getByRole("heading", { name: "Điểm của hệ thống" })).toBeVisible();

  // A question that would tip off the customer is stopped, and the text is kept.
  await lan.getByText("Hỏi chi nhánh", { exact: true }).last().click();
  await lan.getByLabel("Gửi tới").fill("Chi nhánh 1");
  await lan.getByRole("textbox", { name: "Câu hỏi Hỏi như công việc" }).fill("Khách này có rửa tiền không?");
  await lan.getByLabel("Cần trả lời trước").fill((await lan.getByLabel("Cần trả lời trước").getAttribute("max"))!);
  await confirmStep(lan, "Gửi câu hỏi");
  await expect(lan.getByText(/làm lộ việc điều tra.*rua tien/)).toBeVisible();
  await expect(lan.getByRole("textbox", { name: "Câu hỏi Hỏi như công việc" })).toHaveValue("Khách này có rửa tiền không?");

  await lan.getByLabel("Đáng ngờ, cần báo cáo").check();
  await lan.getByLabel("Lý do", { exact: true }).first().fill("Không thấy lý do kinh doanh.");
  await confirmStep(lan, "Lưu kết luận");
  // An unfinished report has no button to send it on.
  await expect(lan.getByText("Còn thiếu")).toBeVisible();
  await expect(lan.getByRole("button", { name: "Trình kiểm soát" })).toHaveCount(0);
  await writeReport(lan, "Khách chuyển tiền qua nhiều ngân hàng rồi nhận lại gần đủ.");
  await expectAccessible(lan);
  await confirmStep(lan, "Trình kiểm soát");
  await expect(lan.getByText("Đang chờ người kiểm soát")).toBeVisible();
  await expect(lan.getByRole("button", { name: "Đồng ý, chuyển ký" })).toHaveCount(0);

  const hoa = await signIn(browser, "hoa.controller");
  await hoa.goto("/approvals");
  await hoa.goto(`${address}?tab=report`);
  await expect(hoa.getByText("nhận lại gần đủ")).toBeVisible();
  await hoa.getByText("Trả lại cho người lập").click();
  await hoa.getByLabel("Cần sửa gì").fill("Ghi thêm số tiền.");
  await hoa.getByRole("button", { name: "Trả lại", exact: true }).click();
  await expect(hoa.getByRole("button", { name: "Đồng ý, chuyển ký" })).toHaveCount(0);

  await lan.goto("/cases?queue=returned");
  await expect(lan.locator("tbody tr").first()).toBeVisible();
  await lan.goto(address);
  await expect(lan.getByText("Ghi thêm số tiền.")).toBeVisible();
  await writeReport(lan, "Bản sửa: đã ghi số tiền.");
  await confirmStep(lan, "Trình kiểm soát");
  await expect(lan.getByText("Đang chờ người kiểm soát")).toBeVisible();

  await hoa.goto(address);
  await confirmStep(hoa, "Đồng ý, chuyển ký");
  await expect(hoa.getByText("Đang chờ đại diện pháp luật")).toBeVisible();

  const quang = await signIn(browser, "quang.legal");
  await quang.goto(address);
  await confirmStep(quang, "Ký báo cáo");
  await quang.getByLabel("Mã xác nhận").fill("CUC-E2E-1");
  await confirmStep(quang, "Ghi là đã gửi");
  await expect(quang.getByText("Đã gửi báo cáo giao dịch đáng ngờ")).toBeVisible();

  const son = await signIn(browser, "son.auditor");
  await son.goto(`${address}?tab=log`);
  await expect(son.getByRole("cell", { name: "Ký duyệt" })).toHaveCount(2);
  await expectAccessible(son);
});

test("two people changing one case do not overwrite each other", async ({ browser }) => {
  const lan = await signIn(browser, "lan.investigator");
  await claim(lan);
  await lan.getByLabel("Chưa chắc").check();
  await lan.getByLabel("Vì sao", { exact: true }).fill("đang viết dở");

  await (await signIn(browser, "minh.investigator")).close();
  const thu = await signIn(browser, "thu.manager");
  await thu.goto(lan.url());
  await thu.getByLabel("Điều tra viên").selectOption("minh.investigator");
  await thu.getByRole("button", { name: "Giao", exact: true }).click();
  await expect(thu.getByText("minh.investigator").first()).toBeVisible();

  await confirmStep(lan, "Lưu nhận định");
  await expect(lan.getByText("vừa được người khác thay đổi")).toBeVisible();
  await expect(lan.getByLabel("Vì sao", { exact: true })).toHaveValue("đang viết dở");
  await lan.getByRole("button", { name: "Tải bản mới" }).click();
  await expect(lan.getByText("Bạn chỉ xem được ở bước này")).toBeVisible();
});

test("a case can be closed with the keyboard alone", async ({ browser }) => {
  const page = await signIn(browser, "minh.investigator");
  // Pressed again if the page was not listening yet.
  await expect(async () => {
    await page.keyboard.press("n");
    await page.waitForURL(/\/cases\/case_/, { timeout: 5_000 });
  }).toPass();
  await expect(page.locator("[data-evidence]").first()).toBeVisible();
  await page.keyboard.press("j");
  await expect(page.locator("[data-evidence]").first()).toBeFocused();
  await page.keyboard.press("t");
  await expect(page.getByRole("heading", { name: "Diễn biến" })).toBeVisible();
  await page.keyboard.press("?");
  await expect(page.getByRole("dialog", { name: "Phím tắt" })).toBeVisible();
  await page.keyboard.press("Escape");

  const save = async (name: string) => {
    await page.keyboard.press("Tab");
    for (let i = 0; i < 4 && !(await page.getByRole("button", { name, exact: true }).first().evaluate((b) => b === document.activeElement)); i++) {
      await page.keyboard.press("Tab");
    }
    await page.keyboard.press("Enter");
    // Focus starts on "Quay lại": pressing Enter twice must not close a case.
    await expect(page.getByRole("dialog").getByRole("button", { name: "Quay lại" })).toBeFocused();
    await page.keyboard.press("Tab");
    await page.keyboard.press("Enter");
  };
  await page.keyboard.press("c");
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Tab");
  await page.keyboard.type("Hai công ty trả tiền hàng cho nhau.");
  await save("Lưu nhận định");
  await expect(page.getByRole("heading", { name: "Việc của bạn: kết luận" })).toBeVisible();
  await page.keyboard.press("c");
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Tab");
  await page.keyboard.type("Có hợp đồng mua bán.");
  await save("Lưu kết luận");
  await expect(page.getByText("Không đáng ngờ").first()).toBeVisible();
  await expect(page.getByRole("heading", { name: "Đã xong" })).toBeVisible();
});

test("an account number stays masked until asked for, and the look is recorded", async ({ browser }) => {
  const page = await signIn(browser, "son.auditor");
  await page.goto("/cases?queue=open");
  await page.locator("tbody a").first().click();
  await page.waitForURL(/\/cases\/case_/);
  const address = page.url();
  await page.getByText("Xem dưới dạng bảng").click();
  await expect(page.getByRole("cell", { name: /••••/ }).first()).toBeVisible();
  await page.getByRole("button", { name: /Hiện đủ số tài khoản/ }).first().click();
  await expect(page.locator("tbody a").first()).not.toContainText("••••");
  await page.goto(`${address}?tab=log`);
  await expect(page.getByRole("cell", { name: "Mở số tài khoản" }).first()).toBeVisible();
});

test("a fraud analyst is turned away and sees nothing of a case", async ({ browser }) => {
  const page = await (await browser.newContext()).newPage();
  await page.goto("/cases");
  await page.locator("#username").fill("vy.fraud");
  await page.locator("#password").fill(process.env.DEMO_USER_PASSWORD!);
  await page.locator("#kc-login").click();
  await expect(page.getByRole("heading", { name: "Tài khoản này không xem được vụ rửa tiền" })).toBeVisible();
  await expect(page.locator("table")).toHaveCount(0);
});

test("no token reaches the browser's scripts, and signing out ends the session", async ({ browser }) => {
  const page = await signIn(browser, "lan.investigator");
  const session = await page.evaluate(async () => ({
    cookie: document.cookie,
    body: JSON.stringify(await (await fetch("/api/auth/session")).json()),
  }));
  expect(session.cookie).not.toContain("session-token");
  expect(session.body).not.toMatch(/accessToken|refreshToken|eyJ/);
  await page.getByRole("button", { name: "Đăng xuất" }).click();
  await expect(page.locator("#username")).toBeVisible();
});
