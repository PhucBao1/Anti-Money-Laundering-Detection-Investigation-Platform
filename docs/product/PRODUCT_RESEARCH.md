# Nghiên cứu sản phẩm: nền tảng AML cỡ enterprise gồm những gì

> Ngày: 24/12/2026 · Đi kèm [RESTRUCTURE_PLAN](../RESTRUCTURE_PLAN.md) (bài toán, lỗi, cấu trúc repo) và [ROADMAP](ROADMAP.md) (chia slice)
> **Mức độ đọc nguồn:** 📗 đọc phần chính của bản gốc · 📘 đọc một phần bản gốc · 📙 chỉ tóm tắt hoặc trích đoạn · 📰 báo, hãng tự công bố hoặc bên thứ ba thuật lại
> **File này nói về phần lõi AML.** Các mảng khác của platform, đối thủ và điểm khác biệt nằm ở [PLATFORM_SCOPE](PLATFORM_SCOPE.md); giao diện ở [UI_UX](../ui/UI_UX.md).
> Đây là mô phỏng trên dữ liệu tổng hợp, không phải tư vấn pháp lý.

## Mục lục

1. [Tóm tắt](#1-tóm-tắt)
2. [Bản đồ năng lực](#2-bản-đồ-năng-lực)
3. [Các bài toán ML và DL](#3-các-bài-toán-ml-và-dl)
4. [Agent](#4-agent)
5. [Ngoài ML, DL và agent còn gì](#5-ngoài-ml-dl-và-agent-còn-gì)
6. [Luật và chuẩn mới](#6-luật-và-chuẩn-mới)
7. [Dữ liệu](#7-dữ-liệu)
8. [Không làm](#8-không-làm)
9. [Chưa xác minh](#9-chưa-xác-minh)
10. [Nguồn](#10-nguồn)

---

## 1. Tóm tắt

Phát hiện giao dịch đáng ngờ chỉ là một trong khoảng mười hai năng lực của một hệ thống AML. Repo hiện mạnh ở phát hiện và có nền tốt cho điều tra. Ba mảng gần như trống là **hồ sơ rủi ro khách hàng, sàng lọc danh sách và quản trị model**.

| # | Bài học | Bằng chứng |
|---|---|---|
| 1 | **Quan hệ giữa các tài khoản quan trọng hơn kích thước model.** Model nền 1 tỷ tham số của Revolut thua baseline AML có dùng mạng lưới 47,1% (F0.5, đo bằng linear probe) | [S1] 📘 |
| 2 | **DL đáng làm nếu có thêm chuỗi thời gian.** Trên HI-Medium, đưa lịch sử tài khoản qua một model chuỗi thời gian có sẵn rồi ghép vào từng giao dịch đạt F1 81,0 đến 81,6. GFP + XGBoost trong paper gốc đạt 65,7, nhưng chia dữ liệu hơi khác nên chỉ so tương đối | [S2] 📗, [S3] |
| 3 | **Agent chưa đủ giỏi để tự đóng alert.** Trong một benchmark 79 alert thật đã ẩn danh, model tốt nhất đạt 43%. 8 trên 14 model bỏ sót ca cần chuyển tiếp nhiều hơn là báo nhầm | [S4] 📰 |
| 4 | **LLM hợp với ca khó, không hợp với mọi ca.** So với fuzzy matching, LLM giảm 92% báo nhầm khi so tên nhưng chậm hơn trên 10.000 lần; xếp tầng thì nhanh gần gấp đôi mà vẫn chính xác như chỉ dùng LLM | [S5] 📘 |
| 5 | **Kết hợp luật, học có giám sát và học không giám sát**, đo bằng kết quả thay vì số lượng alert | [S6] 📗 |

---

## 2. Bản đồ năng lực

✅ có · 🟡 có một phần · ❌ chưa có. Cột slice trỏ tới [ROADMAP](ROADMAP.md).

| Nhóm | Năng lực | Trong repo | Còn thiếu | Slice |
|---|---|:---:|---|:---:|
| **Biết khách** | 1. Gộp tài khoản về một khách hàng | ❌ | `Entity ID` có trong dữ liệu nhưng chưa dùng | 1 |
| | 2. Xếp hạng rủi ro khách, cập nhật hồ sơ | ❌ | Ba mức rủi ro, lịch rà lại theo mức | 5 |
| | 3. Sàng lọc trừng phạt, danh sách đen, PEP | ❌ | Toàn bộ | 5 |
| | 4. Tin xấu trên báo chí | ❌ | Toàn bộ | 5 |
| **Phát hiện** | 5. Luật và kịch bản | 🟡 | 7 loại luật viết cứng trong code; chưa có phiên bản, chưa đo từng luật | 2 |
| | 6. Model ML và DL | 🟡 | Chấm theo giao dịch; chưa có chuỗi thời gian, chưa có tìm bất thường | 2 |
| | 7. Phân tích mạng lưới | 🟡 | Có tìm vòng tiền; chưa có cụm khách hàng, chưa có điểm cho cả nhóm | 2 |
| **Điều tra** | 8. Phân loại alert, hàng đợi theo ngân sách | 🟡 | Một case cho một giao dịch, chưa gom theo khách | 1 |
| | 9. Điều tra có agent hỗ trợ | 🟡 | Luồng cố định bốn bước lấy bằng chứng rồi soạn; chưa biết tự tìm thêm | 3 |
| | 10. Báo cáo đáng ngờ (STR), hạn luật, duyệt hai người | ❌ | Chưa có biểu mẫu, hạn, người duyệt | 1 và 3 |
| **Kiểm soát** | 11. Quản trị model, luật và agent | 🟡 | Có gate và MLflow; chưa có danh mục model, kiểm định độc lập, đo độ phủ | 6 |
| | 12. Bảo mật, nhật ký, chống tiết lộ | 🟡 | Case API chưa có đăng nhập | 0 và 6 |

---

## 3. Các bài toán ML và DL

Mỗi bài toán có baseline và điều kiện dừng. Thứ tự cũng là thứ tự nên làm.

| # | Bài toán | Cách làm | Baseline phải thắng | Dữ liệu |
|---|---|---|---|---|
| **M1** | Xếp hạng khách theo ngày | LightGBM và XGBoost trên hồ sơ khách | Luật; xếp theo tổng tiền | IBM HI-Medium |
| **M2** | Feature đồ thị | GFP: bậc, chu trình, scatter-gather; điểm smurfing GARG-AML; khoảng cách tới khách từng bị kết luận | M1 không có đồ thị | IBM |
| **M3** | **DL theo thời gian** | Chronos-2 giữ nguyên trọng số, tóm tắt lịch sử tài khoản; trước hết ghép vector vào GBT, sau đó thử TCEE-MLP | M2 | IBM HI-Small trước |
| **M4** | **GNN** | MEGA-GNN hoặc Multi-GNN, chỉ chạy offline theo lô | M3 | IBM HI-Small trước |
| **M5** | Tìm kiểu rửa tiền mới | Isolation Forest làm mốc, sau đó autoencoder trên đồ thị | Chọn ngẫu nhiên | Giấu đi một typology lúc train, đo khả năng tìm ra |
| **M6** | Chấm cả nhóm khách | Gom cụm rồi chấm điểm đồ thị con; xếp theo loại mẫu | Tổng điểm từng thành viên | 2.756 chuỗi có nhãn |
| **M7** | Phân loại alert | GBT trên đặc trưng của alert | Luật ưu tiên | SynthAML |
| **M8** | So khớp tên | Khớp tuyệt đối, rồi fuzzy, rồi LLM cho ca mơ hồ | Chỉ fuzzy | OpenSanctions Pairs |
| **M9** | Độ chắc chắn | Hiệu chỉnh xác suất; conformal để biết lúc nào phải đưa người xem | Ngưỡng cố định | IBM |

### 3.1 Số liệu trên HI-Medium

Lấy từ bảng 2 của [S2] 📗, trung bình 5 lần chạy. Chia 61/17/22 theo thời gian.

| Model | PR-AUC | F1 | Thời gian chạy trọn, phút, một GPU A40 |
|---|---:|---:|---:|
| Chronos + MLP, không dùng đồ thị | 65,2 | 63,5 | 206 |
| Multi-GNN | 75,0 | 73,3 | 3.294 |
| MEGA-GNN | 78,3 | 78,0 | 1.482 |
| TCEE-MLP | 74,7 | 74,3 | 224 |
| **TCEE-MLP đầy đủ** | **81,0** | **81,0** | **257** |
| TCEE-PNA đầy đủ | 81,8 | 81,6 | 2.517 |

**Đọc bảng này cẩn thận**
- Đây là điểm theo **giao dịch**. Bài toán mới chấm theo **khách mỗi ngày**, nên thứ hạng có thể đổi.
- Paper dùng đủ 31.898.238 giao dịch, tức là **có cả phần đuôi bất thường từ 17/09**. Các điểm công bố có thể cũng bị thổi lên, nên phải đo lại trên phần chính.
- Không so được với F1 0,478 và 0,556 của repo, vì khác cách chia.
- Paper không so với GBT, chỉ so với các GNN.

**Điều chỉnh so với kế hoạch trước:** RESTRUCTURE_PLAN từng kết luận chưa đáng đầu tư GNN phức tạp, dựa trên số cũ (66,5 so với 65,7). Với [S2], DL xứng đáng có một slice riêng. Vẫn làm M1 và M2 trước, vì không có baseline chuẩn thì không biết DL hơn bao nhiêu.

### 3.2 Phần cứng

Máy hiện tại có 15 GB RAM và không thấy GPU NVIDIA. Riêng embedding HI-Medium cần 19,1 GB, HI-Small cần 4,7 GB [S2]. Vì vậy:
1. Làm M3 và M4 trên HI-Small bằng GPU thuê hoặc notebook có GPU.
2. Chỉ lên HI-Medium khi HI-Small thắng M2.
3. Serving không chạy DL trực tiếp: tính vector theo lô rồi ghi vào feature store, giống luồng GNN hằng đêm đang có.

### 3.3 Model nền cho giao dịch: chưa nên tự train

- **Revolut PRAGMA** [S1]: train trên 24 tỷ sự kiện, tốt cho gian lận và tín dụng, nhưng thua ở AML vì xem từng khách tách rời.
- **Công thức của NVIDIA** [S7] 📘: ghép vector vào XGBoost, AP tăng từ 0,124 lên 0,176 trên dữ liệu thẻ **tổng hợp** TabFormer, một lần chia, không có khoảng tin cậy.

Kết luận: mượn model có sẵn như Chronos-2 thay vì train từ đầu.

### 3.4 Nhãn bị lệch

Ngân hàng chỉ biết kết quả của những ca đã điều tra. Train lại trên kết luận đó thì model chỉ học lại điều nó đã biết. Cách xử lý:
- Dành một phần nhỏ ngân sách, ví dụ 5%, để xem ngẫu nhiên các ca **dưới ngưỡng**. Wolfsberg cũng ủng hộ kiểm dưới ngưỡng [S8] 📘.
- Lưu lý do mỗi khách được chọn: do model, do luật hay do lấy mẫu.
- Mô phỏng độ trễ và sai sót của nhãn, không dùng nhãn thật ngay lập tức.

---

## 4. Agent

### 4.1 Đang có gì

`case_manager` đã có luồng LangGraph lấy bằng chứng, vòng tiền, case liên quan, quy định rồi soạn nháp. Nó cũng đã chặn prompt injection, chặn agent vượt quyền, kiểm trích dẫn và số liệu. Đây là nền tốt. Điểm yếu là trình tự cố định, và bộ đánh giá chính chỉ có 4 case.

### 4.2 Các agent đề xuất

| # | Agent | Việc | Được phép | Slice |
|---|---|---|---|:---:|
| **A1** | Điều tra | Tự chọn bước tiếp: xem lịch sử, mở rộng đồ thị, so với nhóm tương tự, nêu cả bằng chứng **ngược lại** | Chỉ đọc; giới hạn số bước và chi phí | 3 |
| **A2** | Soạn STR | Viết nháp theo biểu mẫu, mỗi câu gắn với bằng chứng | Tạo nháp | 3 |
| **A3** | Kiểm tra chéo | Tìm câu thiếu bằng chứng, dấu hiệu bị bỏ qua, mâu thuẫn | Trả về hoặc chuyển người | 3 |
| **A4** | Sàng lọc tên | Xử lý cặp tên mơ hồ sau fuzzy | Đề xuất trùng hay không | 5 |
| **A5** | Tin xấu | Tìm tin, phân biệt người trùng tên, trích nguồn | Chỉ đọc nguồn cho phép | 5 |
| **A6** | Hỏi dữ liệu | Hỏi bằng tiếng Việt trên dbt Gold | Chỉ đọc, có giới hạn | 6 |
| **A7** | Tinh chỉnh kịch bản | Đề xuất ngưỡng luật, kèm mô phỏng số alert | Đề xuất; người duyệt | 6 |
| **A8** | Hỗ trợ xử lý lừa đảo | Chuẩn bị bối cảnh cuộc gọi, tóm tắt sau gọi, soạn yêu cầu tra soát | Tạo nháp | 4 |
| **A9** | Kiểm chất lượng | Chấm case đã đóng theo checklist | Đề xuất; người chấm mẫu | 6 |

Xếp hạng tác động, cách dùng text-to-SQL và bằng chứng: [AGENT_IMPACT](AGENT_IMPACT.md).

**Không agent nào** được đóng case, nộp STR, đổi ngưỡng hay liên hệ khách hàng.

Nên bắt đầu với một agent A1 có ít tool rõ ràng. Chỉ tách thêm agent khi số đo cho thấy một agent không đủ.

### 4.3 Đo agent

Benchmark L1 [S4] cho thấy ba điểm yếu phải đo riêng: bỏ sót ca cần chuyển tiếp, thấy dấu hiệu nhưng gạt đi thiếu căn cứ, và yếu khi có nhiều đối tác (đạt khoảng 47% với 1–3 đối tác, chỉ 13% với từ 10 trở lên).

| Nhóm | Số đo |
|---|---|
| Quyết định | Tỷ lệ bắt đúng ca cần chuyển tiếp, tính riêng, là số đo chặn |
| Hồ sơ | Tỷ lệ câu có trích dẫn đúng; tỷ lệ bằng chứng quan trọng được nhắc tới |
| Ổn định | Đúng cả k lần chạy trên cùng một case, không chỉ đúng trung bình |
| Phản thực | Bỏ một bằng chứng quyết định thì kết luận có đổi không |
| An toàn | Tấn công qua nội dung chuyển khoản, tên khách, trang web |
| Vận hành | Chi phí và thời gian mỗi case; tỷ lệ người sửa nháp |

Paper về triage bằng LLM [S9] 📙 dùng cùng hướng: trích dẫn bắt buộc, tách bằng chứng ủng hộ và phản đối, kiểm phản thực. Họ báo trích dẫn hợp lệ 0,98 nhưng F1 khi chuyển tiếp chỉ 0,62. **Trích dẫn đúng không có nghĩa là quyết định đúng.**

**Bộ đánh giá:** nâng từ 4 lên 60–100 case, lấy từ các chuỗi có nhãn của IBM và ca bình thường trông đáng ngờ. Chia theo số đối tác. Giữ kín một phần.

---

## 5. Ngoài ML, DL và agent còn gì

Xếp theo giá trị với dự án này.

1. **Hồ sơ rủi ro khách hàng.** Ba mức thấp, trung bình, cao; rà lại sớm khi có biến động. Điểm này vừa là yêu cầu luật vừa là đầu vào cho M1.
2. **Sàng lọc danh sách.** Trừng phạt, danh sách đen, PEP. Tên tiếng Việt có dấu, không dấu và đảo thứ tự là phần khó, đáng làm và ít người làm. Nên tự tạo bộ thử.
3. **Quản lý kịch bản.** Luật nằm trong cấu hình có phiên bản, chạy thử trên dữ liệu cũ trước khi bật, đo từng luật, kiểm quanh ngưỡng trên và dưới.
4. **Bản đồ độ phủ.** Một bảng nối mỗi dấu hiệu trong Điều 28 với luật, model và test tương ứng. Nhìn vào biết chỗ nào chưa ai canh.
5. **Quản trị model.** Danh mục mọi model, luật, prompt; mục đích, chủ sở hữu, hạn chế; người kiểm định khác người làm; so model đang dùng với model thử.
6. **Chất lượng dữ liệu.** Google AML AI theo dõi tỷ lệ thiếu và độ lệch theo từng nhóm feature giữa lúc train và lúc chấm, và đo recall theo từng kiểu rửa tiền ở 20 mức ngân sách [S10] 📘. Đây là mẫu tốt để chép.
7. **Mô phỏng đối thủ.** Bộ sinh tạo chuỗi rửa tiền né ngưỡng: chia nhỏ hơn, giãn thời gian, thêm trung gian. TransXion [S11] 📘 dùng ý tưởng này. Đo recall tụt bao nhiêu.
8. **Giao diện điều tra.** Hàng đợi, dòng thời gian, đồ thị con, nút duyệt. Không có màn hình này thì khó thấy giá trị của agent.
9. **Báo cáo quản trị.** Alert theo kịch bản, tồn đọng, tỷ lệ đúng hạn, tỷ lệ báo cáo trên case.
10. **Học liên ngân hàng.** Thú vị nhưng để cuối. Swift thử với 13 ngân hàng, báo hiệu quả gấp đôi, trên 10 triệu giao dịch **nhân tạo** và cho bài toán gian lận [S12] 📰.

---

## 6. Luật và chuẩn mới

| Văn bản | Điểm ảnh hưởng tới thiết kế | Nguồn |
|---|---|---|
| **Thông tư 58/2026** sửa Thông tư 27/2025, hiệu lực 01/12/2026 | Xếp mức rủi ro trong 10 ngày làm việc sau khi nhận biết khách; rà lại mỗi 5 năm, 2 năm, 1 năm tương ứng thấp, trung bình, cao; mẫu STR mới; phải có phần mềm sàng lọc danh sách đen, cảnh báo, PEP | KPMG thuật lại [S13] 📰 |
| **Nghị định 427/2026**, hiệu lực 01/12/2026 | Giao dịch **chưa hoàn tất** cũng phải xem xét; làm rõ chủ sở hữu hưởng lợi từ 25% | [S13] 📰 |
| **Thông tư 53/2026** về AI trong ngân hàng, hiệu lực 15/11/2026 | Phân loại rủi ro hệ thống AI trước khi triển khai; người phải can thiệp và dừng được; ghi lại nội dung, thời điểm, người và lý do khi người sửa kết quả AI; bên thứ ba không được dùng dữ liệu ngân hàng để train nếu không có đồng ý bằng văn bản | Báo [S14] 📰 |
| **SR 26-2** của Mỹ, thay SR 11-7 và SR 21-8 | Danh mục model, kiểm định, giám sát, phản biện độc lập. **Loại trừ** AI tạo sinh và agent, nên không thể lấy làm chuẩn cho agent | [S15] 📗 |
| **Wolfsberg phần II**, 8/2025 | Kiểm trên dữ liệu lịch sử thay vì chạy song song kéo dài; cân rủi ro model với rủi ro **không** triển khai; giải thích ở mức độ phủ, thiết kế và cách dùng | [S6] 📗 |

Hệ quả trực tiếp: dữ liệu gửi cho LLM bên ngoài phải ẩn danh; mọi lần người sửa kết quả AI phải lưu lý do; nút dừng agent là yêu cầu, không phải tính năng thêm.

---

## 7. Dữ liệu

| Bộ | Dùng cho | Hạn chế |
|---|---|---|
| **IBM AML** HI-Medium, HI-Small | M1–M6, M9 | Không có hồ sơ khách; phần đuôi bất thường |
| **SynthAML** | M7 | 20.000 alert; điểm không chuyển thẳng sang dữ liệu thật |
| **OpenSanctions Pairs** | M8 | 755.540 cặp có nhãn; CC BY-NC, phải chấp nhận điều khoản. LLM tốt nhất F1 khoảng 98, luật cũ 85,8 [S16] 📘 |
| **TransXion** | Hồ sơ khách, thử né tránh | Khoảng 3 triệu giao dịch, 365 ngày, có hồ sơ người và cửa hàng. **Chưa rõ giấy phép và tên cột** |
| **SAML-D** | Kiểm chéo typology | 9,5 triệu giao dịch, 17 kiểu đáng ngờ. Chưa kiểm giấy phép |
| **Tự sinh** | KYC, tên tiếng Việt, nội dung chuyển khoản | Phải ghi rõ là tự sinh, không dùng để tuyên bố hiệu quả |

Không trộn các bộ rồi báo một con số chung. Mỗi bài toán báo trên bộ của nó.

---

## 8. Không làm

- Tự động đóng case, nộp STR hoặc chặn khách bằng điểm model.
- Tự train model nền cho giao dịch.
- Chứng khoán, bảo hiểm. Tiền mã hóa và rửa tiền qua thương mại chỉ để nghiên cứu sau, lý do ở [PLATFORM_SCOPE mục 2.2](PLATFORM_SCOPE.md#22-danh-mục-module).
- Kafka, service hay công cụ mới chỉ để giống enterprise. Thêm khi một slice cần.
- Tra cứu tin xấu về cá nhân thật. Chỉ dùng tên trong danh sách công khai và tên giả.

---

## 9. Chưa xác minh

| Việc | Vì sao cần |
|---|---|
| Văn bản gốc Thông tư 53 và 58, Nghị định 427 | Mới đọc qua báo và KPMG |
| Mọi F1 công bố trên phần chính 01–16/09 | Quyết định M3 và M4 có thật sự hơn M2 |
| Code của TCEE | Không thấy đường dẫn code trong phần đã đọc |
| Giấy phép và tên cột của TransXion, giấy phép SAML-D | Trước khi dùng |
| Kết quả thật của agent AML ở ngân hàng | Chỉ thấy số hãng tự báo, ví dụ Nasdaq Verafin giảm tới 90% việc xem alert trừng phạt [S17] 📰 |
| Bài gốc của benchmark L1 | Trang trả 403; bên bán agent tự chấm |
| Cách Revolut, Nubank, ING, DBS dựng hệ thống AML | Tìm chưa thấy bài kỹ thuật của chính họ |

---

## 10. Nguồn

| Mã | Nguồn | Đọc |
|---|---|:---:|
| S1 | [PRAGMA, Revolut và NVIDIA](https://arxiv.org/abs/2604.08649) | 📘 |
| S2 | [Time-Series Foundation Models for Financial Crime Detection](https://arxiv.org/abs/2610.29667), ICAIF 2026 | 📗 |
| S3 | [IBM AML, Realistic Synthetic Transactions](https://arxiv.org/abs/2306.16424) | 📘 |
| S4 | [Truth Technologies thuật lại L1 AML Bench của Bretton Labs](https://truthtechnologies.com/ai-aml-investigations-benchmark/) | 📰 |
| S5 | [Can LLMs Improve Sanctions Screening, nhân viên Fed](https://www.federalreserve.gov/econres/feds/files/2025092pap.pdf) | 📘 |
| S6 | [Wolfsberg, giám sát hiệu quả phần II](https://wolfsberg-group.org/resources/202) | 📗 |
| S7 | [NVIDIA, tự dựng transaction foundation model](https://developer.nvidia.com/blog/build-your-own-transaction-foundation-model-for-financial-intelligence/) | 📘 |
| S8 | [Wolfsberg phần I](https://wolfsberg-group.org/resources/168/168) | 📘 |
| S9 | [Explainable AML Triage with LLMs](https://arxiv.org/abs/2604.19755) | 📙 |
| S10 | [Google AML AI, đánh giá model](https://docs.cloud.google.com/financial-services/anti-money-laundering/docs/evaluate-model) · [mô hình dữ liệu](https://docs.cloud.google.com/financial-services/anti-money-laundering/docs/reference/schemas/aml-input-data-model) | 📘 |
| S11 | [TransXion](https://arxiv.org/abs/2604.17420) · [mã nguồn](https://github.com/chaos-max/TransXion) | 📘 |
| S12 | [Swift, thử nghiệm AI chống gian lận](https://www.swift.com/news-events/news/swift-led-experiments-reveal-blueprint-collaborative-fraud-defence-using-ai) | 📰 |
| S13 | [KPMG về Thông tư 58 và Nghị định 427](https://assets.kpmg.com/content/dam/kpmgsites/vn/pdf/2026/12/regulatory-alert-on-circular-58-and-decree-427-en.pdf) | 📰 |
| S14 | [VietnamPlus](https://www.vietnamplus.vn/ngan-hang-nha-nuoc-dat-nhieu-yeu-cau-khi-ngan-hang-ung-dung-ai-pv-post1140808.vnp) · [Hiệp hội Ngân hàng](https://vnba.org.vn/vi/nhnn-ban-hanh-thong-tu-quy-dinh-ve-an-toan--quan-ly-rui-ro-khi-ung-dung-ai-trong-nganh-ngan-hang-23831.htm) về Thông tư 53 | 📰 |
| S15 | [Fed SR 26-2](https://www.federalreserve.gov/supervisionreg/srletters/SR2602.htm) · [OCC 2026-13](https://www.occ.gov/news-issuances/bulletins/2026/bulletin-2026-13.html) | 📗 |
| S16 | [OpenSanctions Pairs](https://arxiv.org/abs/2603.11051) | 📘 |
| S17 | [Nasdaq Verafin, agentic AI](https://ir.nasdaq.com/node/110521) | 📰 |

Tham khảo thêm, chỉ đọc một phần: [agent tìm tin xấu](https://arxiv.org/abs/2602.23373) 📘 tách rõ tên sạch (điểm trung bình 0,015–0,029) và người bị trừng phạt (0,73–0,86); [bối cảnh liên ngân hàng](https://arxiv.org/abs/2610.35996) 📘; [FraudBench](https://arxiv.org/abs/2608.18136) 📙 để lấy ý tưởng tấn công agent.
