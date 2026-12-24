# Phạm vi platform, thứ nên clone và điểm khác biệt

> Ngày: 24/12/2026 · Trạng thái: đề xuất, chưa code
> Đi kèm: [PRODUCT_RESEARCH](PRODUCT_RESEARCH.md) (phần lõi AML) · [ROADMAP](ROADMAP.md) · [BUSINESS_WORKFLOWS](BUSINESS_WORKFLOWS.md) · [PAIN_POINTS](PAIN_POINTS.md) · [AGENT_IMPACT](AGENT_IMPACT.md) · [UI_UX](../ui/UI_UX.md) · [TARGET_ARCHITECTURE](../architecture/TARGET_ARCHITECTURE.md)
> **Mức đọc nguồn:** 📗 phần chính bản gốc · 📘 một phần bản gốc · 📙 tóm tắt hoặc trích đoạn · 📰 hãng tự công bố, báo

## Mục lục

1. [Kết luận](#1-kết-luận)
2. [Lõi chung và module](#2-lõi-chung-và-module)
3. [Các hãng có gì, clone gì](#3-các-hãng-có-gì-clone-gì)
4. [Điểm khác biệt](#4-điểm-khác-biệt)
5. [Bài học kỹ thuật cho từng module](#5-bài-học-kỹ-thuật-cho-từng-module)
6. [Dữ liệu cho module mới](#6-dữ-liệu-cho-module-mới)
7. [Không trộn gian lận và AML ở đâu](#7-không-trộn-gian-lận-và-aml-ở-đâu)
8. [Giới hạn của nghiên cứu này](#8-giới-hạn-của-nghiên-cứu-này)
9. [Nguồn](#9-nguồn)

---

## 1. Kết luận

**Làm một platform chống tội phạm tài chính (FinCrime), AML là trung tâm.** Gian lận, tài khoản mule, KYC và sàng lọc dùng chung hồ sơ khách, đồ thị, luật, case, agent và nhật ký.

**Sợi chỉ nối các module là dòng tiền:** nạn nhân bấm chuyển → tài khoản mule nhận → tiền tách ra, gom lại → báo cáo đáng ngờ. Mỗi module canh một đoạn của cùng một đường đi.

**Chọn làm**

| Mức | Gồm | Lý do |
|---|---|---|
| **Lõi** | Hồ sơ khách, tín hiệu, luật, đồ thị, case, agent, nhật ký, giao diện | Mọi module đều cần |
| **Module 1** | Giám sát giao dịch AML | Repo đã có nền |
| **Module 2** | Tài khoản mule | Cầu nối giữa gian lận và AML |
| **Module 3** | Chống lừa đảo lúc chuyển tiền | Dễ thấy giá trị, ngân hàng đang làm nhiều |
| **Module 4** | KYC, xếp rủi ro, sàng lọc | Luật yêu cầu |
| **Mở sau** | Gian lận mở tài khoản, chiếm tài khoản, tiền mã hóa, công ty vỏ bọc, thương mại | Có dữ liệu hoặc paper, nhưng làm hết ngay sẽ không cái nào sâu |

Xu hướng này có thật: một khảo sát Celent 2025 được trích lại nói 53% ngân hàng tầm trung ở Mỹ định gộp AML và gian lận nhiều hơn [P1] 📙. Trở ngại hay được nêu là dữ liệu tách rời, độ trễ khác nhau và hai đội thuộc hai sếp khác nhau.

---

## 2. Lõi chung và module

### 2.1 Cách cắm một module

Module chỉ phát ra **tín hiệu** theo một khuôn chung. Hàng đợi, case, agent và giao diện không cần biết bên trong module có gì.

```yaml
signal_id: sig_...
module: aml | mule | scam | screening | onboarding | ato
subject: {type: party | account | transaction, id: ...}
score: 0.87            # đã hiệu chỉnh trong module, không so thẳng giữa các module
reasons: [{code: FAN_IN_BURST, value: 23, baseline: 2}]
evidence: [txn_..., txn_...]
detector: {kind: rule | model, id: ..., version: ...}
occurred_at: ...       # giờ giao dịch
observed_at: ...       # giờ hệ thống biết
simulated: true
```

Muốn thêm module mới phải có đủ: nguồn dữ liệu, baseline, nơi gắn nhãn, danh sách lý do, kiểu case và người xử lý. Thiếu một thứ thì chưa đưa vào platform.

### 2.2 Danh mục module

| Module | Quyết định gì | Tốc độ | Nhãn đến từ | Dữ liệu dùng được | Slice |
|---|---|---|---|---|:---:|
| **AML** | Khách nào cần xem hôm nay | Theo ngày | Kết luận điều tra | IBM AML | 1, 2 |
| **Mule** | Tài khoản nhận có đáng tin không | Theo ngày, tra cứu tức thời | Tố giác, kết luận | RBIH nếu giấy phép cho phép; IBM | 4 |
| **Lừa đảo lúc chuyển** | Có nên dừng lại hỏi khách không | Tức thời | Khách báo, có độ trễ | Bộ của FCA nếu được cấp; bộ tự sinh | 4 |
| **KYC và rủi ro khách** | Mức thấp, trung bình, cao | Khi mở và theo lịch | Người duyệt | Tự sinh | 5 |
| **Sàng lọc** | Có trùng danh sách không | Tức thời và quét lại | Người duyệt cặp tên | OpenSanctions Pairs | 5 |
| Gian lận mở tài khoản | Hồ sơ mở có đáng ngờ không | Tức thời | Vài tháng sau | BAF, 1 triệu hồ sơ | Sau |
| Chiếm tài khoản | Lần đăng nhập có phải chính chủ không | Tức thời | Khách báo | RBA, hơn 33 triệu lần đăng nhập | Sau |
| Tiền mã hóa | Cụm ví có đáng ngờ không | Theo lô | Hãng phân tích | Elliptic2 | Sau |
| Công ty vỏ bọc | Ai thật sự hưởng lợi | Theo lô | Rất hiếm | ICIJ, OpenCorporates | Sau |
| Rửa tiền qua thương mại | Đơn giá có bất thường không | Theo lô | Gần như không có | UN Comtrade | Sau |

**Hai module "sau" nên làm trước tiên là gian lận mở tài khoản và chiếm tài khoản:** dữ liệu tải được, bài toán gọn, và cả hai là cách mule có được tài khoản.

**Ba module cuối chỉ nên nghiên cứu:**
- *Tiền mã hóa:* một paper 2026 cảnh báo điểm cao trên Elliptic2 có thể do đi tắt. Trong một nghiên cứu, 97% nhóm ví dùng để chấm có ít nhất một bên đã xuất hiện lúc train [P2] 📙.
- *Công ty vỏ bọc:* khi chủ thật không còn liên kết nào trong dữ liệu, không model nào suy ra được; khoảng một phần năm rơi vào cảnh này [P3] 📙.
- *Thương mại:* số liệu công khai là số gộp theo quốc gia, không phải từng hóa đơn [P4] 📙.

---

## 3. Các hãng có gì, clone gì

Clone **chức năng và quy trình**. Không chép code, thương hiệu hay hình ảnh của họ.

### 3.1 Từng hãng

| Hãng | Mạnh nhất ở | Lấy về |
|---|---|---|
| **Marble** [V1] 📗 | Luật và case rõ ràng, tài liệu mở | Vòng đời luật nháp → chốt phiên bản → chuẩn bị → bật; hộp thư theo nhóm; nút "case tiếp theo"; hoãn case tới ngày; ba kết luận khi đóng |
| **Tazama** [V2] 📘 | Luật tách khỏi typology | Luật chỉ chấm điểm; typology cộng điểm nhiều luật theo cấu hình có phiên bản |
| **Jube** [V3] 📘 | Mã mở mà có đủ giao diện, case, ML, sàng lọc | Danh mục chức năng để soát thiếu: checklist, macro, tự chuyển cấp, miễn trừ sàng lọc, quét lại |
| **Flagright** [V4] 📰 | Vận hành đội điều tra | Hạn theo loại case; lấy mẫu kiểm chất lượng có checklist; agent chạy ngầm rồi mới làm cùng người; so agent với người trên case cũ |
| **Unit21** [V5] 📰 | Mức tự chủ của agent | Bốn nấc tự chủ chỉnh theo hàng đợi; nhật ký mỗi lần agent chạy: xem gì, kiểm gì, giả định gì |
| **SymphonyAI** [V6] 📰 | Màn hình bằng chứng | Bảng bằng chứng gồm dòng thời gian, biểu đồ, tóm tắt; việc bắt buộc trước khi đóng; cho phép cãi lại agent |
| **Lucinity** [V7] 📰 | Case đến tay đã chuẩn bị sẵn | Agent gom bằng chứng **trước** khi người mở case |
| **Salv** [V8] 📰 | Chia sẻ thông tin giữa ngân hàng | Alert tự đóng vẫn lưu lại; thử kịch bản trên dữ liệu cũ. Mạng chia sẻ để sau |
| **Verafin** [V9] 📰 | Dữ liệu liên ngân hàng | Agent theo vai: AML, gian lận, rà khách rủi ro cao, trừng phạt |
| **Quantexa** [V10] 📰 | Nối dữ liệu rời thành một khách | Gộp thực thể và cho xem **vì sao** hai hồ sơ được coi là một |
| **Monzo** [V11] 📗 | Dừng và hỏi khách trước khi chuyển | Luồng ở mục 5.2 |
| **Grab Griffin** [V12] 📗 | Vận hành luật ở quy mô lớn | Luật chạy ngầm, mở dần từ 1% tới 100%, quay lại bản cũ, hai người duyệt |

### 3.2 Bản đồ clone

🟢 lấy ngay từ đầu · 🟡 lấy sau · ⚪ không lấy

| Chức năng | Học từ | Trong repo | Mức | Slice |
|---|---|:---:|:---:|:---:|
| Hồ sơ 360 của khách | Quantexa, Marble | ❌ | 🟢 | 1 |
| Hộp thư theo nhóm, "case tiếp theo" | Marble | ❌ | 🟢 | 1 |
| Hạn xử lý, cảnh báo sắp trễ | Flagright, Unit21 | ❌ | 🟢 | 1 |
| Hai người duyệt | Flagright, Unit21, Grab | ❌ | 🟢 | 1 |
| Dòng thời gian và bảng bằng chứng | SymphonyAI, Marble | ❌ | 🟢 | 1 |
| Đồ thị dòng tiền | Hầu hết | 🟡 có API | 🟢 | 1, 2 |
| Luật có phiên bản, chạy thử, chạy ngầm | Marble, Grab, Unit21 | ❌ | 🟢 | 2 |
| Typology gồm nhiều luật | Tazama | ❌ | 🟢 | 2 |
| Agent chuẩn bị case sẵn, có nhật ký từng bước | Lucinity, Unit21 | 🟡 | 🟢 | 3 |
| Agent chạy ngầm trước khi được dùng | Flagright | ❌ | 🟢 | 3 |
| Hỏi khách trước khi chuyển tiền | Monzo | ❌ | 🟢 | 4 |
| Sàng lọc liên tục, miễn trừ có hạn | Marble, Jube | ❌ | 🟢 | 5 |
| Lấy mẫu kiểm chất lượng | Flagright, Unit21 | ❌ | 🟢 | 6 |
| Soạn luật bằng ngôn ngữ thường | Unit21, Marble | ❌ | 🟡 | 6 |
| Bình luận, nhắc tên, đính kèm | Flagright | ❌ | 🟡 | Sau |
| Mạng chia sẻ giữa ngân hàng | Salv, Verafin | ❌ | 🟡 | Sau |
| Agent tự đóng case | Unit21, SymphonyAI, Verafin | ❌ | ⚪ | Không |
| Nộp STR thẳng cho cơ quan nhà nước | Flagright, Unit21 | ❌ | ⚪ | Chỉ xuất file |

### 3.3 Giấy phép

| Dự án | Giấy phép | Được làm gì ở đây |
|---|---|---|
| Marble | Elastic License 2.0, nguồn mở để đọc nhưng không phải OSI | Đọc tài liệu, học quy trình. **Không chép code.** Cấm bán lại dạng dịch vụ |
| Tazama | Apache-2.0 | Có thể tham khảo cả code, giữ ghi công |
| Jube | AGPL-3.0 | Học chức năng. **Không chép code** nếu không muốn cả repo theo AGPL |

---

## 4. Điểm khác biệt

> **Đã chốt 24/12/2026: giữ cả K1, K2, K3.**

Hãng lớn đã có gần hết các chức năng nhìn thấy được. Khác biệt nên nằm ở **thứ họ ít công khai: hệ thống bỏ sót bao nhiêu, và lời giải thích của AI có đáng tin không**.

"Chưa thấy" dưới đây nghĩa là không thấy trên các trang công khai đã đọc. Nó không chứng minh là không hãng nào có.

| # | Ý tưởng | Hãng gần nhất đang làm gì | Đánh giá |
|---|---|---|---|
| **K1** | **Báo số ca có thể đã bỏ sót.** Mỗi ngày xem ngẫu nhiên một ít khách dưới ngưỡng, rồi ước lượng số bỏ sót kèm khoảng tin cậy | Flagright và Unit21 lấy mẫu để kiểm chất lượng case. Chưa thấy ai báo ước lượng bỏ sót | **Chọn.** Cần ít code, trả lời câu hỏi khó nhất của người quản lý |
| **K2** | **AI phải tự phản biện.** Nêu bằng chứng ủng hộ và phản đối; bỏ bằng chứng chính thì kết luận phải đổi | Các hãng có trích nguồn và điểm tự tin. Paper [S9 trong PRODUCT_RESEARCH](PRODUCT_RESEARCH.md#10-nguồn) đã làm trên quy mô nghiên cứu | **Chọn.** Không mới về học thuật, nhưng chưa thấy thành tính năng cho điều tra viên |
| **K3** | **Làm cho Việt Nam.** Tên không dấu và đảo thứ tự, 14 dấu hiệu của Điều 28, hạn báo cáo, **soạn STR theo Mẫu 01 của Thông tư 58** | FPT IS đã làm AML cho ngân hàng Việt Nam, MSB là dự án thứ sáu [P5] 📰. Chưa thấy họ công bố bộ thử tên tiếng Việt | **Chọn.** Bộ thử tên và bản đồ độ phủ có thể công khai |
| K4 | Theo một dòng tiền từ nạn nhân tới lúc rửa xong | Verafin, Flagright, Unit21 đều bán cả gian lận lẫn AML | **Dùng làm câu chuyện demo**, không gọi là khác biệt |
| K5 | Đo xem lời giải thích có giúp người làm đúng hơn không | Chưa thấy hãng nào công bố | Làm bản nhỏ ở slice 6 |
| K6 | Bộ đánh giá agent công khai, chia theo số đối tác | L1 AML Bench có, nhưng bên bán agent tự chấm | Làm nếu bộ case ở slice 3 đủ tốt |

**Một câu mô tả:** *platform FinCrime nói rõ nó có thể đã bỏ sót gì, và bắt AI đưa cả bằng chứng chống lại chính nó.*

**Khi nào bỏ ý tưởng**
- K1: khoảng tin cậy quá rộng để ra quyết định. Rủi ro này có thật. Ví dụ có 4.000 khách dưới ngưỡng và 2,1% số khách lấy mẫu là đáng xem (tính bằng Clopper–Pearson):

  | Lấy mẫu trong 28 ngày | Ước tính bỏ sót | Khoảng tin cậy 95% |
  |---|---:|---:|
  | 5 khách mỗi ngày, tổng 140 | 86 | 18 – 245 |
  | 20 khách mỗi ngày, tổng 560 | 86 | 44 – 149 |

  Cách giảm: lấy mẫu dày hơn ở vùng ngay dưới ngưỡng rồi tính lại theo trọng số, và gộp nhiều tháng.
- K2: phần phản đối không giúp người điều tra đổi được quyết định sai nào trên bộ đánh giá.
- K3: fuzzy có sẵn đã xử lý tốt tên tiếng Việt.

---

## 5. Bài học kỹ thuật cho từng module

### 5.1 Mule

Một paper tháng 10/2026 dùng dữ liệu ngân hàng Ấn Độ, 94.063 tài khoản có nhãn, 2,6% là mule [P6] 📘.

| | PR-AUC | Precision trong 500 tài khoản đầu |
|---|---:|---:|
| Tốt nhất trong nhóm cây (LightGBM) | 0,733 | khoảng 0,56 |
| GNN của tác giả | 0,815 | khoảng 0,68 |
| RelGNN | 0,860 | khoảng 0,68 |

- Ở **100** tài khoản đầu, nhóm cây ngang hoặc hơn GNN. Vậy ngân sách nhỏ thì GBT đủ; hàng đợi dài mới cần GNN.
- Xếp hạng tốt hơn chưa chắc ra quyết định tốt hơn: RelGNN có PR-AUC cao nhất nhưng F1 thấp hơn GNN của tác giả (0,793 so với 0,866).
- Đây là một lần chia dữ liệu của một paper. Phải chạy lại mới dùng để chọn model.

Một hệ thống khác đang chạy thật dùng LightGBM, SHAP rồi LLM viết lời kể. Tỷ lệ alert đúng tăng từ 61% lên 89% so với luật [P7] 📙, do tác giả tự báo.

### 5.2 Lừa đảo lúc chuyển tiền

Cách Monzo làm [V11] 📗:

```text
model giao dịch cho xác suất
  → rủi ro cao: tạm dừng, hỏi khách vài câu
  → LLM chỉ đọc câu trả lời và rút ra đặc trưng
  → model thứ hai cho xác suất mới
  → ghép hai xác suất → cho đi, hoặc chuyển người xem
```

Họ báo chặn thêm hơn 20% gian lận, cả về tiền và số vụ, trong dưới 10 giây. Họ không nêu mốc so sánh hay thời gian đo.

**Điều đáng chép nhất: LLM không ra quyết định.**

Cảnh báo cho khách:
- Cảnh báo giống nhau lặp lại sẽ mất tác dụng dần; một nghiên cứu Đan Mạch thấy nhắc lại sau 3 tháng giữ được hiệu quả ít nhất 6 tháng [P8] 📙.
- Chỉ 33% người Anh được hỏi nói họ đọc cảnh báo của ngân hàng [P9] 📰, khảo sát do bên bán công cụ tài trợ.
- Nên hỏi câu cụ thể theo tình huống thay vì một dòng cảnh báo chung.

Bối cảnh Việt Nam: tới 23/03/2026, hệ thống SIMO của Ngân hàng Nhà nước có 149 đơn vị và hơn 688.000 tài khoản, phương tiện thanh toán bị đánh dấu. Tới 12/04 có hơn 3,7 triệu cảnh báo, hơn 1,2 triệu giao dịch được dừng hoặc hủy [P10] 📰. Danh sách chỉ biết tài khoản **sau khi** bị báo, nên điểm mule tính trước có chỗ đứng.

### 5.3 Phân việc cho người

Có bộ dữ liệu FiFAR gồm dự đoán giả lập của 50 người phân tích trên 1 triệu hồ sơ, và phương pháp giao việc theo sức chứa và chi phí sai [P11] 📙. Dùng để thử câu hỏi "case nào nên giao cho ai", nhưng chỉ khi hàng đợi cơ bản đã chạy.

### 5.4 Thử né tránh

Các paper 2026 cho thấy thêm hoặc bớt giao dịch có thể làm GNN bỏ sót, và train với ví dụ né tránh giúp model bền hơn [P12] 📙. Áp dụng ở slice 6 cho cả luật, GBT và GNN.

### 5.5 Nhãn đến trễ

Một paper thử nhãn trễ 0–90 ngày: ROC-AUC gần như không đổi nhưng average precision tụt mạnh [P13] 📙. Vì vậy mọi phép đo ở các module phải mô phỏng độ trễ nhãn, và không dùng ROC-AUC để chọn model.

---

## 6. Dữ liệu cho module mới

| Bộ | Thật hay tự sinh | Giấy phép | Trước khi dùng |
|---|---|---|---|
| **RBIH NFPC phase 2** | Paper nói lấy từ hoạt động ngân hàng thật, đã bỏ một số cột định danh; khoảng 400 triệu giao dịch | **Chưa rõ** | Đọc điều khoản trên Kaggle. Coi như dữ liệu cá nhân: không commit, không gửi LLM ngoài |
| **Lừa đảo chuyển khoản của FCA** | Tự sinh; 15 triệu giao dịch, 61.000 vụ, 7 kiểu lừa | Cần được cấp quyền vào sandbox | Số liệu chỉ mới thấy qua trích đoạn, trang gốc trả 403 |
| **BAF** | Sinh từ dữ liệu thật đã ẩn danh | Code Apache-2.0; dữ liệu **chưa rõ** | Kiểm trang Kaggle |
| **RBA** | Sinh từ log đăng nhập thật; hơn 33 triệu lần | CC BY 4.0 | Dùng được, ghi công |
| **FiFAR** | Tự sinh trên BAF | **Chưa rõ** | Kiểm trước |
| **Elliptic2** | Bitcoin; 122.000 nhóm có nhãn | Repo Apache-2.0, dữ liệu tải ở trang Elliptic | Kiểm điều khoản tải; chia theo thực thể |

**Các bộ này không có chung khách hàng.** Vì vậy:
1. Mỗi module báo số đo trên bộ riêng của nó.
2. Demo xuyên module chạy trên **bộ mô phỏng của dự án**: một nhóm khách giả, có vụ lừa, mule và chuỗi rửa tiền nối nhau.
3. Không bao giờ báo hiệu quả platform dựa trên bộ mô phỏng, vì mình tự đặt luật cho nó.

---

## 7. Không trộn gian lận và AML ở đâu

| | Gian lận | AML |
|---|---|---|
| Mục tiêu | Không để mất tiền | Phát hiện và báo cáo |
| Tốc độ | Vài trăm mili giây | Theo ngày |
| Khách biết không | **Phải** cảnh báo khách | **Không được** tiết lộ việc báo cáo, Điều 40 |
| Sai thì sao | Mất tiền hoặc phiền khách | Bỏ sót tội phạm hoặc trễ hạn luật |

Từ đó có bốn ràng buộc:

1. **Tách quyền.** Nhân viên gian lận thấy "tài khoản có tín hiệu rủi ro", không thấy đã có STR hay chưa.
2. **Câu chữ cho khách không nhắc tới AML.** Test phải quét mọi thông báo ra ngoài.
3. **Không cộng thẳng điểm giữa các module.** Mỗi module hiệu chỉnh riêng và có ngân sách riêng.
4. **Điểm model chỉ được hỏi khách hoặc tạo alert.** Giữ giao dịch phải có căn cứ của Điều 44. Khách trả lời xong thì vẫn là người quyết định, trừ các căn cứ đó.

---

## 8. Giới hạn của nghiên cứu này

- Chưa mở được sản phẩm thật nào. Tài liệu Unit21 cần đăng nhập, Hawk AI chặn truy cập, tài liệu Flagright chỉ có phần API. Phần giao diện dựa vào ảnh trong tài liệu Marble, ảnh trong mã nguồn Jube và hình trên trang giới thiệu của Flagright, Hummingbird, Unit21.
- Mọi con số giảm việc, giảm báo nhầm của hãng đều **không có cỡ mẫu và mốc so sánh**. Không dùng làm mục tiêu.
- Bảng giá của Marble không cho biết chắc tính năng nào miễn phí.
- Chưa đọc được bài của McKinsey về AI agent trong FinCrime (hết thời gian chờ).
- Nghiên cứu phỏng vấn 15 người làm AML (CHI 2026) mới đọc được tóm tắt, xem [PAIN_POINTS](PAIN_POINTS.md). Nên phỏng vấn 3–5 người làm AML hoặc gian lận trước khi chốt giao diện.
- Thông tư 27/2025 và 58/2026 **đã đối chiếu bản hợp nhất gốc**, xem [BUSINESS_WORKFLOWS](BUSINESS_WORKFLOWS.md). SIMO và sổ tay phối hợp giữa các ngân hàng vẫn chỉ đọc qua báo.

---

## 9. Nguồn

**Hãng và sản phẩm**

| Mã | Nguồn |
|---|---|
| V1 | Marble: [tài liệu](https://docs.checkmarble.com/docs/what-is-marble) · [case](https://docs.checkmarble.com/docs/overview.md) · [phiên bản luật](https://docs.checkmarble.com/docs/versioning.md) · [AI review](https://docs.checkmarble.com/docs/ai-review.md) · [giấy phép](https://github.com/checkmarble/marble/blob/main/LICENSE) |
| V2 | [Tazama](https://github.com/tazama-lf/docs) |
| V3 | Jube: [mã nguồn](https://github.com/jube-home/aml-fraud-transaction-monitoring) · [tài liệu](https://jube.io/docs) |
| V4 | Flagright: [case](https://www.flagright.com/case-management) · [agent](https://www.flagright.com/ai-forensics) |
| V5 | Unit21: [case](https://www.unit21.ai/products/case-management) · [agent](https://www.unit21.ai/products/ai-agent) |
| V6 | [SymphonyAI](https://www.symphonyai.com/financial-services/case-management/) |
| V7 | [Lucinity](https://lucinity.com) |
| V8 | [Salv](https://salv.com) |
| V9 | [Nasdaq Verafin](https://verafin.com/product/agentic-ai-workforce) |
| V10 | [Quantexa](https://www.quantexa.com/solutions/anti-money-laundering/) |
| V11 | [Monzo, 27/07/2026](https://monzo.com/blog/combining-generative-ai-and-predictive-modelling-to-fight-financial-crime) |
| V12 | [Grab Griffin, 2019](https://engineering.grab.com/griffin) |

**Paper, báo cáo, báo chí**

| Mã | Nguồn | Đọc |
|---|---|:---:|
| P1 | Gộp gian lận và AML: [SAS](https://www.sas.com/en_us/insights/articles/risk-fraud/what-is-framl.html) · [LexisNexis](https://risk.lexisnexis.com/global/en/insights-resources/article/framl-the-rising-necessity-in-combating-financial-crime) · [Sanction Scanner](https://www.sanctionscanner.com/blog/aml-and-fraud-convergence-framl-what-it-means-for-your-compliance-program-1387) | 📙 |
| P2 | [Sender Shortcuts trên Elliptic2](https://arxiv.org/abs/2611.29744) · [Elliptic2](https://arxiv.org/abs/2404.19109) | 📙 |
| P3 | [When Concealed Links Cannot Be Recovered](https://arxiv.org/abs/2609.26171) | 📙 |
| P4 | [Bất thường trong dữ liệu thương mại UN Comtrade](https://arxiv.org/abs/2512.14410) | 📙 |
| P5 | [FPT IS và MSB](https://fpt-is.com/en/msb-and-fpt-launch-new-anti-money-laundering-project-modernising-compliance-risk-management-in-banking-operations/) | 📰 |
| P6 | [Money-Mule Detection as a Relational Learning Problem](https://arxiv.org/abs/2610.21314) | 📘 |
| P7 | [Detection, Attribution, Narration](https://arxiv.org/abs/2607.17586), OCBC | 📗 |
| P8 | [Nghiên cứu cảnh báo tại Đan Mạch](https://link.springer.com/article/10.1007/s10610-024-09573-1) | 📙 |
| P9 | [Khảo sát Tunic Pay và Opinium](https://thepaypers.com/fraud-and-fincrime/news/research-by-tunic-pay-opinium-shows-banks-scam-warnings-fail-to-stop-customers-taking-risks-to-make-payments) | 📰 |
| P10 | SIMO: [VietNamNet](https://vietnamnet.vn/en/vietnam-anti-fraud-banking-system-blocks-177-million-in-suspicious-transfers-2519899.html) · [The Star](https://www.thestar.com.my/business/business-news/2026/05/06/banks-enhance-digital-shields-against-fraud) | 📰 |
| P11 | [FiFAR](https://arxiv.org/abs/2312.13218) · [giao việc theo sức chứa](https://arxiv.org/abs/2403.06906) | 📙 |
| P12 | [Robust Multigraph GNN](https://arxiv.org/abs/2610.31718) | 📙 |
| P13 | [When the Label Arrives Late](https://www.neura.market/ai-and-ml-research-papers/when-the-label-arrives-late-label-latency-and-alert-budgets-in-anti-money-laundering-machine-learnin) | 📙 |

**Dữ liệu:** [RBIH](https://www.kaggle.com/datasets/abhyudayrbih/rbih-nfpc-phase-2) · [BAF](https://github.com/feedzai/bank-account-fraud) · [RBA](https://github.com/das-group/rba-dataset) · [FiFAR](https://github.com/feedzai/fifar-dataset) · [FCA](https://www.fca.org.uk/firms/digital-sandbox/authorised-push-payment-synthetic-data) · [Elliptic2](https://github.com/MITIBMxGraph/Elliptic2)
