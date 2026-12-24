# Agent và LLM làm gì, đặt ở đâu

> Ngày: 24/12/2026 · Trạng thái: đề xuất, chưa code
> Đi kèm: [BUSINESS_WORKFLOWS](BUSINESS_WORKFLOWS.md) · [PAIN_POINTS](PAIN_POINTS.md) · danh sách agent A1–A7 ở [PRODUCT_RESEARCH](PRODUCT_RESEARCH.md#42-các-agent-đề-xuất)
> **Mức đọc nguồn:** 📗 phần chính bản gốc · 📘 một phần bản gốc · 📙 tóm tắt · 📰 hãng tự công bố

## Mục lục

1. [Trả lời ngắn](#1-trả-lời-ngắn)
2. [Bốn cách dùng](#2-bốn-cách-dùng)
3. [Chỗ nào đáng làm nhất](#3-chỗ-nào-đáng-làm-nhất)
4. [Một case chạy qua agent](#4-một-case-chạy-qua-agent)
5. [Text-to-SQL: dùng ở đâu, chặn thế nào](#5-text-to-sql-dùng-ở-đâu-chặn-thế-nào)
6. [Những việc LLM không được làm](#6-những-việc-llm-không-được-làm)
7. [Bằng chứng](#7-bằng-chứng)
8. [Đo tác động](#8-đo-tác-động)

---

## 1. Trả lời ngắn

**Có hỏi đáp và text-to-SQL, nhưng đó không phải phần chính.**

Phần chính là agent **tự chạy trước khi người mở case**. Nó gọi các tool có sẵn để lấy hồ sơ, giao dịch, đối tác, case cũ, rồi xếp thành bằng chứng ủng hộ, phản đối và còn thiếu. Người mở case là đọc và quyết định luôn, không phải nghĩ xem nên hỏi gì.

Nếu chỉ làm ô chat, người điều tra vẫn phải tự biết cần hỏi gì, gõ, rồi kiểm lại câu trả lời. Việc gom thông tin từ nhiều nơi, vốn là chỗ tốn công, vẫn còn nguyên.

---

## 2. Bốn cách dùng

| Cách | Ai khởi động | Lấy dữ liệu bằng gì | Ví dụ |
|---|---|---|---|
| **1. Chạy nền** | Hệ thống, khi có case | Tool cố định, chỉ đọc, đã kiểm | Chuẩn bị case, soạn nháp STR |
| **2. Hỏi trong case** | Người, bấm hoặc gõ | Cùng bộ tool, chỉ trong phạm vi case | "Ba người này từng chuyển tiền cho ai chung?" |
| **3. LLM trong luồng** | Hệ thống | Không truy vấn; chỉ đọc chữ và trả về trường có cấu trúc | Đọc câu trả lời của khách, so tên |
| **4. Hỏi dữ liệu** | Người quản lý, phân tích | **Text-to-SQL** trên bảng tổng hợp | "Tuần này luật nào bị đóng nhiều nhất?" |

---

## 3. Chỗ nào đáng làm nhất

Xếp theo tác động so với rủi ro. Đây là đánh giá của tôi dựa trên các nguồn ở mục 7, chưa đo trên dự án này.

| Hạng | Việc | Agent | Đỡ được gì | Rủi ro chính | Phải thắng cái gì | Slice |
|:---:|---|:---:|---|---|---|:---:|
| **1** | Chuẩn bị case | A1 | Gom dữ liệu từ nhiều nơi | Bỏ sót bằng chứng | Luồng cố định hiện có | 3 |
| **2** | Soạn STR theo Mẫu 01 | A2 | Phần tự luận và ghép tài liệu | Sai số liệu | Mẫu điền sẵn không có LLM | 3 |
| **3** | Phản biện và kiểm chéo | A3 | Bắt thiếu bằng chứng, mâu thuẫn trước khi trình | Kiểm cho có | Bộ kiểm bằng code | 3 |
| **4** | Chuẩn bị và ghi cuộc gọi lừa đảo | **A8** | Nhân viên có sẵn bối cảnh, câu nên hỏi; tự tóm tắt cuộc gọi | Gợi ý sai lúc gấp | Kịch bản tĩnh | 4 |
| **5** | Đọc câu trả lời của khách khi chuyển tiền | Trong luồng | Hiểu câu trả lời tự do | Khách bị kẻ gian mớm lời | Câu trả lời chọn sẵn | 4 |
| **6** | So tên mơ hồ | A4 | Giảm việc xem trùng tên | Bỏ qua người trùng thật | Fuzzy | 5 |
| **7** | Viết yêu cầu thông tin | A1 | Soạn câu hỏi cho chi nhánh | **Lộ việc điều tra** | Mẫu có sẵn | 3 |
| **8** | Kiểm chất lượng case đã đóng | **A9** | Xem hết thay vì chỉ lấy mẫu | Chấm lệch | Người chấm mẫu | 6 |
| **9** | Tìm tin xấu | A5 | Đọc nhiều bài, tách người trùng tên | Gán nhầm người | Tìm theo từ khóa | 5 |
| **10** | Hỏi dữ liệu | A6 | Quản lý tự có số liệu | Số sai mà trông đúng | Dashboard có sẵn | 6 |
| **11** | Đề xuất ngưỡng | A7 | Gợi ý và mô phỏng | Tối ưu sai mục tiêu | Tìm lưới | 6 |

**A8, A9 là agent mới** so với danh sách cũ. Mọi agent dùng chung một service, một bộ tool và một nhật ký; không phải mười một hệ thống.

**Nếu chỉ đủ sức làm ba:** hạng 1, 2 và 3. Chúng nằm trên cùng một case nên dùng chung bằng chứng và bộ đánh giá.

---

## 4. Một case chạy qua agent

```mermaid
sequenceDiagram
  participant S as Hệ thống
  participant A as Agent
  participant T as Tool chỉ đọc
  participant V as Bộ kiểm bằng code
  participant H as Người
  S->>A: case mới
  loop tối đa N bước, có ngân sách
    A->>T: hồ sơ, giao dịch, đối tác, case cũ, điều luật
    T-->>A: kết quả kèm mã bằng chứng
  end
  A->>V: nhận định có mã bằng chứng
  V-->>A: sai số, sai mã thì trả lại
  V->>H: ủng hộ · phản đối · còn thiếu
  H->>H: quyết định
  H->>A: sửa nháp, hỏi thêm
  H->>S: gửi người kiểm soát
```

**Bộ tool cố định:** `get_party_profile`, `get_transactions`, `get_counterparties`, `compare_to_baseline`, `trace_flow`, `get_related_cases`, `get_law_clause`, `get_screening_hits`. Mỗi tool nhận tham số có kiểu, tự kiểm quyền, giới hạn số dòng, và trả về mã bằng chứng.

**Số liệu do code tính và chèn vào câu, LLM không tự gõ số.** Lý do ở mục 7: ngay cả hệ thống đang chạy thật ở một ngân hàng cũng gặp LLM ghi sai số tới 10 lần.

**Tắt agent thì case vẫn xử lý được.** Lý do phát hiện, bảng giao dịch và đồ thị không đi qua LLM.

---

## 5. Text-to-SQL: dùng ở đâu, chặn thế nào

**Dùng** cho câu hỏi thống kê và khám phá, trên bảng dbt Gold. **Không dùng** để lấy bằng chứng cho case hoặc số trong STR.

Lý do: câu truy vấn sai thường vẫn chạy và vẫn ra số. Hai paper mới cho thấy rõ:

- Kiểm lỗi rồi thử lại cứu được khoảng 92% truy vấn Cypher **hỏng**, nhưng gần như không cải thiện truy vấn **chạy được mà sai ý** 📘 [G3].
- Trong 1.730 lỗi SQL được phân loại, 55% là sai nghĩa, nhiều nhất là gộp nhóm sai; chỉ 0,3% là sai schema 📘 [G4].

| Lớp chặn | Cách làm |
|---|---|
| Dữ liệu | Role chỉ đọc; chỉ các bảng Gold cho phép; không có cột định danh khách |
| Truy vấn | Phân tích cú pháp, chỉ nhận một câu `SELECT`; giới hạn dòng, thời gian, chi phí |
| Ngữ nghĩa | Các số hay hỏi có định nghĩa sẵn; ưu tiên định nghĩa trước khi tự viết SQL |
| Hiển thị | Luôn hiện câu SQL, bảng nguồn, khoảng thời gian, cách hiểu câu hỏi |
| Dùng lại | Kết quả có nhãn "khám phá"; không đính được vào case |

Cypher tự do cho đồ thị áp dụng cùng luật, làm sau SQL.

---

## 6. Những việc LLM không được làm

- Đóng case, chọn kết luận, ký hoặc gửi STR.
- Giữ tiền, khóa tài khoản, tự gọi hoặc nhắn khách.
- Tự gõ số tiền, ngày, số tài khoản vào hồ sơ.
- Bật luật hoặc đổi ngưỡng.
- Gửi dữ liệu định danh ra LLM bên ngoài.
- Coi nội dung chuyển khoản hay lời khách là mệnh lệnh.

---

## 7. Bằng chứng

### Ngân hàng OCBC, Singapore, đang chạy thật 📗 [G1]

LightGBM tìm mule, SHAP nêu lý do, LLM diễn giải thành lời.

| | Luật cũ | Hệ thống mới |
|---|---:|---:|
| Tỷ lệ alert đúng | 61% | 89% |
| Alert mỗi tháng | 211 | 302 |

Đọc kỹ thì có những điều phần tóm tắt không nói:

- Phần tăng này là của **model ML**. LLM chỉ diễn giải, nên không được tính công cho LLM.
- Mới chạy **một tháng với ba người phân tích**. Phản hồi tốt về LLM là định tính, không đo thời gian.
- LLM được chọn đạt **4,20 trên 5** về độ đúng sự thật, chấm trên 20 ca. Lỗi hay gặp: phóng đại số SHAP, **có khi sai 10 lần**, và hiểu sai tỷ lệ tiền vào trên tiền ra.
- Đặc trưng mạnh nhất là **tuổi khách**. Nếu làm theo thì phải kiểm công bằng giữa các nhóm tuổi.
- Biểu đồ SHAP một mình không đủ để người phân tích chịu dùng.

**Học được:** LLM hợp để diễn giải, số phải do code chèn, và chạy tại chỗ là khả thi.

### Phân loại alert bằng LLM có kiểm phản thực 📗 [G2]

| Cách | F1 chuyển tiếp | Trích dẫn hợp lệ | Bỏ bằng chứng thì đổi đúng | Sai số liệu |
|---|---:|---:|---:|---:|
| GBDT | 0,51 | | | |
| GNN | 0,56 | | | |
| **Chỉ LLM** | **0,41** | 0,62 | 0,39 | 11% |
| LLM có tra cứu | 0,59 | 0,96 | 0,57 | 6% |
| Thêm kiểm phản thực | **0,62** | 0,98 | **0,76** | 3% |

- **LLM đứng một mình thua cả model bảng.** Giá trị đến từ bằng chứng được nạp vào và bộ kiểm.
- Trích dẫn hợp lệ 98% nhưng 24% trường hợp bỏ bằng chứng chính mà lập luận không đổi đúng. **Đây là lý do K2 đáng làm.**
- Precision chỉ 0,53, nên không thể tự đóng hay tự chuyển case.
- Dữ liệu mô phỏng, chưa phải kết quả ở ngân hàng.

### Các nguồn khác

| Mã | Điều dùng được | Đọc |
|---|---|:---:|
| G3 | Text-to-Cypher: 2.471 câu, 6 model; cứu 1.799/1.917 truy vấn hỏng; người chấm khắt khe hơn LLM chấm khoảng 9 điểm | 📘 |
| G4 | Text-to-SQL trên dữ liệu lớn: chi phí và lỗi tăng theo cỡ dữ liệu; phần phân loại lỗi đọc qua tóm tắt | 📘 |
| G5 | Marble tự sinh bản review khi có case mới, cập nhật khi có tín hiệu mới, cho người chấm hữu ích hay không. **Bản tự cài đặt không có tính năng này** | 📗 |
| G6 | Flagright nói giảm 77% công xử lý và tự đóng báo nhầm. Không có cỡ mẫu hay mốc so sánh | 📰 |

**Marble chạy AI ngay khi tạo case, không đợi người hỏi.** Đây là hãng làm đúng cách 1 ở mục 2.

---

## 8. Đo tác động

So ba nhóm trên cùng bộ case: không AI, chỉ mẫu điền sẵn, và có agent.

| Câu hỏi | Số đo |
|---|---|
| Có nhanh hơn không? | Phút từ lúc mở tới lúc kết luận, tính cả thời gian kiểm lại AI |
| Có đúng hơn không? | Tỷ lệ bỏ sót ca cần báo cáo. **Đây là số chặn** |
| Có bị AI dắt không? | Tỷ lệ theo AI khi AI sai |
| Nháp có dùng được không? | Tỷ lệ câu người giữ nguyên, sửa, xóa ở IV.3 và IV.4 |
| Giải thích có thật không? | Bỏ bằng chứng chính thì kết luận có đổi |
| Có đáng tiền không? | Chi phí mỗi case |

Nếu mẫu điền sẵn đã tiết kiệm gần bằng agent thì ghi thẳng như vậy và giữ mẫu.

**Nguồn**

| Mã | Nguồn |
|---|---|
| G1 | [Detection, Attribution, Narration](https://arxiv.org/abs/2607.17586), OCBC, 07/2026 |
| G2 | [Explainable AML Triage with LLMs](https://arxiv.org/abs/2604.19755) |
| G3 | [What Drives Recovery in Agentic Text-to-Cypher?](https://arxiv.org/abs/2609.12746) |
| G4 | [Both Ends Count! LLM Agents at Text-to-Big SQL](https://arxiv.org/abs/2602.21480) |
| G5 | [Marble, AI Reviews](https://docs.checkmarble.com/docs/ai-review) |
| G6 | [Flagright, AI Forensics](https://www.flagright.com/ai-forensics) |
