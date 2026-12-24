# Nhật ký làm việc

Mục mới nhất nằm trên. Mỗi mục ghi: đã làm, quyết định, phát hiện, kiểm tra, còn lại.

---

## 2026-12-24 · Dọn comment, bước 0: chuẩn bị

**Đã làm**
- Thêm `.gitattributes`, đổi 292 file trên máy từ CRLF sang LF. Trong git các file này vốn đã là LF nên nội dung không đổi.
- Viết [quy tắc comment](engineering/COMMENT_STYLE.md) và mở nhật ký này.

**Quyết định**
- Comment sửa thẳng trên `dev`, không mở PR. Task có sửa code thì làm trên nhánh riêng rồi mở PR vào `dev`.
- Không ghi dòng co-author trong commit.

**Kiểm tra**
- Mốc test trước khi sửa (`pytest tests/unit`, Python 3.10, 12 phút 18 giây): **394 đạt, 28 hỏng, 26 bỏ qua**.
- 28 test hỏng **có sẵn từ trước**, chưa tìm nguyên nhân: `test_gold_features` 10, `test_cycle_features` 7, `test_account_edges` 4, `test_gold_incremental` 2, `test_packaging` 2, `test_velocity_parity` 2, `test_shared_network_names` 1.

**Còn lại**
- 28 test hỏng cần xử lý trong task dựng nền chạy được.

---

## Trước 2026-12-24 · Lên kế hoạch

**Đã làm**
- Xác định bài toán, nghiệp vụ, điểm đau, lộ trình, kiến trúc: [RESTRUCTURE_PLAN.md](RESTRUCTURE_PLAN.md), [product/](product/), [architecture/](architecture/).
- Tài liệu và bản mẫu giao diện bấm được: [ui/](ui/).
- Tạo nhánh `dev`. `main` chỉ nhận merge khi `dev` ổn định.
- Rà comment: 282 file, khoảng 7.900 dòng comment và docstring, 5.390 dòng nằm trong các khối từ 6 dòng trở lên.
