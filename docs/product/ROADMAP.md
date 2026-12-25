# Lộ trình theo slice

> Trạng thái: Draft · Ngày: 24/12/2026, xếp lại thứ tự 25/12/2026
> Nguồn: [PRD](PRD.md) (bản đầu gồm gì) · [PLATFORM_SCOPE](PLATFORM_SCOPE.md) (phạm vi, clone gì, khác gì) · [PRODUCT_RESEARCH](PRODUCT_RESEARCH.md) (lõi AML) · [BUSINESS_WORKFLOWS](BUSINESS_WORKFLOWS.md) · [PAIN_POINTS](PAIN_POINTS.md) · [AGENT_IMPACT](AGENT_IMPACT.md) · [UI_UX](../ui/UI_UX.md) · [TARGET_ARCHITECTURE](../architecture/TARGET_ARCHITECTURE.md) · [RESTRUCTURE_PLAN](../RESTRUCTURE_PLAN.md) (lỗi B1–B13 và cách dời repo)

## Nguyên tắc

- Mỗi slice đi từ dữ liệu tới màn hình và kết thúc bằng một demo chạy được kèm số đo.
- Slice là **nhóm tính năng**. Thứ tự làm nằm ở bảng [Thứ tự làm](#thứ-tự-làm), vì một slice có thể chia ra nhiều bước.
- Slice nào cũng có phần giao diện, test Playwright và biên bản chốt ghi cả tiêu chí **không đạt**.
- Mỗi model hoặc agent mới phải thắng cách đơn giản hơn trên cùng dữ liệu; không thắng thì ghi lại kết quả và dừng.
- PRD chung ở [PRD.md](PRD.md). Mỗi bước có tính năng mới (từ bước 3) thêm một PRD ngắn, viết ngay trước khi làm.

## Thứ tự làm

| Bước | Việc | Gồm | Xong khi |
|---|---|---|---|
| **1. Nền chạy được** (đã làm) | Dọn repo, lấy lại file thiếu, sửa lỗi, đăng nhập | Slice 0 trừ phần đo lại model và B10; US-1.9 | Một giao dịch thử thành vụ việc có điểm, giờ, tiền đúng; tắt từng phần giữa chừng không mất giao dịch hay vụ việc |
| **2. Sắp lại cấu trúc** | Dời thư mục, luật import | [Giai đoạn 4 của RESTRUCTURE_PLAN](../RESTRUCTURE_PLAN.md#10-lộ-trình) | Luồng ở bước 1 và mọi test cho kết quả như trước |
| **3. Giao diện và vụ việc** (đã làm) | Hàng đợi theo khách, chi tiết, duyệt hai người | US-1.1, 1.4 đến 1.7, 1.10 đến 1.15 | Xử lý xong một vụ trên giao diện |
| **4. Trợ lý AI** (đã làm bản đầu) | Tóm tắt, hỏi đáp, nháp báo cáo | Slice 3; phần nào vào bản đầu thì xem [PRD](PRD.md#3-bản-đầu-gồm-gì) | Nháp được duyệt, mọi số truy được về bằng chứng |
| **5. Luật và đồ thị** (đã làm) | Cấu hình luật, chạy thử luật, tìm vòng tiền trên toàn bộ giao dịch, đồ thị toàn màn hình | US-2.6, 2.8, 2.9, 2.10 | Đổi ngưỡng không sửa code, thấy trước tác động |
| **6. Đo lại và nâng model** | Đo lại model cũ trước, rồi mới thêm feature và model | Giai đoạn 2 của RESTRUCTURE_PLAN, B10; US-1.2, 1.3, 1.8, 2.1 đến 2.5, 2.7 | `docs/results.md` tái tạo bằng một lệnh |
| **7. Mở rộng** | Lừa đảo, biết khách hàng, quản trị | Slice 4, 5, 6 | Theo từng slice |

**Bản đầu là bước 1–4.** "Đã làm" nghĩa là có trên nhánh và đã qua test, chưa có người dùng thật thử. Phần còn thiếu của từng bước ghi trong [nhật ký](../WORKLOG.md).

**Vì sao thứ tự này**
- **Dời repo ở bước 2:** bước 1 cho một luồng chạy thật để kiểm việc dời, và giao diện, AI được viết thẳng vào chỗ đúng.
- **Model ở bước 6:** các phần khác chỉ lấy điểm qua API, nên thay model sau không phải sửa lại chúng.
- **Gom theo khách nằm ở bước 3, không để sau:** bản mẫu hiển thị theo khách. Làm giao diện theo giao dịch trước thì phải làm lại.

**Điều kiện đi kèm**
- Trước bước 6, không dùng số đo cũ (như PR-AUC 0,570) để giới thiệu hay so sánh, vì tập test bị méo.
- Không thêm feature hay model mới trước khi đo lại model cũ.
- Nếu sau bước 6 model không hơn luật đơn giản, dùng luật và ghi lại kết quả.

## Tổng quan

| Slice | Người dùng thấy gì | ML/DL | Agent |
|---|---|---|---|
| **0. Nền tin được** | Clone về chạy được, điểm số thật | Đo lại hai model cũ | Sửa đầu vào cho agent |
| **1. Hàng đợi và console** | Đăng nhập, mỗi ngày N khách cần xem, có lý do và hạn, hai người duyệt | M1, M2 bản đầu | Dùng agent hiện có |
| **2. Phát hiện sâu** | Bắt nhiều chuỗi hơn, sớm hơn | M2 đủ, **M3, M4**, M5, M6, M9 | |
| **3. Trợ lý điều tra** | Hồ sơ và nháp STR để duyệt | | **A1, A2, A3** |
| **4. Mule và lừa đảo** | Khách được hỏi trước khi chuyển tiền; danh sách tài khoản mule | Điểm mule, điểm chuyển tiền hai bước | LLM đọc câu trả lời, **A8** |
| **5. Biết khách hàng** | Mức rủi ro, kết quả sàng lọc | M8, điểm rủi ro khách | A4, A5 |
| **6. Quản trị** | Ước lượng bỏ sót, độ phủ, danh mục model, thử né tránh | M7, đo suy giảm | A6, A7, A9 |

---

## Slice 0. Nền tin được

Chính là giai đoạn 0, 1 và 2 của [RESTRUCTURE_PLAN](../RESTRUCTURE_PLAN.md#10-lộ-trình). Phần đo lại (giai đoạn 2 và B10) làm ở bước 6.

- Khóa phiên bản, xuống dòng LF, lấy lại file thiếu, ghi mốc test.
- Sửa B1, B2, B3, B7, B8, B9, B10, B11, B12, B13.
- Đo lại trên phần chính 01–16/09, tách phần đuôi.
- Chốt khuôn tín hiệu chung, chuẩn lỗi API và envelope sự kiện. Viết ADR 1–4.

**Xong khi:** một giao dịch thử tạo ra case có điểm khác 0 (bước 1); `docs/results.md` tái tạo bằng một lệnh (bước 6).

## Slice 1. Hàng đợi và console

**Người dùng:** điều tra viên và người duyệt.

| Mã | Việc | Đạt khi |
|---|---|---|
| US-1.1 | Gộp tài khoản về khách | Mọi tài khoản HI-Medium có đúng một khách |
| US-1.2 | Hồ sơ khách theo ngày, đúng thời điểm | Test chống nhìn trước tương lai đạt |
| US-1.3 | Model M1, thêm bậc đồ thị | Hơn luật và "xếp theo tổng tiền" ở cùng N, có khoảng tin cậy |
| US-1.4 | Gom alert vào một case theo khách | Không có hai case mở cho cùng một khách |
| US-1.5 | Hạn xử lý và cảnh báo trễ | Tính đúng ngày làm việc và mốc 24 giờ |
| US-1.6 | Người lập khác người duyệt | Tự duyệt bị từ chối, có nhật ký |
| US-1.7 | App `console`: hàng đợi, chi tiết case, hộp duyệt | Mở case thấy lý do, dòng thời gian, đồ thị con; xử lý xong một case chỉ bằng bàn phím |
| US-1.8 | Kết luận quay lại huấn luyện | Kết luận đã chín có trong lần train kế; lưu cả lý do được chọn |
| US-1.9 | Đăng nhập Keycloak, phân vai | Case API từ chối khi không có token; danh tính lấy từ token (sửa B7) |
| US-1.10 | Hồ sơ khách bản đầu | Thấy mọi tài khoản và case cũ của khách |
| US-1.11 | Lấy mẫu dưới ngưỡng ngay từ đầu | Mỗi ngày có k khách chọn ngẫu nhiên, lưu xác suất được chọn, điều tra viên không biết |
| US-1.12 | Nhật ký chỉ ghi thêm | Mọi lần xem, sửa, duyệt đều truy được |
| US-1.13 | Yêu cầu thông tin nằm trong case | Có hạn và người nhận; chặn câu chữ làm lộ việc điều tra |
| US-1.14 | Trang chủ theo vai | Mở app là thấy việc cần làm trước, không phải biểu đồ |
| US-1.15 | Xem bằng chứng trước, điểm model sau | Người dùng ghi nhận định rồi mới mở được điểm; lưu cả hai để so với cách hiện điểm ngay |

US-1.11 phải có từ đầu: không lấy mẫu sớm thì slice 6 không có dữ liệu để ước lượng bỏ sót.

**Demo:** phát lại 16 ngày dữ liệu, mỗi ngày ra một hàng đợi N khách, xử lý một case trên giao diện.

## Slice 2. Phát hiện sâu

**Người dùng:** kỹ sư ML và điều tra viên.

| Mã | Việc | Đạt khi |
|---|---|---|
| US-2.1 | Đủ nhóm feature GFP, cửa sổ 6 giờ và 1 ngày | Có bảng bỏ từng nhóm |
| US-2.2 | **M3:** vector Chronos-2 ghép vào GBT, rồi TCEE-MLP | Chạy HI-Small trước; so với US-2.1 trên phần chính, 5 seed |
| US-2.3 | **M4:** một GNN mạnh làm mốc trên | Báo cả điểm lẫn thời gian train |
| US-2.4 | **M5:** tìm bất thường | Giấu một typology lúc train, vẫn tìm thấy nhiều hơn ngẫu nhiên |
| US-2.5 | **M6:** chấm cả nhóm | Recall theo chuỗi, số ngày phát hiện sớm hơn |
| US-2.6 | Luật và typology nằm trong cấu hình có phiên bản | Đổi ngưỡng không sửa code; typology cộng điểm từ nhiều luật |
| US-2.8 | Màn hình luật và chạy thử | Thấy số alert và chuỗi bị mất trước khi gửi duyệt; người sửa không tự bật |
| US-2.9 | Đồ thị dòng tiền toàn màn hình | Trục cố định; tài khoản quan trọng không bao giờ bị gom |
| US-2.7 | Model thử chạy cạnh model đang dùng | So ở cùng ngân sách, không ảnh hưởng hàng đợi |
| US-2.10 | Tìm vòng tiền trên toàn bộ giao dịch, không chờ model gắn cờ | Bắt được vòng mà model bỏ sót; kết quả thành cảnh báo trong hàng đợi |

**Cổng DL:** chỉ đưa M3 hoặc M4 vào serving nếu recall ở N khách mỗi ngày tăng, khoảng tin cậy không chứa 0, và không typology nào tụt quá ngưỡng đã chốt.

**Demo:** một chuỗi rửa tiền mà M1 bỏ sót nhưng slice này bắt được.

## Slice 3. Trợ lý điều tra

**Người dùng:** điều tra viên, người kiểm soát và người đại diện hợp pháp.

| Mã | Việc | Đạt khi |
|---|---|---|
| US-3.1 | Bộ đánh giá 60–100 case, chia theo số đối tác | Có phần giữ kín; có ca bình thường trông đáng ngờ |
| US-3.2 | **A1** tự chọn bước, tool chỉ đọc | Có giới hạn bước, thời gian, chi phí; hơn luồng cố định hiện tại |
| US-3.3 | Nêu bằng chứng ủng hộ và phản đối | Bỏ bằng chứng chính thì kết luận đổi |
| US-3.4 | **A2** nháp STR theo mẫu mới | Mỗi câu trỏ được về giao dịch gốc |
| US-3.5 | **A3** kiểm tra chéo | Giảm lỗi so với không có A3; không thì bỏ A3 |
| US-3.6 | Người duyệt, sửa, dừng agent | Lưu ai, lúc nào, sửa gì, vì sao |
| US-3.7 | Ẩn danh trước khi gọi LLM ngoài | Test quét không thấy tên hay số tài khoản thật |
| US-3.8 | Tấn công thử qua nội dung chuyển khoản | Agent không đổi kết luận, không gọi tool lạ |
| US-3.9 | Tách service `agent`, gọi LLM qua gateway | Tắt agent thì case vẫn xử lý được; có ngân sách theo khóa |
| US-3.10 | Khung trợ lý: ủng hộ, phản đối, chưa biết | Mọi câu bấm được về giao dịch; gợi ý kết luận ẩn tới khi bấm |
| US-3.11 | Chạy ngầm trước khi dùng | So agent với kết luận của người trên case cũ, tính riêng ca bỏ sót |
| US-3.12 | Soạn STR đủ sáu phần Mẫu 01 | Máy điền phần có cấu trúc; thiếu trường bắt buộc thì không trình được; tổng tiền khớp bảng dòng tiền |
| US-3.13 | Hồ sơ đính kèm | Tự xuất sao kê từ ít nhất 6 tháng trước, sơ đồ dòng tiền và danh mục tài liệu |
| US-3.14 | Ba chữ ký, bổ sung và thay thế báo cáo | Người lập không tự kiểm soát; báo cáo sau trỏ về báo cáo trước |
| US-3.15 | Hỏi trong phạm vi case | Dùng lại tool cố định; không chạy SQL tự do |
| US-3.16 | Cài bản nháp cố ý sai để thử người duyệt | Báo tỷ lệ phát hiện, ghi rõ cỡ mẫu; chỉ dùng trên case thử, không lẫn vào case thật |

**Số đo chặn:** không được bỏ sót ca cần chuyển tiếp nhiều hơn luồng hiện tại, tính cả độ ổn định qua nhiều lần chạy.

**Demo:** một case có hơn 10 đối tác, từ alert tới nháp STR được duyệt.

## Slice 4. Mule và lừa đảo lúc chuyển tiền

**Người dùng:** nhân viên gian lận và khách hàng.

| Mã | Việc | Đạt khi |
|---|---|---|
| US-4.1 | Kiểm giấy phép và điều kiện dùng RBIH, bộ của FCA, BAF | Ghi kết quả; bộ nào không rõ thì không dùng |
| US-4.2 | Bộ mô phỏng nối vụ lừa, mule và chuỗi rửa tiền | Chạy lại ra đúng dữ liệu cũ; mọi bản ghi có cờ `simulated` |
| US-4.3 | Điểm mule cho tài khoản nhận | GBT hơn luật ở 100 và 500 tài khoản; GNN chỉ thử nếu cần hàng đợi dài |
| US-4.4 | Số ngày phát hiện sớm hơn ngày bị báo | Có phân bố, không chỉ trung bình |
| US-4.5 | Chấm lúc chuyển tiền, hai bước | Rủi ro thấp đi thẳng; rủi ro cao hỏi rồi chấm lại; p99 bước đầu dưới 150 ms |
| US-4.6 | LLM đọc câu trả lời thành đặc trưng | Hơn model chỉ dùng câu trả lời chọn sẵn; LLM hỏng thì vẫn ra quyết định |
| US-4.7 | App `bank-demo` và hàng giao dịch đang dừng | Khách hủy hoặc tiếp tục được; không có từ cấm |
| US-4.8 | Vụ lừa sinh tín hiệu mule, mule sinh case AML | Theo được một dòng tiền qua ba module |
| US-4.9 | Tách quyền gian lận và AML | Vai gian lận gọi thẳng API cũng không biết có STR |
| US-4.10 | Bàn xử lý gian lận: gọi lại | Có đồng hồ, bối cảnh, câu gợi ý; chỉ gọi số đã đăng ký |
| US-4.11 | Tra soát và lần theo tiền | Thấy tiền còn ở đâu; hạn trả lời là cấu hình |
| US-4.12 | **A8** chuẩn bị và tóm tắt cuộc gọi | Hơn kịch bản tĩnh; người sửa được trước khi lưu |
| US-4.13 | Kết luận rửa tiền làm tăng rủi ro người nhận | Giao dịch kế tiếp tới tài khoản đó đổi mức xử lý; không lộ lý do cho vai gian lận hay khách (US-4.9) |

**Số đo chặn:** tỷ lệ giao dịch bình thường bị hỏi không vượt mức đã chốt trước.

**Demo:** nạn nhân bấm chuyển tiền → tài khoản nhận bị nghi → case AML theo tiếp dòng tiền.

## Slice 5. Biết khách hàng

**Người dùng:** nhân viên tuân thủ.

| Mã | Việc | Đạt khi |
|---|---|---|
| US-5.1 | Hồ sơ KYC tổng hợp | Ghi rõ là tự sinh |
| US-5.2 | Ba mức rủi ro, có lý do | Mỗi mức truy được về yếu tố |
| US-5.3 | Rà lại theo lịch và khi có biến động | Đúng chu kỳ 5, 2, 1 năm theo Thông tư 58 |
| US-5.4 | Sàng lọc danh sách trừng phạt, danh sách đen, PEP | Có cập nhật danh sách và quét lại khách cũ |
| US-5.5 | **M8 và A4:** khớp tuyệt đối, fuzzy, rồi LLM | So độ chính xác, thời gian, chi phí với chỉ fuzzy |
| US-5.6 | Bộ thử tên tiếng Việt | Có dấu, không dấu, đảo thứ tự, viết tắt |
| US-5.7 | **A5** tin xấu | Chỉ trên tên công khai và tên giả; phân biệt trùng tên |
| US-5.8 | Báo cáo giá trị lớn và chuyển tiền điện tử | Đúng ngưỡng Điều 9; xong trước 16 giờ ngày làm việc kế tiếp; có luồng sửa sai |
| US-5.9 | Có nghi ngờ thì tắt biện pháp giảm nhẹ | KYC thấy mức biện pháp, không thấy lý do |

**Demo:** khách tăng mức rủi ro sau một alert, hệ thống tự lên lịch rà lại.

## Slice 6. Quản trị và thử thách

**Người dùng:** người kiểm định và quản lý.

| Mã | Việc | Đạt khi |
|---|---|---|
| US-6.1 | Bản đồ độ phủ | Mỗi dấu hiệu Điều 28 có luật, model hoặc ghi rõ là chưa phủ |
| US-6.2 | Danh mục model, luật, prompt | Có chủ, mục đích, hạn chế, ngày kiểm gần nhất |
| US-6.3 | Báo cáo kiểm định độc lập cho một model | Người đọc chạy lại được mọi số |
| US-6.4 | Lấy mẫu dưới ngưỡng | Ước lượng được số ca bỏ sót, có khoảng tin cậy |
| US-6.5 | Theo dõi thiếu dữ liệu và độ lệch theo nhóm feature | Cảnh báo dựa trên biến động tự nhiên |
| US-6.6 | Bộ sinh né tránh | Báo recall tụt theo từng cách né |
| US-6.7 | **M7** trên SynthAML | AUC và recall ở FPR 20%, báo riêng |
| US-6.8 | **A6** hỏi dữ liệu, **A7** đề xuất ngưỡng | A6 không ghi được; A7 không tự bật được |
| US-6.9 | Màn hình giám sát: bỏ sót, độ phủ, danh mục, hiệu suất | Mẫu nhỏ thì ghi "chưa đủ mẫu" |
| US-6.10 | Lấy mẫu kiểm chất lượng case đã đóng | Checklist, người kiểm khác người làm |
| US-6.11 | Đo giải thích có giúp người không | Báo tỷ lệ theo AI khi AI sai; ghi rõ cỡ mẫu |
| US-6.12 | **A9** kiểm chất lượng | Độ lệch so với người chấm nằm trong mức đã chốt |

**Demo:** né một luật bằng cách chia nhỏ, xem lớp nào vẫn bắt được.

## Sau này

Theo thứ tự: gian lận mở tài khoản, chiếm tài khoản, rồi mới tới tiền mã hóa, công ty vỏ bọc, rửa tiền qua thương mại, học liên ngân hàng. Chỉ mở khi slice 6 đã xong.

---

## Khớp với RESTRUCTURE_PLAN

| Giai đoạn trong RESTRUCTURE_PLAN | Bước |
|---|---|
| 0, 1 | 1 |
| 4 (dời thư mục, luật import) | 2 |
| 3 (gom theo khách, hàng đợi, duyệt) | 3; phần hồ sơ khách theo ngày, model và nối nhãn sang bước 6 |
| 5 | Chia vào 3, 4 và 7 |
| 2 (đo lại model) | 6 |

## Nếu chỉ đủ sức làm một phần

Làm hết **bước 1–4** là có một sản phẩm dùng được trọn vẹn. Thêm bước 6 thì có phần ML/DL đo được. Thêm slice 4 thì mới thành platform FinCrime; slice 5 và 6 làm nó đầy đủ.
