# Kế hoạch tái cấu trúc: bài toán trước, repo sau

> Ngày lập: 24/12/2026 · Trạng thái: **bản nháp, chưa thực hiện, chưa sửa dòng code nào**

**Nhãn độ tin dùng trong file**

| Nhãn | Nghĩa |
|---|---|
| **[đo]** | Tôi chạy hoặc đo trực tiếp khi lập kế hoạch này |
| **[đọc]** | Đọc từ code hoặc văn bản gốc, chưa chạy |
| **[repo ghi]** | Số do chính repo cũ ghi lại, chưa đo lại |
| **[tự báo]** | Công ty hoặc nhà cung cấp tự công bố, không có kiểm toán độc lập |
| **[cần kiểm]** | Chưa xác minh được, không dùng để ra quyết định |

## Mục lục

1. [Tóm tắt và quyết định cần chốt](#1-tóm-tắt-và-quyết-định-cần-chốt)
2. [Phát hiện chặn đường: tập test bị méo](#2-phát-hiện-chặn-đường-tập-test-bị-méo)
3. [Pain point có bằng chứng](#3-pain-point-có-bằng-chứng)
4. [Định nghĩa lại bài toán](#4-định-nghĩa-lại-bài-toán)
5. [Công ty và paper: học gì, không học gì](#5-công-ty-và-paper-học-gì-không-học-gì)
6. [Hiện trạng code](#6-hiện-trạng-code)
7. [So với ecommerce-mlops-platform](#7-so-với-ecommerce-mlops-platform)
8. [Enterprise tái cấu trúc repo thế nào](#8-enterprise-tái-cấu-trúc-repo-thế-nào)
9. [Cấu trúc đích](#9-cấu-trúc-đích)
10. [Lộ trình](#10-lộ-trình)
11. [Rủi ro và rollback](#11-rủi-ro-và-rollback)
12. [Chưa xác minh, cần tìm thêm](#12-chưa-xác-minh-cần-tìm-thêm)
13. [Nguồn](#13-nguồn)

---

## 1. Tóm tắt và quyết định cần chốt

**Kết luận chính**

1. **Bài toán cần đổi trước khi đổi thư mục.** Hiện hệ thống chấm và chặn *từng giao dịch*. Việc tốn công thật trong AML là *điều tra viên xử lý quá nhiều alert theo khách hàng, dưới hạn báo cáo của luật*. Đề xuất: xếp hạng và phân loại alert ở mức khách hàng, trong ngân sách điều tra cố định. Điểm theo giao dịch giữ lại làm tín hiệu đầu vào.
2. **Chưa được tin điểm số model hiện có.** 47,2% ca dương tính của tập test nằm ở phần đuôi bất thường của dữ liệu. Luật "ngày ≥ 17/09" đạt F1 0,522, gần bằng model tốt nhất (0,556). Xem [mục 2](#2-phát-hiện-chặn-đường-tập-test-bị-méo).
3. **Khung thư mục hiện tại đúng hướng, không đập đi làm lại.** Vấn đề nằm ở ranh giới import, dependency, đường dẫn cứng và những file bị thiếu.
4. **Các file tưởng mất vẫn còn** ở bản cũ `/home/bao/BaoBao/Project1`: model, tài liệu pháp lý, `schema_registry`, notebooks.

**Quyết định cần chốt**

| # | Câu hỏi | Đề xuất | Hạn chốt |
|---|---|---|---|
| **D1** | Repo này và `vn-fincrime-ai-platform` chia việc thế nào? | **Đã chốt 24/12/2026:** không dùng repo kia. Repo này là platform FinCrime, AML là trung tâm | Xong |
| D2 | Đơn vị ra quyết định | Khách hàng (entity) theo ngày; giao dịch chỉ là bằng chứng | Trước giai đoạn 3 |
| D3 | Ngân sách alert | Tham số cấu hình; báo cáo ở 3 mức, ví dụ 100, 500, 1.000 khách/ngày | Giai đoạn 2 |
| D4 | Có giữ BLOCK theo thời gian thực không? | Chỉ giữ cho trường hợp luật yêu cầu trì hoãn (danh sách đen, Điều 44). Điểm model chỉ tạo alert, không tự chặn | Giai đoạn 3 |
| D5 | Dữ liệu chính | IBM HI-Medium để so với hiện trạng; thêm SynthAML cho bước phân loại alert | Giai đoạn 2 |
| D6 | Giữ Azure Terraform, Feast, Neo4j? | Chưa xóa ở đợt này. Mỗi thứ viết một ADR kèm số đo; không bảo vệ được thì gỡ | Giai đoạn 5 |

**Về D1.** Không dùng `vn-fincrime-ai-platform` nữa, nên quyết định cũ trong audit 27/10/2026 (xếp repo này là bản tiền nhiệm) không còn hiệu lực. Phần AML chấm theo khách hàng và phân loại alert (mốc A5, A6 bên đó) làm ở repo này. Phạm vi mở rộng cùng ngày: mule, chống lừa đảo lúc chuyển tiền, KYC và sàng lọc cũng nằm ở đây, xem [PLATFORM_SCOPE](product/PLATFORM_SCOPE.md). Có thể tham khảo tài liệu bên đó, nhưng không phụ thuộc vào code của nó.

---

## 2. Phát hiện chặn đường: tập test bị méo

**[đo]** trên `HI-Medium_Trans.csv` (31.898.238 giao dịch, 35.230 rửa tiền).

| Giai đoạn | Giao dịch | Rửa tiền | Tỷ lệ |
|---|---:|---:|---:|
| 01/09 – 16/09 | 31.891.251 | 31.146 | 0,10% |
| **17/09 – 28/09 (phần đuôi)** | **6.987** | **4.084** | **58,5%** |

Từ 17/09 giao dịch nền gần như dừng, còn các chuỗi rửa tiền đang dở vẫn chạy nốt. Đây là đặc điểm của bộ mô phỏng, không phải của ngân hàng.

Chia theo thời gian thì toàn bộ phần đuôi rơi vào test:

| Tập test | Ca dương tính | Nằm ở phần đuôi | F1 của luật "ngày ≥ 17/09" |
|---|---:|---:|---:|
| 15% cuối (cách chia của repo) | 8.660 | 47,2% | **0,522** (precision 0,585; recall 0,472) |
| 20% cuối (cách chia của paper) | 10.642 | 38,4% | 0,463 |

Đối chiếu với số repo ghi trên cùng 8.660 ca dương tính **[repo ghi]**:

| Model | PR-AUC | F1 | Recall ở FPR 1% |
|---|---:|---:|---:|
| 27 feature (đang dùng) | 0,480 | 0,478 | 81,8% |
| 91 feature, có embedding | 0,570 | 0,556 | 85,0% |

**Hiểu thế nào cho đúng**
- Điều này **không** chứng minh model gian lận bằng ngày tháng. `hour` và `dow` có trong feature, nhưng ngày tuyệt đối thì không. Chưa ai đo model được bao nhiêu điểm ở từng phần.
- Nó chứng minh rằng con số gộp hiện tại **không phân biệt được** model giỏi với một luật vô nghĩa.
- Số trong paper cũng có thể chịu ảnh hưởng, vì cách chia 60/20/20 cũng chứa phần đuôi. README của IBM/AML-Data không nhắc tới việc này.

**Việc bắt buộc ở giai đoạn 2:** báo cáo riêng phần chính và phần đuôi, dùng phần chính làm số chính thức, và luôn đặt luật "ngày ≥ 17/09" trong bảng baseline.

---

## 3. Pain point có bằng chứng

### 3.1 Ai đau và đau gì

| # | Người | Pain point | Bằng chứng | Độ tin |
|---|---|---|---|---|
| P1 | Điều tra viên | Phần lớn alert là sai | 95–98% alert sai, theo nguồn mà Feedzai và SynthAML cùng trích. Trong dữ liệu ngân hàng thật của Feedzai, trên 97% | Paper; chưa có số chuẩn từ cơ quan quản lý |
| P2 | Ngân hàng | Tốn người, ít kết quả | 19 ngân hàng Mỹ, số liệu 2017: khoảng 16 triệu alert, 640 nghìn SAR, hơn 14.000 người, khoảng 2,4 tỷ USD. Trung vị 4% SAR được cơ quan điều tra phản hồi | Khảo sát BPI, là hiệp hội ngành; số đã cũ |
| P3 | Điều tra viên | Soạn báo cáo lâu | 25–315 phút cho khâu cuối của một SAR | FinCEN, trích qua paper Co-Investigator |
| P4 | Compliance | Hạn báo cáo rất ngắn | Luật PCRT, xem 3.2 | Văn bản gốc **[đọc]** |
| P5 | Đội model | Không biết báo cáo nào có ích | GAO nhiều lần nêu việc thiếu phản hồi về giá trị SAR | Cơ quan nhà nước Mỹ |
| P6 | Một ngân hàng | Chỉ thấy một phần đồ thị | Paper IBM: model trên đồ thị chung tốt hơn hẳn đồ thị riêng của từng ngân hàng | Dữ liệu tổng hợp |

**P1 cộng P2 là pain point chính.** P3 và P4 quyết định hình dạng sản phẩm. P6 để ngoài phạm vi vì cần nhiều ngân hàng hợp tác.

### 3.2 Khung pháp lý Việt Nam

**[đọc]** từ văn bản hợp nhất 159/2026/VBHN-LQ-VPQH, gồm Luật 14/2022/QH15 và phần sửa theo Luật 23/2026/QH16, hiệu lực 01/12/2026.

| Điều | Nội dung | Hệ quả với hệ thống |
|---|---|---|
| 28 | 14 dấu hiệu đáng ngờ trong ngân hàng: tiền vào ra nhanh, nhiều khoản nhỏ gom về một tài khoản hoặc ngược lại, chia gần ngưỡng, đổi thiết bị hoặc IP nước ngoài | Danh mục luật và typology phải ánh xạ về từng khoản |
| 37.1 | Giao dịch giá trị lớn và chuyển tiền điện tử: 1 ngày làm việc nếu gửi điện tử, 2 ngày nếu bản giấy | Ngoài phạm vi, chỉ ghi nhận |
| 37.2 | Giao dịch đáng ngờ: **3 ngày làm việc từ ngày phát sinh, hoặc 1 ngày làm việc từ ngày phát hiện** | Case cần `detected_at`, `due_at` và cảnh báo trễ |
| 37.3 | Có dấu hiệu liên quan tội phạm: **24 giờ** từ khi phát hiện | Cần mức ưu tiên khẩn |
| 38 | Lưu 5 năm, gồm cả kết quả phân tích | Lưu bằng chứng, phiên bản model, quyết định |
| 40.2 | Không tiết lộ việc đã báo cáo | Phân quyền và nhật ký truy cập là bắt buộc |
| 44 | Trì hoãn giao dịch khi nghi thuộc danh sách đen, liên quan tội phạm, hoặc có yêu cầu của nhà nước; tối đa 3 ngày làm việc | Căn cứ hợp lệ để giữ giao dịch. Điểm model cao không được nêu là căn cứ |

**Thông tư 27/2025/TT-NHNN [đọc]:** khách hàng chia ba mức rủi ro thấp, trung bình, cao; khách rủi ro cao phải giám sát tăng cường; phải có hệ thống CNTT sàng lọc danh sách và giám sát giao dịch từ 01/01/2026. Thông tư 58/2026 sửa đổi thông tư này từ 01/12/2026: chu kỳ rà lại khách 5, 2, 1 năm và mẫu STR mới, theo KPMG thuật lại **[cần đọc bản gốc]**.

**Ngoài Việt Nam**
- FAQ ngày 09/10/2025 của FinCEN và các cơ quan ngân hàng Mỹ: *không bắt buộc* ghi lại lý do không nộp SAR; nếu ghi thì một câu ngắn thường là đủ. Hệ quả: đóng alert phải nhanh, không bắt viết dài.
- FinCEN đề xuất tháng 4/2026 chuyển trọng tâm sang hiệu quả và dựa trên rủi ro. Chưa kiểm đã thành luật hay chưa **[cần kiểm]**.
- Việt Nam vẫn trong danh sách xám FATF sau kỳ họp tháng 10/2026, theo các trang tin **[cần kiểm trên fatf-gafi.org]**.

---

## 4. Định nghĩa lại bài toán

### 4.1 Trước và sau

| | Hiện tại | Đề xuất |
|---|---|---|
| Câu hỏi | Giao dịch này có rửa tiền không? | Hôm nay điều tra viên nên xem khách nào trước, và vì sao? |
| Đơn vị | Một giao dịch | Một khách hàng trong một ngày |
| Đầu ra | BLOCK / REVIEW / APPROVE | Hàng đợi xếp hạng, hồ sơ bằng chứng, hạn xử lý |
| Case | Một case cho một giao dịch | Một case gom nhiều alert và giao dịch của cùng khách hoặc cùng mạng lưới |
| Thành công | PR-AUC, F1 | Recall ở ngân sách N khách/ngày, tỷ lệ báo cáo trên case, tỷ lệ đúng hạn |
| Phản hồi | Lưu mà không ai đọc | Kết luận quay lại huấn luyện sau khi nhãn đủ chín |

Vì sao hiện tại không ổn: vùng REVIEW đang đặt 0,5% lưu lượng. Với khoảng 2 triệu giao dịch mỗi ngày của HI-Medium, đó là khoảng **10.000 giao dịch cần xem mỗi ngày**, chưa kể phần BLOCK.

### 4.2 Phát biểu

> Với năng lực điều tra N khách hàng mỗi ngày, hệ thống xếp hạng khách hàng theo rủi ro rửa tiền, gom mọi tín hiệu liên quan vào một hồ sơ có bằng chứng truy được về giao dịch gốc, giúp điều tra viên kết luận và soạn báo cáo trong hạn luật định, rồi dùng kết luận đó để cải thiện lần xếp hạng sau.

### 4.3 Dữ liệu có đủ làm không?

**[đo]** File `HI-Medium_accounts.csv` có `Entity ID`. Repo hiện **không dùng** cột này, dù `ml/aml/config.py:15` đã khai báo đường dẫn.

| Chỉ số | Giá trị |
|---|---:|
| Tài khoản | 2.087.786 |
| Khách hàng (entity) | 668.138 |
| Khách có nhiều hơn 1 tài khoản | 210.275 (31%) |
| Khách có tài khoản ở nhiều ngân hàng | 210.030 |
| Khách dính ít nhất một giao dịch rửa tiền | 37.505 (5,6%, tức 1/18) |
| Cặp khách–ngày dương tính | 54.993 trên 9.012.399 (0,61%, tức 1/164) |
| Chuỗi rửa tiền có nhãn mẫu | 2.756 |

**Làm được, nhưng có giới hạn:**
- Nhãn tính cho cả bên gửi lẫn bên nhận, nên một số khách bị gắn nhãn có thể chỉ là đối tác.
- Dữ liệu chính chỉ 16 ngày nên không chấm theo tháng như Google được. Dùng theo ngày; muốn dài hơn thì cần HI-Large (97 ngày).
- 210.030 khách nằm ở nhiều ngân hàng. Một ngân hàng thật không thấy được hết, nên phải báo cáo thêm kịch bản "chỉ thấy một ngân hàng".
- Không có KYC, không có alert và kết luận của người thật. SynthAML (20.000 alert mô phỏng từ ngân hàng Spar Nord) bù phần alert.

### 4.4 Metric

| Loại | Metric | Ghi chú |
|---|---|---|
| Chính | Recall khách hàng ở N/ngày | Kèm khoảng tin cậy bootstrap |
| Chính | Recall theo chuỗi: bắt được ít nhất một khách trong chuỗi, và bắt sớm mấy ngày | Dùng 2.756 chuỗi có nhãn |
| Ngành quen dùng | Recall ở FPR 20% trên tập alert | So được với cách đo của Feedzai |
| Chặn | Recall từng typology không giảm quá ngưỡng đã chốt | Tránh gộp che lỗi |
| Vận hành | Phút xử lý một alert, tỷ lệ case đúng hạn | Mô phỏng, phải ghi rõ là mô phỏng |
| LLM | Tỷ lệ câu có trích dẫn đúng; tỷ lệ bản nháp được duyệt không sửa | |

**Baseline bắt buộc:** ngẫu nhiên; xếp theo tổng tiền; luật "ngày ≥ 17/09"; chỉ rule engine; LightGBM không có feature đồ thị; LightGBM có feature đồ thị.

### 4.5 Không làm

Không tự kết luận hay tự nộp STR; không chặn khách chỉ vì điểm model (được phép tạm dừng để hỏi khách); không làm học liên ngân hàng; không tuyên bố hiệu quả trên ngân hàng thật.

---

## 5. Công ty và paper: học gì, không học gì

### 5.1 Công ty

| Ai | Họ làm gì | Kết quả | Áp dụng |
|---|---|---|---|
| **Google AML AI** | Chấm điểm **khách hàng theo tháng**, học từ dữ liệu ngân hàng lõi và kết quả điều tra, có giải thích | Xem HSBC | Đơn vị khách hàng, vòng phản hồi |
| **HSBC** | Dùng hệ thống trên | Tìm được gấp 2–4 lần, giảm 60% alert **[tự báo]** | Hướng đi, **không** dùng làm mục tiêu |
| **Feedzai** | Model phân loại đặt *sau* luật, chấm tài khoản theo ngày | Giảm 80% alert sai, giữ hơn 90% ca đúng, dữ liệu ngân hàng thật | **Mẫu gần nhất với bài toán mới** |
| **Ngân hàng ẩn danh trong báo cáo ACIP (Singapore)** | Phân tích mạng lưới cho điều tra phức tạp | Giảm khoảng 60% thời gian ở mẫu thử **[tự báo]** | Hiển thị đồ thị con trong case |
| **PayPal (Co-Investigator)** | Nhiều agent soạn nháp SAR, người duyệt | 6 chuyên gia chấm: đủ nội dung 70%, tiết kiệm thời gian 61% | Agent soạn nháp, người quyết định. Mẫu quá nhỏ để trích như kết quả |
| **BIS Aurora** | Phân tích mạng lưới chung nhiều tổ chức | Tới 3 lần phát hiện, giảm tới 80% alert sai, **dữ liệu mô phỏng** | Chỉ để biết giới hạn khi nhìn một ngân hàng |
| **bunq và DNB (Hà Lan)** | Tranh chấp về cách làm AML | Tòa thấy DNB thiếu căn cứ ở một số điểm, nhưng vẫn xác nhận bunq vi phạm ở các điểm khác | Cách làm mới vẫn phải chứng minh được. Không trích như "tòa chấp nhận AI" |

### 5.2 Paper

| Paper | Điểm cần lấy | Việc cho repo |
|---|---|---|
| **IBM AML** (2306.16424) | Trên HI-Medium, F1: GFP + XGBoost **65,70**; GFP + LightGBM 59,48; PNA 59,71; GIN+EU 49,26; GIN 42,30 | Thêm nhóm feature của GFP. Nên thử XGBoost, vì hơn LightGBM 6 điểm ở đúng bộ này |
| **Multi-GNN** (2306.11586) | Multi-PNA+EU 66,48, chỉ hơn GFP + XGBoost 0,8 điểm | Làm GBT với feature đồ thị trước. **Cập nhật:** nghiên cứu 10/2026 thêm chuỗi thời gian đạt F1 81,0–81,6, nên DL có slice riêng. Xem [PRODUCT_RESEARCH mục 3](product/PRODUCT_RESEARCH.md#3-các-bài-toán-ml-và-dl) |
| **Feedzai triage** (2112.07508) | Khoảng 100 feature hồ sơ tài khoản đạt gần 80% recall ở FPR 20%. Feature bậc thêm 11,6 điểm; GuiltyWalker thêm 13,4 điểm | Hồ sơ theo khách, bậc đồ thị, khoảng cách tới khách từng bị kết luận, có tính độ trễ nhãn |
| **GARG-AML** (2506.04292) | Điểm smurfing từ mật độ lân cận bậc 2, giải thích được, chạy song song | Một feature đồ thị dễ giải thích |
| **SynthAML** (PMC10539331) | 20.000 alert, 16 triệu giao dịch, khoảng 17% được báo cáo. Test trên dữ liệu thật: train tổng hợp đạt AUC 52–64, train thật đạt 56–76 (LightGBM: 63 so với 76) | Dữ liệu cho bước phân loại. Cũng là bằng chứng rằng **điểm trên dữ liệu tổng hợp không chuyển thẳng sang thật** |
| **LaundroGraph** (2210.14360) | Tự học biểu diễn khi thiếu nhãn, dùng hỗ trợ người xem | Để sau |

**Cấu hình GFP trong paper:** cửa sổ 6 giờ cho scatter-gather, **1 ngày** cho chu trình và thống kê đỉnh; chu trình dài tới 10; xử lý theo thứ tự thời gian để không rò rỉ. Feature vận tốc của repo dùng cửa sổ **1 giờ**, đây là khác biệt đáng thử đầu tiên.

**Sửa chú thích sai trong repo:** `ml/aml/train_gbm.py:263` ghi "no GBT baseline published" và `ml/evaluation/metrics.py:143` ghi MLP khoảng 24%. Bản mới của paper có GBT và số GNN đã đổi (PNA 59,71, không còn 68,1). Repo chia 70/15/15 còn paper 60/20/20, nên **không so trực tiếp** được.

---

## 6. Hiện trạng code

### 6.1 Giữ lại, đây là phần mạnh

- Feature đúng thời điểm, một định nghĩa dùng chung cho train và serving, có test parity.
- Gate so ở cùng ngân sách alert thay vì PR-AUC.
- Phát hiện vòng tiền theo thứ tự thời gian.
- Agent có kiểm trích dẫn và giới hạn quyền; case ghi lặp không bị nhân đôi; kết luận không sửa được.

### 6.2 Lỗi

| # | Lỗi | Bằng chứng | Mức |
|---|---|---|---|
| B1 | Mọi case có `model_score = 0` và `rule_score = 0`. Sự kiện audit thiếu khóa `scores` mà `Case.from_audit_event` cần. Test không bắt được vì dữ liệu mẫu tự thêm khóa này | **[đo]** dựng đúng các khóa đang phát, ra 0.0 và 0.0 | Cao |
| B2 | Sự kiện dùng giờ hệ thống, không phải giờ giao dịch. Phát lại dữ liệu 2022 thì cửa sổ tìm vòng 7 ngày trượt hết | **[đọc]** | Cao |
| B3 | Với model 91 feature, phần giải thích luôn rỗng. SHAP nhận 27 cột, ném lỗi và bị nuốt | **[đo]** `LightGBMError: 27 is not the same as 91`. Model 27 feature đang dùng không bị | Cao nếu nâng model |
| B4 | Kết luận của điều tra viên không quay lại huấn luyện: `store.labelled()` không ai gọi | **[đọc]** | Cao |
| B5 | Huấn luyện lại hằng tuần dùng mốc cố định `2022-09-08 12:36`, tức luôn cùng một dữ liệu | **[đọc]** | Cao |
| B6 | Hai cổng thăng hạng mâu thuẫn: DAG so PR-AUC, `promotion_gate.py` phản đối đúng cách đó | **[đọc]** | Trung bình |
| B7 | Case API không có xác thực; `analyst` là chuỗi tự khai | **[đọc]** `services/case_manager/src/api.py` | Cao, vì Điều 40 |
| B8 | Airflow DAG trỏ cứng tới `/home/bao/BaoBao/Project1`: đang chạy code **bản cũ**, không phải repo này | **[đo]** 4 file DAG | Cao |
| B9 | Hồ sơ bằng chứng thiếu số tiền gốc, loại tiền, hình thức thanh toán | **[đọc]** | Trung bình |
| B10 | `train_gbm.py` để `min_child_weight=1e-3`, trong khi model đang dùng được train với 1000. Code trong repo không tạo ra model đang chạy | **[đọc]** metrics của bản cũ | Cao |
| B11 | API nhận giao dịch trả 202 rồi mới gửi Kafka bằng `BackgroundTask`. Tiến trình tắt giữa hai bước là mất giao dịch, dù bên gửi đã được báo nhận | **[đọc]** `services/ingestion_api/src/api/routes.py` | Cao |
| B12 | Consumer mở vụ việc thất bại thì không commit, nhưng vẫn đọc tiếp. Sự kiện sau thành công sẽ commit offset cao hơn, nên sự kiện hỏng bị bỏ qua | **[đọc]** `services/case_manager/src/consumer.py` | Cao |
| B13 | Kho feature lỗi thì trả về toàn số 0, giống hệt tài khoản mới. Tài khoản rủi ro có thể trông sạch, và quyết định không ghi là thiếu dữ liệu | **[đọc]** `services/model_serving/src/services/feature_service.py` | Cao |

### 6.3 Clone mới không chạy được

| Thiếu trong repo | Nơi cần | Bản cũ có? |
|---|---|---|
| `artifacts/aml_lgbm.pkl` | `services/model_serving/Dockerfile:20` | Có, 27 feature, đủ khóa serving cần |
| `data/regulatory/` | `services/case_manager/Dockerfile:32` | Có, 5 PDF và `chunks.jsonl` |
| `services/schema_registry/` | `platform/iac/azure/modules/apps/main.tf:595` | Có, 2 file |
| `notebooks/` | README, `test_notebook_contract` | Có, gồm `kaggle_llm_eval.ipynb` |

Model và PDF không commit thẳng: đưa lên nơi lưu artifact, kèm script tải và checksum. Notebook chỉ lấy lại nếu còn cần, và phải gọi code trong repo.

Audit tháng 10 đã chạy thật và ghi thêm: image MinIO không còn tải được; `.env.example` thiếu biến; `flink-job-submitter` thiếu 5 biến nên khởi động lại liên tục; API key mặc định ghi cứng; dependency không khóa phiên bản làm hỏng 33 test. Khi đúng phiên bản thì 382 test đạt.

### 6.4 Rác và ranh giới

- **Xuống dòng:** 292 file hiện "đã sửa" chỉ vì CRLF, nội dung không đổi **[đo]**. Thiếu `.gitattributes`.
- **Code chết:** khoảng 1.135 dòng trong 14 module, danh sách ở audit A0a mục 4.1. Ví dụ `prediction.py` rỗng, `fallback_service.py`, `leakage_audit.py`. Thêm `services/model_serving/src/schemas/transaction.py` của dự án Nigeria cũ và `Dockerfile` gốc chạy `main.py` không tồn tại.
- **JAR trong git:** `libs/kafka` khoảng 27 MB.
- **Import sai tầng:** `ml/evaluation` gọi `pipelines.spark.session`; `tools/eval_gate.py` gọi `case_manager`; image serving phải chép cả `ml/` chỉ vì `Calibrator`, `MarginRanker`, `GNNHead`.
- **Dependency:** khai ở 11 nơi, lệch nhau, không có lockfile.
- **Mỗi service một kiểu:** nơi đặt `main.py`, cách import, 3 chỗ sửa `sys.path`.

---

## 7. So với ecommerce-mlops-platform

**Bản đã đọc:** `/home/bao/Project/ecommerce-mlops-platform`, nhánh `slice-1/algorithm-research` tại commit `0dcf7f7` (24/12/2026), lúc đó trùng với `slice-1/integration`. Không dùng `main` (dừng từ 23/07/2026) hay `dev`: hai nhánh này chậm hơn `slice-1/integration` lần lượt 127 và 69 commit.

### 7.1 Họ đã tái cấu trúc thế nào

1. **Viết trước khi dời:** `PROBLEM_FRAMING.md` (bài toán trước, công nghệ sau), `REFACTOR_PLAN.md` (hiện trạng, bảng đường dẫn cũ → mới, rủi ro, rollback).
2. **Ghi baseline test** trước khi động vào: 62 đạt, 5 bỏ qua.
3. **Gom code chung** thành `ecom_common` trước, để ít file phải dời hơn.
4. **Dời thư mục bằng script** `scripts/big_move.py`: có chế độ xem trước và chế độ tìm đường dẫn sót. Một commit chỉ `git mv`, commit sau mới sửa import. Kết quả 83 test đạt.
5. **Chuyển sang uv workspace**, CI chỉ test phần bị ảnh hưởng.

**Chỗ họ chưa xong, đừng chép:** việc tách file lớn còn hoãn; vẫn còn import chéo giữa `agent`, `recsys` và `ml`, vốn vi phạm nguyên tắc họ tự đặt; chưa có công cụ chặn import trong CI; khi dời họ chưa build được mọi image. Vì vậy ở đây đặt luật import **trước** khi dời.

### 7.2 Mình còn thiếu gì

| Hạng mục | ecommerce | Repo này | Làm? |
|---|---|---|---|
| Định khung bài toán | Có | Chưa, file này là bản đầu | **Có** |
| `.gitattributes`, `uv.lock` | Có | Không | **Có**, giai đoạn 0–1 |
| Mỗi service một package và tests riêng | Có | Không | **Có**, giai đoạn 4 |
| CI theo phần bị ảnh hưởng | Có | Một phần | **Có** |
| Kiểm tương thích schema sự kiện | Có | Có Avro, chưa có bước kiểm | **Có**, B1 là loại lỗi này |
| ADR | 18 bản | Không | **Có**, 5–7 bản |
| Threat model, quyền riêng tư | Có | Không | **Có**, Điều 38 và 40 |
| Runbook, chiến lược test | Có | Không | **Có**, bản ngắn |
| Kiểm link tài liệu tự động | Có | Không | **Có**, README đang trỏ file đã xóa |
| PRD, persona, PRFAQ, roadmap nhiều lát | Có | Không | **Rút gọn** thành một PRD |
| Frontend | Có | Không | **Có**, hai app, từ slice 1: [UI_UX](ui/UI_UX.md) |
| Keycloak | Có | Không | **Có**, slice 1, vì phải tách người lập và người duyệt |
| LLM gateway | Có | Không | **Có**, slice 3 |
| Traefik | Có | Không, đang dùng Kong | **Không** |

**Mình có mà họ không cần:** parity giữa Flink và Spark, tính đúng thời điểm, gate theo ngân sách. Dời thư mục không được làm hỏng ba thứ này.

---

## 8. Enterprise tái cấu trúc repo thế nào

| Công ty | Họ làm gì | Bài học họ tự nêu |
|---|---|---|
| **Shopify** (2,8 triệu dòng Ruby, 37 component) | Giữ một repo, chia theo **miền nghiệp vụ** thay vì lớp kỹ thuật; dời file bằng script trong một PR lớn; kiểm phụ thuộc trong CI | Dời một lần làm khó xem lịch sử. Công cụ ghi lời gọi lúc chạy quá chậm nên bỏ. Kiểm "API riêng tư" gây lệch hướng nên gỡ; **giữ đồ thị phụ thuộc không vòng** mới là phần có giá trị |
| **Uber** (khoảng 2.200 microservice, 70 miền) | Gom service thành miền, mỗi miền một cổng vào, năm tầng, chỉ gọi xuống | Chi phí hỗ trợ nền tảng giảm mạnh **[tự báo]**. Đây là cách chữa cho quá nhiều service, bệnh mình không có |
| **Airflow** (hơn 120 gói, 1,2 triệu dòng Python) | Một repo, uv workspace, mỗi gói khai dependency riêng | Cô lập gói làm lộ import vòng và khởi tạo ngầm |
| **Google** | Một repo lớn với công cụ riêng | Chưa đọc được bài gốc (403), không dùng làm căn cứ |
| **Databricks MLOps Stacks** | Code ML, tài nguyên và CI/CD cùng quản lý như code | PR chạy test ở staging, release mới lên production |

**Kỹ thuật di trú:** Parallel Change gồm ba bước mở rộng, di chuyển, thu gọn. Thêm cái mới cạnh cái cũ, chuyển dần, rồi **phải** xóa cái cũ; bỏ bước cuối thì tệ hơn lúc đầu.

**Áp dụng được ở quy mô một người**

| Làm | Không làm |
|---|---|
| Một repo, chia theo miền | Tách nhiều repo |
| `import-linter` chặn sai tầng trong CI | Tự viết công cụ như Packwerk |
| Script dời, tách commit dời và commit sửa | Vừa dời vừa đổi logic |
| Lớp đệm (shim) cho đường dẫn cũ, có ngày xóa | Giữ shim vô thời hạn |
| `CODEOWNERS` để ghi nhận chủ sở hữu | Coi đó là hàng rào: GitHub chỉ chặn merge khi bật thêm branch protection |

**Lưu ý về uv:** tài liệu uv nói rõ workspace **không ngăn** một gói import dependency của gói khác, và không hợp khi các gói cần phiên bản xung đột. Nên cần `import-linter`, và có thể phải để Flink ngoài workspace.

---

## 9. Cấu trúc đích

```text
services/                    # chạy thường trực; mỗi cái: pyproject, Dockerfile, src/<tên>/, tests/
  ingestion_api/  model_serving/  streaming_engine/  feature_materializer/
  case_manager/              # alert, case, SLA, điều tra
  schema_registry/           # lấy lại từ bản cũ
libs/aml_core/src/aml_core/  # một package cài được
  contracts/                 # Avro, pydantic, sự kiện
  features/                  # định nghĩa feature dùng chung
  scoring/                   # Calibrator, MarginRanker, GNNHead, nạp bundle, chấm ở ngân sách
  observability/  settings/
ml/                          # chỉ chạy offline
  aml/ (data, features, train, eval)   gates/   feature_repo/
pipelines/                   # spark, dbt, airflow, quality, rag, graph, jobs/
platform/                    # compose, iac, infra
tools/                       # chỉ công cụ cho dev
tests/                       # chỉ test xuyên service: contract, integration, e2e, load
docs/                        # product, adr, design, runbooks, security
```

Khi mở rộng thành platform, thư mục thêm vào và tên `fincrime_core` thay cho `aml_core` nằm ở [TARGET_ARCHITECTURE mục 10](architecture/TARGET_ARCHITECTURE.md#10-thư-mục-thêm-vào).

**Luật import, kiểm bằng `import-linter`**

1. `aml_core` không import gì từ `services`, `ml`, `pipelines`, `tools`.
2. Service không import service khác; chỉ nói chuyện qua API hoặc sự kiện.
3. `services` không import `ml`; chỉ nhận file model.
4. `ml` và `pipelines` không import nhau.
5. Không ai import `tools`.

**Những chỗ dễ gãy khi dời**

- File model lưu bằng pickle nhớ đường dẫn `ml.aml.calibration`. `fincrime_core.scoring.bundle` ánh xạ đường dẫn cũ khi nạp; lần train sau đổi sang lưu dữ liệu thuần.
- Đường dẫn cứng ở compose, DAG, Terraform, Makefile và khoảng 24 file test.
- Hai file `velocity.py` (pandas và Spark) **không được gộp**: chúng khác nhau có chủ đích và có test parity.

---

## 10. Lộ trình

> Phần sản phẩm được mở rộng thành sáu slice trong [product/ROADMAP](product/ROADMAP.md). Các giai đoạn dưới đây là danh sách việc chi tiết. **Thứ tự làm đã đổi ngày 25/12/2026**: xem [ROADMAP, Thứ tự làm](product/ROADMAP.md#thứ-tự-làm). Số giai đoạn giữ nguyên để không gãy tham chiếu.

Nguyên tắc: mỗi PR một loại thay đổi; dời file không kèm đổi logic; xong bước này mới sang bước tiếp.

### Giai đoạn 0. Nền an toàn

- [ ] Gắn tag `pre-restructure`.
- [ ] Thêm `.gitattributes`, đưa file về LF.
- [ ] Tạo `uv.lock`, chọn phiên bản Python. 3.10 đã hết hỗ trợ từ 10/2026; kiểm phiên bản cao nhất mà PyFlink 1.19 nhận.
- [ ] Ghi baseline test vào `docs/baseline.md`.
- [ ] Lấy lại 4 nhóm file thiếu; viết `make bootstrap` tải model và tài liệu kèm checksum.

**Xong khi:** `git status` sạch; test chạy từ clone mới, mọi ca thất bại hoặc bỏ qua đều có lý do ghi lại.

### Giai đoạn 1. Sửa thứ đang hỏng, chưa dời gì

- [x] B1, B2, B3, B9: thêm `scores`, `event_time`, trường tiền gốc vào sự kiện; SHAP dùng đúng danh sách feature của model. Mỗi lỗi một test **lấy sự kiện do serving thật sự phát ra**, không tự viết.
- [x] B7: xác thực và phân quyền cho case API; danh tính lấy từ token.
- [x] B8: đường dẫn DAG lấy từ biến môi trường.
- [x] B11, B12: chỉ báo đã nhận sau khi sự kiện được lưu bền; consumer thử lại hoặc chuyển sang hàng chờ lỗi thay vì bỏ qua. Test bằng cách tắt Kafka và database giữa chừng.
- [x] B13: tách "không có lịch sử" khỏi "không đọc được"; ghi cờ thiếu dữ liệu vào quyết định và vụ việc. Đầu vào của model giữ nguyên để không lệch với lúc train.
- [x] Bỏ API key mặc định; sửa compose và `.env.example`; thay image MinIO.
- [x] CI build đủ mọi image; thêm job "clone mới → chạy → gửi một giao dịch → có case".

**Xong khi:** một giao dịch thử tạo ra case có điểm khác 0, đúng giờ giao dịch, có giải thích.

### Giai đoạn 2. Đo lại cho đúng

- [ ] Chốt mốc chia theo thời gian trong config, tách phần đuôi.
- [ ] Tách validation thành hai phần: dừng sớm, và hiệu chỉnh cùng ngưỡng.
- [ ] Một đường train duy nhất trong repo tạo ra đúng bundle serving đọc (B10).
- [ ] Bảng kết quả cho hai model cũ và mọi baseline ở mục 4.4, kèm khoảng tin cậy, theo giao dịch **và** theo khách hàng.
- [ ] Sửa chú thích benchmark sai.

**Xong khi:** có `docs/results.md` tái tạo được bằng một lệnh.
**Cổng quyết định:** nếu model không hơn baseline đơn giản trên phần chính, dừng tái cấu trúc và sửa model trước.

### Giai đoạn 3. Bài toán mới, lát dọc đầu tiên

- [ ] PRD một trang và ADR "đơn vị là khách hàng".
- [ ] Bảng ánh xạ tài khoản → khách từ `HI-Medium_accounts.csv`.
- [ ] Hồ sơ khách–ngày; cửa sổ 6 giờ và 1 ngày; bậc đồ thị; chu trình; so LightGBM với XGBoost.
- [ ] Gom alert thành case theo khách; hàng đợi N khách/ngày; `due_at` theo Điều 37.
- [ ] Trạng thái: mới, đang xem, chờ duyệt, đã báo cáo, đã đóng; người lập khác người duyệt.
- [ ] Nối kết luận về huấn luyện, có thời gian chờ nhãn chín (B4, B5); một cổng thăng hạng duy nhất (B6).

**Xong khi:** chạy mô phỏng 16 ngày ra hàng đợi mỗi ngày; so với cách cũ ở **cùng ngân sách**, có khoảng tin cậy; kết luận hôm trước có mặt trong tập train kế tiếp.

### Giai đoạn 4. Dời thư mục

- [x] Bật `import-linter`, cho phép danh sách vi phạm hiện có rồi giảm dần về 0.
- [x] Xóa code chết; tải JAR lúc build.
- [x] Tạo `aml_core`; chuyển `Calibrator`, `MarginRanker`, `GNNHead`; để shim.
- [x] Viết script dời theo mẫu `big_move.py`: xem trước, thực hiện, kiểm sót.
- [x] Dời theo thứ tự ít phụ thuộc trước: `tools`, `pipelines/jobs`, `ml/gates`, rồi từng service.
- [ ] Mỗi service một package và tests; CI theo phần bị ảnh hưởng.

**Xong khi:** 0 vi phạm import; test khớp baseline; mọi image build được; điểm số của model trên cùng đầu vào không đổi.

### Giai đoạn 5. Điều tra và vận hành

- [ ] Màn hình điều tra: hàng đợi, bằng chứng, đồ thị con, duyệt hoặc bác.
- [ ] Nháp STR từ case đã duyệt; mỗi câu trỏ về bằng chứng; tập đánh giá 50–100 case (hiện chỉ có 4).
- [ ] Thử SynthAML cho bước phân loại alert.
- [ ] Threat model, lưu trữ 5 năm, nhật ký truy cập, runbook.
- [ ] ADR cho Neo4j, Feast, Azure, Kong: giữ hay gỡ, kèm số đo.
- [ ] Viết lại README theo bài toán.

**Dời thư mục giờ làm trước giai đoạn 3.** Module cần có đã chốt trong [TARGET_ARCHITECTURE](architecture/TARGET_ARCHITECTURE.md), nên rủi ro dời hai lần đã giảm; đổi lại, giao diện và AI được viết thẳng vào chỗ đúng.

---

## 11. Rủi ro và rollback

| Rủi ro | Mức | Giảm thiểu |
|---|---|---|
| Điểm số giảm mạnh sau khi bỏ phần đuôi | Cao | Chấp nhận và ghi rõ; đó mới là số thật |
| Dữ liệu tổng hợp không nói gì về ngân hàng thật | Cao | Ghi ở đầu mọi bảng kết quả |
| Phạm vi phình to vì làm một mình | Cao | Bản đầu chốt trong [PRD](product/PRD.md); danh sách không làm ở 4.5 |
| Pickle không nạp được sau khi dời | Cao | Shim và test nạp model cũ |
| Lệch feature giữa train và serving | Cao | Test parity chạy ở mọi PR |
| Hiểu sai luật | Trung bình | Đây là mô phỏng, không phải tư vấn pháp lý; cần người có chuyên môn đọc nếu dùng thật |

**Rollback:** mỗi giai đoạn là các PR riêng, hoàn tác bằng `git revert`. Không viết lại lịch sử git. Không xóa bản cũ cho tới khi `make bootstrap` chạy được từ nơi lưu mới.

---

## 12. Chưa xác minh, cần tìm thêm

| Việc | Vì sao quan trọng |
|---|---|
| Model hiện tại đạt bao nhiêu trên riêng phần chính 01–16/09 | Quyết định cổng giai đoạn 2 |
| Tài liệu PDF của IBM có giải thích phần đuôi không | Để trích đúng khi công bố |
| Bản gốc Thông tư 53/2026 về AI trong ngân hàng | Mới đọc qua báo. Riêng Thông tư 58/2026 đã đối chiếu bản hợp nhất, xem [BUSINESS_WORKFLOWS](product/BUSINESS_WORKFLOWS.md) |
| Mẫu báo cáo giao dịch đáng ngờ chính thức | Để nháp STR đúng trường |
| License của bản dữ liệu SynthAML trên Figshare | Bài báo là CC BY 4.0; dữ liệu thì chưa thấy ghi |
| Bài của Google về monorepo | Trang trả 403 |
| Kết quả production của ngân hàng khác ngoài HSBC | Tìm chưa thấy số đáng tin |
| Baseline test ở repo này | Lần chạy hiện tại dừng ở bước nạp vì thiếu package; mới có số của audit tháng 10 |

---

## 13. Nguồn

**Pháp lý:** [Văn bản hợp nhất Luật PCRT 159/2026](https://datafiles.chinhphu.vn/cpp/files/vbpq/2026/10/159-vbhn-vpqh.signed.pdf) · [Thông tư 27/2025/TT-NHNN](https://phapluat.gov.vn/legal-documents/182189) · [FinCEN SAR FAQ 10/2025](https://www.fincen.gov/system/files/2025-10/SAR-FAQs-October-2025.pdf) · [FinCEN đề xuất 04/2026](https://www.federalregister.gov/documents/2026/04/10/2026-07033/anti-money-laundering-and-countering-the-financing-of-terrorism-programs) · [FATF 10/2026, qua ComplyAdvantage](https://complyadvantage.com/insights/fatf-plenary-october-2026-four-grey-list-exits-a-virtual-asset-review-and-a-new-focus-on-scam-compounds/)

**Pain point:** [BPI](https://bpi.com/getting-to-effectiveness-report-on-u-s-financial-institution-resources-devoted-to-bsa-aml-sanctions-compliance/) · [GAO-19-582](https://www.gao.gov/products/gao-19-582) · [GAO-22-105242](https://www.gao.gov/products/gao-22-105242)

**Công ty:** [Google AML AI](https://docs.cloud.google.com/financial-services/anti-money-laundering/docs/concepts/overview) · [HSBC trên blog Google Cloud](https://cloud.google.com/blog/topics/financial-services/how-hsbc-fights-money-launderers-with-artificial-intelligence) · [HSBC](https://www.hsbc.com/news-and-views/views/hsbc-views/harnessing-the-power-of-ai-to-fight-financial-crime) · [ACIP Singapore](https://abs.org.sg/docs/library/acip-industry-perspectives-on-best-practices---leveraging-on-data-analytics-and-machine-learning-methods-for-amlcft.pdf) · [BIS Aurora](https://www.bis.org/about/bisih/topics/fmis/aurora.htm) · [DNB về vụ bunq](https://www.dnb.nl/en/sector-news/old/supervision-2022/response-to-tribunal-ruling-in-bunq-case)

**Paper:** [IBM AML](https://arxiv.org/abs/2306.16424) · [Multi-GNN](https://arxiv.org/abs/2306.11586) · [Feedzai triage](https://arxiv.org/abs/2112.07508) · [Co-Investigator AI](https://arxiv.org/abs/2509.08380) · [GARG-AML](https://arxiv.org/abs/2506.04292) · [LaundroGraph](https://arxiv.org/abs/2210.14360) · [SynthAML](https://pmc.ncbi.nlm.nih.gov/articles/PMC10539331/) · [IBM AML-Data](https://github.com/IBM/AML-Data)

**Cấu trúc repo:** [Shopify 2019](https://shopify.engineering/deconstructing-monolith-designing-software-maximizes-developer-productivity) · [Shopify 2020](https://shopify.engineering/shopify-monolith) · [Packwerk, nhìn lại](https://shopify.engineering/a-packwerk-retrospective) · [Uber DOMA](https://www.uber.com/en-US/blog/microservice-architecture/) · [Airflow với uv](https://talkpython.fm/episodes/show/540/modern-python-monorepo-with-uv-and-prek) · [Databricks MLOps Stacks](https://docs.databricks.com/aws/en/machine-learning/mlops/mlops-stacks) · [Parallel Change](https://martinfowler.com/bliki/ParallelChange.html) · [uv workspaces](https://docs.astral.sh/uv/concepts/projects/workspaces/) · [import-linter](https://import-linter.readthedocs.io/en/stable/) · [GitHub CODEOWNERS](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-code-owners)

**Nội bộ:** audit A0a (27/10/2026), ROADMAP hai repo, `docs/business_impact.md` của bản cũ, `REFACTOR_PLAN.md` và `PROBLEM_FRAMING.md` của ecommerce-mlops-platform.
