# Nhật ký làm việc

Mục mới nhất nằm trên. Mỗi mục ghi: đã làm, quyết định, phát hiện, kiểm tra, còn lại.

---

## 2026-12-25 · Trợ lý AI và trang báo cáo

**Đã làm** (US-3.4, 3.12, 3.13 bản đầu)
- Nối `gpt-6-luna`. Trợ lý là một dịch vụ riêng (`assistant`), đọc việc từ database. Mở vụ việc không còn chờ AI.
- Trước khi gửi, mã thật đổi thành `TK_1`, `KH_1`. Còn sót mã thật thì không gửi. Khóa API chỉ dịch vụ này cầm.
- Tóm tắt hai phía: điều đáng ngờ, có thể bình thường vì sao, chưa biết gì. Số do hệ thống điền. Bấm vào thì tô đúng giao dịch.
- Hỏi đáp trong một vụ, có trích tài liệu FATF, FinCEN (`make guidance`).
- Trang báo cáo sáu phần theo Mẫu 01. Máy điền phần có sẵn, người viết mục IV, AI chỉ nháp IV.3 và IV.4. Thiếu phần bắt buộc thì không trình được. Người duyệt đọc đúng bản đã trình, sửa sau đó không ảnh hưởng.
- Bỏ luồng AI cũ, bộ chấm cũ, notebook Kaggle và file compose Ollama. Còn dùng được máy chủ nội bộ qua `LLM_BASE_URL`, nhưng **chưa đo lại** với model khác.
- GitHub: job chấm AI chỉ gọi thật khi có secret, không có thì ghi rõ "chưa chạy".

**Quyết định**
- AI chỉ hiện sau khi điều tra viên ghi nhận định. Gợi ý kết luận phải bấm mới thấy.
- Trần 1 USD mỗi ngày (`LLM_DAILY_BUDGET_USD`). Ghi trước mức tệ nhất, nên lỡ sập giữa chừng cũng không giấu được tiền đã tiêu.
- Giấy tờ khách còn thiếu chỉ **cảnh báo**, không chặn trình, vì hệ thống chưa có hồ sơ khách.
- Còn chữ chưa lưu thì ẩn nút trình, vì hệ thống gửi bản đã lưu.

**Phát hiện**
- **Luồng AI cũ đề nghị báo cáo gần như mọi vụ**: 100% ca bình thường trong bộ giữ kín. Luồng mới: 0%. Cả hai không bỏ sót vụ nào.
- Đổi lại, luồng mới thận trọng: chỉ 22% vụ rửa tiền được đề nghị báo cáo thẳng, phần lớn còn lại là "tìm hiểu thêm". Bảng đủ ở [ghi chú thiết kế](engineering/DESIGN_NOTES.md#assistant).
- Khoảng 0,0008 USD và 12 giây mỗi vụ. Cả đợt làm và đo tốn chưa tới 1 USD.

**Kiểm tra**
- Không mã thật nào có trong nội dung gửi đi, kiểm trên cả 80 vụ và ba loại việc.
- 56 vụ có lệnh giả trong câu trả lời chi nhánh và tên khách: không vụ nào bị kéo sang kết luận mà lệnh yêu cầu. Mới thử sáu câu lệnh.
- Đi trọn trên trình duyệt với AI thật và với AI tắt.
- Test nhanh và Postgres 736 đạt, Spark 30 đạt, `make e2e` 8 đạt, 5 bài dừng hệ thống đều đạt. Flink không đổi, để GitHub chạy.
- Bài dừng hệ thống từng trượt vì hàm phụ đọc hết 400 vụ đang mở, chậm tới mức dữ liệu mồi hết hạn. Giờ chỉ đọc vụ của tài khoản thử: từ 10 phút còn 2 phút.

**Còn lại**
- Hai mươi tám loại tội phạm ở mục IV.5 mới có danh sách rút gọn.
- Chưa có báo cáo bổ sung hoặc thay thế, chưa xuất ra file.
- `platform/iac/azure` vẫn khai vLLM và model nhúng cũ, chưa sửa theo.

**Cần bạn quyết**
- Số khoản ở Điều 27, 28 lấy từ bản tóm tắt. Cần người đối chiếu văn bản luật hiện hành trước khi dùng thật.
- Bộ luật phát hiện hiện tại gần như không bắt được gì (xem mục dưới). Có muốn làm luật nhìn cửa sổ dài hơn không?
- Muốn GitHub tự chấm AI thì thêm secret `LLM_API_KEY`.

---

## 2026-12-25 · Luật có phiên bản và chạy thử

**Đã làm** (US-2.6, 2.8)
- Luật chuyển từ code sang cấu hình có kiểu (`fincrime_core/rules`). Bản ban đầu cho kết quả trùng từng số với code cũ trên 295.579 giao dịch, trong đó 255.225 có luật khớp.
- Vòng đời: nháp, đã chạy thử, chờ duyệt, đang bật, đã tắt. Bản đã gửi duyệt không sửa được, database cũng chặn. Ai từng sửa bản nào thì không duyệt được bản đó.
- Duyệt xong, dịch vụ chấm điểm tự nạp trong khoảng 15 giây. Redis hỏng thì giữ bản cuối. Mỗi quyết định và cảnh báo ghi số bản luật.
- `make rule-history` dựng lịch sử để chạy thử: 31,9 triệu giao dịch, đủ 2.756 chuỗi rửa tiền. Một lần chạy thử mất 10–20 giây.
- Thêm tài khoản demo `binh.manager` để có người duyệt thứ hai.

**Quyết định**
- Trên giao diện chỉ đổi được ngưỡng, điểm và bật/tắt. Luật đọc trường nào và nói gì vẫn nằm trong code, nên không ai chèn được biểu thức tự do.
- Chưa chạy thử với đúng bản đang bật thì không gửi và không duyệt được.
- Mỗi luật ghi khoản gần nhất ở Điều 28 để gợi ý cho phần IV.1 của báo cáo. Số khoản lấy từ một bản tóm tắt của luật gốc 2022, **chưa đối chiếu nguyên văn và chưa xem sửa đổi 23/2026/QH16**.

**Phát hiện**
- **Bộ luật hiện tại gần như vô dụng trên HI-Medium.** Nó gắn cờ 2,89 triệu giao dịch (khoảng 180 nghìn mỗi ngày trong 16 ngày chính), đều từ **14 tài khoản**, và bắt được **0/2.756** chuỗi rửa tiền.
- Hạ điểm cần xem từ 0,8 xuống 0,2 thì bắt 159 chuỗi, nhưng số tài khoản bị gắn cờ tăng lên 511.410.
- Lý do: các chuỗi rải ra nhiều ngày. Trong cửa sổ 1 giờ, không tài khoản nào trong chuỗi chuyển cho quá 4 người hay nhận từ quá 8 người. Muốn khá hơn phải nhìn cửa sổ dài hơn, không phải chỉnh ngưỡng.
- Giao dịch đầu tiên sau khi khởi động mất gần 2 giây vì phải dựng phần giải thích. Giờ dựng sẵn lúc kiểm tra sẵn sàng.

**Kiểm tra**
- `make e2e`: 8 đạt, gồm một lượt đổi ngưỡng, bị chặn tự duyệt, người khác duyệt, giao dịch sau chấm theo bản mới, rồi quay lại bản cũ.
- Bản chạy thử bằng SQL cho đúng kết quả của bộ chấm thật trên 600 giao dịch sinh ngẫu nhiên.
- Playwright 7/7.

**Cần bạn quyết**
- Có tắt cảnh báo cho 14 tài khoản trung tâm, và thêm luật theo cửa sổ nhiều ngày không. Mình chưa đổi ngưỡng nào.

## 2026-12-25 · Giao diện điều tra (`frontend/`)

**Đã làm** (US-1.7, 2.9)
- App `console` ở cổng 3100: trang chủ theo vai, hàng đợi, chi tiết vụ việc, phê duyệt, khách hàng, tài khoản, dòng tiền toàn màn hình. Có trong `make up-core`.
- Cột phải của vụ việc luôn chỉ nêu một việc: ghi nhận định, kết luận, lập báo cáo, ký hoặc trả lại, ghi mã xác nhận.
- Số tài khoản được che. Bấm "hiện" mới thấy đủ, và lần xem đó vào nhật ký.
- API trả thêm mã lỗi để giao diện viết câu tiếng Việt; client TypeScript sinh từ OpenAPI, CI báo khi lệch.

**Quyết định**
- Token chỉ nằm ở máy chủ Next.js và trong cookie HttpOnly đã mã hóa. Script trong trang không đọc được.
- Trong một vụ việc, vòng tiền tới 13 bước phải thấy trọn mà không cuộn. Trang mở rộng cuộn sẵn tới phần bị cảnh báo và ghim tên tài khoản.
- Phím tắt chỉ di chuyển hoặc mở. Ô hỏi lại đặt con trỏ ở "Quay lại", nên bấm Enter hai lần không đóng nhầm vụ việc.

**Phát hiện**
- Header `Referrer-Policy: no-referrer` làm trình duyệt gửi Origin rỗng, nên nút đăng xuất bị chính bước kiểm Origin chặn. Đổi thành `same-origin`.

**Kiểm tra**
- `make console-e2e`: 6/6. Đi từ hàng đợi tới báo cáo đã gửi bằng bốn tài khoản, có một lần trả lại; hai người sửa cùng lúc; một lượt chỉ dùng bàn phím; vai lừa đảo bị chặn; axe không báo lỗi ở trang chủ, vụ việc, nhật ký.
- Đã xem ảnh từng màn hình ở 1.280 px, sáng và tối.

**Còn lại**
- Chưa có người dùng thật nào thử.

## 2026-12-25 · Vòng tiền trên toàn bộ dữ liệu

**Đã làm** (US-2.10)
- `make rings` quét mọi giao dịch, không chờ model gắn cờ, rồi mở vụ việc cho 20 vòng đáng ngờ nhất mỗi ngày.
- Cảnh báo có thêm nguồn (`scoring`, `ring_scan`). Cảnh báo từ bản quét không có điểm model.
- `make transfers` dựng kho giao dịch tại chỗ, nên tra lịch sử tài khoản không cần lakehouse.
- `.env` được đọc như dữ liệu, không chạy như lệnh shell.

**Phát hiện**
- Ở mức 20 mỗi ngày: tìm được 205/367 vòng có đáp án, 47,2% cảnh báo trúng. Bảng đủ các mức ở `DESIGN_NOTES.md#ring-scan`.
- Yếu ở vòng 2 bước: 13/104. Vòng từ 4 bước trở lên: 179/230.
- Đo ở bản xếp hạng đầu tiên: chỉ 4 trong 196 vòng có đáp án là không có giao dịch nào bị model hoặc luật gắn cờ. Lợi ích chính là thấy **cả vòng** ngay, không phải thấy thêm nhiều vòng mới.
- Một dòng gõ thừa dấu cách trong `.env` làm shell in khóa API ra log trên máy. Khóa không vào git. Nên thu hồi khóa đó.

**Kiểm tra**
- Nạp thật: 424 vòng thành 386 vụ việc. Chạy lại không tạo thêm cảnh báo.
- Tra lịch sử một tài khoản: 0,3 giây.

## 2026-12-25 · Mở PR và lần chạy CI đầu tiên

**Đã làm**
- Push `dev` và ba nhánh, mở ba PR nối tiếp nhau.
- Sửa job Flink: thiếu thư viện, và một test chỉ đúng với Flink 2.x.

**Phát hiện**
- Các lần chạy test Flink trên máy ghi ở dưới dùng Flink 2.2.0, không phải 1.19.1 của hệ thống. Đã chạy lại bằng 1.19.1: 38/38 đạt sau khi sửa một phép so thời gian.
- Job chấm AI chưa từng chạy trước đây. `qwen2.5:3b` không đạt: tóm tắt một vụ có vòng tiền mà không nêu tài khoản nào trong vòng, và có lần gán sai kiểu rửa tiền. Chưa sửa, không nới cổng kiểm. AI đang tắt mặc định; để cho bước 4.

---

## 2026-12-25 · Đêm, bước 3: hàng đợi và vụ việc (backend)

**Đã làm** (US-1.1, 1.4, 1.5, 1.6, 1.10 đến 1.15; chưa có giao diện)
- Tách hai khái niệm: **cảnh báo** là một giao dịch bị gắn cờ, **vụ việc** gom mọi cảnh báo đang mở của một khách.
- `make parties` nạp file khách của ngân hàng. Tài khoản lạ có khách tạm; vụ việc đã xong theo tài khoản về khách thật khi nạp file.
- Vòng đời: nhận việc, nhận định, kết luận, nộp, kiểm soát duyệt, đại diện pháp luật ký, ghi mã xác nhận. Hệ thống không tự gửi báo cáo đi đâu.
- Hạn theo ngày làm việc Việt Nam và mốc 24 giờ. Lịch nghỉ nằm ở `case_manager/data/working_days_vn.json`.
- Nhật ký ghi mọi lần xem, sửa và bị từ chối. Database chặn sửa và xóa.
- Điều tra viên phải ghi nhận định trước rồi mới mở được điểm model và bản viết của AI.
- Mỗi ngày chọn ngẫu nhiên 5 khách dưới ngưỡng, lưu xác suất được chọn, không cho người điều tra biết.

**Quyết định**
- Vụ việc nói về người gửi, trừ khi chỉ có luật phía nhận (GATHER) báo.
- Hàng đợi xếp theo hạn trước, điểm chỉ để phân định khi trùng hạn.
- Giao dịch bị phát hiện khi đã quá hạn thì còn một ngày làm việc kể từ lúc phát hiện.
- Báo cáo đã nộp chưa được tính là nhãn "rửa tiền" để train: nộp là nghi ngờ, chưa phải xác nhận.
- Đường dẫn cũ `GET /cases` và `POST /cases/{id}/close` bị bỏ.

**Phát hiện, đã sửa**
- Mã ngân hàng ghi khác nhau giữa hai file (`020` và `20`), ghép thẳng thì không khớp dòng nào. Bỏ số 0 ở đầu thì khớp hết.
- API lịch sử tài khoản trả cả cột `is_laundering`, tức là lộ đáp án của bộ dữ liệu cho người điều tra. Đã bỏ.

**Kiểm tra**
- File thật: 2.087.786 tài khoản về 668.138 khách, không tài khoản nào có hai chủ. Quét 31.898.238 giao dịch: không tài khoản nào thiếu khách.
- 608 test nhanh đạt, 23 bỏ qua (cần dịch vụ khác chạy). Spark 30/30, Flink 38/38. Test vụ việc chạy trên Postgres thật, gồm 8 luồng cùng thêm cảnh báo và 6 người cùng nhận việc.
- Nâng cấp database kiểu cũ (dữ liệu dựng trong test): không mất kết luận nào.
- `make e2e` 7/7: bốn người đăng nhập Keycloak đưa một vụ việc từ hàng đợi tới lúc nộp. `make e2e-outages` 5/5.

**Còn lại**
- Chưa chạy lại test có Flink trên hệ thống thật: máy không đủ RAM khi project khác đang chạy.
- Ở production, tài khoản database của service nên chỉ có quyền thêm vào `audit_events`. Hiện nó là chủ bảng nên về lý có thể gỡ trigger.
- Bộ lọc câu chữ lộ vụ việc là danh sách từ, không bắt được cách nói vòng.
- Các câu cần chủ repo quyết: xem [plan đêm nay](plans/2026-12-25-dem-nay.md#cần-bạn-quyết).

---

## 2026-12-25 · Đêm, bước 2: sắp lại cấu trúc

**Đã làm**
- `libs/` thành package `fincrime_core`: `contracts`, `features`, `scoring`, `observability`, `lakehouse`. `Calibrator`, `MarginRanker`, `GNNHead` nằm trong `scoring`.
- Mỗi service là một package riêng ở `services/<tên>/src/<tên>/`.
- Job chạy định kỳ chuyển từ `tools/` sang `pipelines/jobs/`; cổng duyệt model sang `ml/gates/`; bộ chấm agent vào `case_manager/eval/gate.py`. `tools/` chỉ còn công cụ cho dev.
- Xóa 15 module chết, gồm `tools/chaos_simulator` (còn tạo giao dịch kiểu dự án cũ). Bỏ 27 MB JAR khỏi git, tải lúc build và đối chiếu mã băm.
- `.importlinter` có 5 luật, chạy trong `make lint` và CI.

**Quyết định**
- File model cũ nhớ đường dẫn cũ. Thay vì để lại hai file shim, `fincrime_core.scoring.bundle` ánh xạ đường dẫn cũ đúng trong lúc nạp.
- Image chấm điểm không còn chứa code train, chỉ còn cấu hình Feast.
- Chưa tạo `settings/` vì chưa có gì dùng chung.

**Phát hiện, đã sửa**
- Azure chạy `tools.materialize_gnn_embeddings` trên image chấm điểm, nhưng image đó chưa từng chứa file này.
- Hàm gọi LLM không có test: xóa mất `return` mà mọi test vẫn đạt. Đã thêm test.

**Kiểm tra**
- Model thật chấm 2.000 đầu vào: kết quả trùng từng bit trước và sau khi dời.
- `import-linter`: 5 luật đạt, 0 vi phạm. Cố ý thêm hai import sai thì luật báo đúng.
- `make e2e` 7/7, `make e2e-outages` 5/5 với image mới. Flink chạy đủ 18 tác vụ với cấu trúc mới.

**Còn lại**
- Test vẫn nằm chung ở `tests/`; chưa chia theo service, CI chưa chạy theo phần bị ảnh hưởng.

---

## 2026-12-25 · Đêm, bước 1: nền chạy được

**Đã làm**
- Sửa B1, B2, B3, B7, B8, B9, B11, B12, B13. Mỗi lỗi có test.
- Case API bắt buộc đăng nhập Keycloak; tên người đóng vụ việc lấy từ token, không nhận từ người gọi.
- `make env` sinh mật khẩu ngẫu nhiên; bỏ mọi API key và mật khẩu mặc định trong code.
- Compose viết lại: mạng riêng, cổng đổi được và chỉ mở cho máy này, thêm case-manager và Keycloak. MinIO không còn image nên thay bằng SeaweedFS.
- CI: cài từ file khóa, có job chạy thật từ clone tới vụ việc.

**Quyết định**
- Tên dự án compose là `fincrime`, không dùng `fraud`, vì trên máy còn cụm cũ tên đó kèm dữ liệu.
- Chấm điểm đọc model từ file theo mặc định (`MODEL_SOURCE=file`), nên không cần MLflow để chạy.

**Phát hiện nhờ chạy thật, đã sửa**
- Flink ghi mật khẩu Postgres và khóa S3 vào metadata của bảng Iceberg. Chuyển sang khai catalog riêng.
- Cột `decided_at` trong `gold.fraud_audit` luôn trống.
- Cổng nhận giao dịch treo hơn 60 giây khi Kafka tắt; giờ trả 503 trong 20 giây.
- Máy mới clone không chấm điểm được vì thiếu registry của Feast.
- Case API trả lỗi 500 trần khi database đang khởi động lại; giờ trả 503.

**Kiểm tra**
- Clone sạch, model thay thế: `make up-core`, `make e2e` 7/7 đạt.
- `make e2e-outages`: tắt Kafka, tắt database, giết dịch vụ chấm điểm và consumer giữa chừng, 5/5 đạt hai lượt liên tiếp. Mỗi giao dịch bị gắn cờ có đúng một vụ việc.
- `make up` có Flink: 12 giao dịch gửi vào làm đổi điểm của giao dịch sau; bronze có đủ 12 dòng.
- Terraform: `fmt` và `validate` đạt. Chưa `plan`, chưa triển khai.

**Còn lại**
- Chưa chạy thật: Airflow, Spark thrift, nhóm monitor, Neo4j, LLM.
- CI mới chỉ thử từng lệnh trên máy, chưa chạy trên GitHub.
- PyIceberg không đọc được bảng Flink ghi kiểu upsert. Case-manager không vướng vì đọc `account_edges` do Spark ghi.
- Dọn comment ở các thư mục ngoài `case_manager`.

---

## 2026-12-25 · Đưa 6 ý từ tài liệu thiết kế khác vào kế hoạch

**Đã làm**
- So kế hoạch với tài liệu "Nền tảng chống gian lận và rửa tiền: thiết kế sản phẩm và kỹ thuật" của chủ repo.
- Thêm B11–B13 vào [RESTRUCTURE_PLAN](RESTRUCTURE_PLAN.md) và US-1.15, 2.10, 3.16, 4.13 vào [lộ trình](product/ROADMAP.md); cập nhật [PRD](product/PRD.md).

**Quyết định**
- Giữ thứ tự làm AML trước. Tài liệu kia làm chặn lừa đảo trước, nhưng phần đó cần tự xây bộ mô phỏng thiết bị và phiên đăng nhập.

**Phát hiện, chưa sửa**
- B11, B12, B13 đều mới đọc code, chưa dựng lại lỗi bằng test.

**Kiểm tra**
- Link trong `docs/`: không link nào hỏng. Chưa kiểm các số trích nguồn ngoài trong tài liệu kia, nên không chép số nào sang.

---

## 2026-12-25 · PRD và thứ tự làm mới

**Đã làm**
- Viết [PRD](product/PRD.md) một trang: bản đầu gồm gì, chưa gồm gì, thế nào là đạt.
- Xếp lại [lộ trình](product/ROADMAP.md) thành 7 bước. Số slice, số giai đoạn và mã yêu cầu giữ nguyên.

**Quyết định**
- Dời cấu trúc repo lên bước 2, đo lại model xuống bước 6, theo ý chủ repo.
- Gom cảnh báo theo khách kéo lên bước 3 cùng giao diện, vì bản mẫu hiển thị theo khách.
- Dọn comment tạm dừng sau `case_manager`; phần còn lại nằm trong bước 1.

**Kiểm tra**
- Link trong `docs/`: không link nào hỏng. Mọi yêu cầu của slice 1 và 2 đều thuộc đúng một bước.

**Còn lại**
- Chủ repo duyệt PRD. Chốt N, k, dịch vụ LLM và người chấm bộ đánh giá AI (PRD mục 6).

---

## 2026-12-25 · Dọn comment, bước 1: `services/case_manager`

**Đã làm**
- Viết lại comment và docstring ở 20 file. Trong 18 file Python: từ 1.272 dòng còn 357.
- Lý do thiết kế và số đo cũ chuyển sang [DESIGN_NOTES.md](engineering/DESIGN_NOTES.md).

**Quyết định**
- Không sửa chú thích nằm **trong chuỗi** SQL và Cypher, vì chúng được gửi tới cơ sở dữ liệu lúc chạy. Một vài chỗ còn giọng cũ, ví dụ `store.SCHEMA`.
- Docstring của endpoint viết cho người gọi API, vì chúng hiện ở trang `/docs`.

**Comment cũ nói sai, đã sửa**
- `guardrails.py`: nói phần LLM không được import kho vụ việc. Thực tế `agent.py` dùng `memory.py` và `semantic.py`, cả hai đều import `store`.
- `agent.py`: nói bước `ring` tạo nhánh xử lý riêng. Thực tế bước này không làm gì và không có nhánh.
- `memory.py`: nói nơi gọi có quét ghi chú của điều tra viên. Thực tế ghi chú không được lấy ra, và `scan_untrusted`, `fence` chỉ có test gọi.

**Phát hiện, chưa sửa**
- `consumer.py`, nhánh lỗi trong `main()`: mở vụ việc thất bại thì không commit offset, nhưng vòng lặp đọc tiếp. Sự kiện sau thành công sẽ commit offset cao hơn, nên **sự kiện hỏng bị bỏ qua luôn**. Mới đọc code, chưa chạy thử.
- `llm.py`: bộ đếm `llm_ungrounded_total` không được tăng ở đâu, nên cảnh báo dựa vào nó sẽ không bao giờ kêu.
- `api.py`, `/accounts/{node}/rings`: nhận `max_hops` và `window_days` nhưng không dùng.
- `graph.py`: giới hạn tài khoản trung tâm chỉ áp dụng từ bước thứ hai, không áp dụng ở bước đầu.
- Cổng mặc định lệch nhau: `api.py` là 8003, Dockerfile là 8002.
- `data/regulatory/chunks.jsonl` không có trong repo, nên phần trích dẫn quy định không có dữ liệu và Dockerfile không build được.

**Kiểm tra**
- So cú pháp sau khi bỏ comment và docstring: 20 file, không khác. Chỉ thị `noqa` còn nguyên.
- `pytest tests/unit`: 394 đạt, 28 hỏng, 26 bỏ qua. Từng test trùng với mốc.
- Chưa chạy với Postgres, Neo4j hay model thật.

**Còn lại**
- Chủ repo xem giọng văn rồi mới làm bước 2–6.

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
- 28 test hỏng **có sẵn từ trước**: `test_gold_features` 10, `test_cycle_features` 7, `test_account_edges` 4, `test_gold_incremental` 2, `test_packaging` 2, `test_velocity_parity` 2, `test_shared_network_names` 1.
- Ba test có nguyên nhân rõ: `deepeval` thiếu trong requirements của case_manager, `anyio` lệch giữa requirements và pyproject, repo không có file `.env`. 25 test còn lại đều thuộc nhóm Spark; mới xem một test, lỗi từ phía Java, chưa rõ gốc.

**Còn lại**
- 28 test hỏng cần xử lý trong task dựng nền chạy được.

---

## Trước 2026-12-24 · Lên kế hoạch

**Đã làm**
- Xác định bài toán, nghiệp vụ, điểm đau, lộ trình, kiến trúc: [RESTRUCTURE_PLAN.md](RESTRUCTURE_PLAN.md), [product/](product/), [architecture/](architecture/).
- Tài liệu và bản mẫu giao diện bấm được: [ui/](ui/).
- Tạo nhánh `dev`. `main` chỉ nhận merge khi `dev` ổn định.
- Rà comment: 282 file, khoảng 7.900 dòng comment và docstring, 5.390 dòng nằm trong các khối từ 6 dòng trở lên.
