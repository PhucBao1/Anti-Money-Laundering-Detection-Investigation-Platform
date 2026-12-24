# Luồng nghiệp vụ

> Ngày: 24/12/2026 · Trạng thái: đề xuất, chưa code
> Đi kèm: [PAIN_POINTS](PAIN_POINTS.md) · [AGENT_IMPACT](AGENT_IMPACT.md) · [UI_UX](../ui/UI_UX.md) · [ROADMAP](ROADMAP.md)
> **Mức đọc nguồn:** 📗 bản gốc, đọc phần liên quan · 📙 tóm tắt hoặc trích đoạn · 📰 báo, hãng · 🔧 đề xuất của tôi

## Mục lục

1. [Bức tranh chung](#1-bức-tranh-chung)
2. [Luồng AML](#2-luồng-aml)
3. [Báo cáo giao dịch đáng ngờ gồm những gì](#3-báo-cáo-giao-dịch-đáng-ngờ-gồm-những-gì)
4. [Luồng gian lận và lừa đảo](#4-luồng-gian-lận-và-lừa-đảo)
5. [Luồng biết khách hàng](#5-luồng-biết-khách-hàng)
6. [Luồng vận hành phía sau](#6-luồng-vận-hành-phía-sau)
7. [Các đồng hồ phải chạy](#7-các-đồng-hồ-phải-chạy)
8. [Chưa chắc](#8-chưa-chắc)
9. [Nguồn](#9-nguồn)

---

## 1. Bức tranh chung

Platform không chỉ "chỉ ra ai gian lận". Phát hiện là bước đầu tiên trong năm bước, và phần lớn công của con người nằm ở bốn bước sau.

```mermaid
flowchart LR
  A[Phát hiện] --> B[Phân loại] --> C[Điều tra] --> D[Quyết định và báo cáo] --> E[Học lại]
  E -.nhãn, ngưỡng, mẫu kiểm.-> A
  F[Gian lận: phút] --> A
  G[AML: ngày] --> A
  H[KYC, sàng lọc: theo chu kỳ] --> A
```

| | Đội gian lận | Đội AML |
|---|---|---|
| Câu hỏi | Có chặn kịp tiền không? | Có đủ cơ sở để báo cáo không? |
| Đơn vị việc | Một giao dịch, một cuộc gọi | Một khách và nhóm liên quan |
| Nhịp | Phút | Ngày làm việc |
| Kết quả | Cho đi, hủy, tra soát, hạn chế tài khoản | Đóng, theo dõi, báo cáo |
| Dùng chung | Hồ sơ khách, dòng tiền, tín hiệu, nhật ký | Như bên trái |

---

## 2. Luồng AML

| # | Bước | Ai | Việc thật sự phải làm | Kết quả | Màn hình |
|:---:|---|---|---|---|---|
| 1 | **Sinh alert** | Hệ thống | Chạy luật và model cuối ngày; ghi lý do, giờ xảy ra, giờ phát hiện | Tín hiệu | |
| 2 | **Gom và xếp** | Hệ thống | Gộp mọi tín hiệu của một khách vào một case; xếp theo hạn rồi rủi ro | Case mới | Hàng đợi |
| 3 | **Chuẩn bị** | Agent | Lấy hồ sơ, 6–12 tháng giao dịch, đối tác, case cũ; nêu điểm ủng hộ, phản đối, còn thiếu | Gói bằng chứng | Case |
| 4 | **Phân loại** (L1) | Điều tra viên | So hành vi với hồ sơ; trả lời "có giải thích hợp lý không" | Đóng kèm lý do, hoặc chuyển sâu | Case |
| 5 | **Xin thêm thông tin** | L1, L2 | Hỏi chi nhánh hoặc người quản lý khách. **Câu hỏi không được để lộ khả năng báo cáo** | Câu trả lời, chứng từ | Case, mục Yêu cầu |
| 6 | **Điều tra sâu** (L2) | Điều tra viên cao | Lần theo đối tác, nguồn tiền, chủ sở hữu hưởng lợi, tin xấu; mở rộng nhóm | Nhận định, sơ đồ | Dòng tiền |
| 7 | **Lập báo cáo** | Người lập | Điền mẫu, viết lý do nghi ngờ, đính kèm sao kê và sơ đồ | Bản nháp | Soạn STR |
| 8 | **Kiểm soát** | Người kiểm soát | Kiểm số liệu, lập luận, trường bắt buộc | Trả lại hoặc trình | Phê duyệt |
| 9 | **Ký và gửi** | Người đại diện hợp pháp | Quyết định báo cáo, gửi Cục Phòng, chống rửa tiền | Báo cáo có số | Phê duyệt |
| 10 | **Theo sau** | Bộ phận AML | Nhận xác nhận, bổ sung hoặc thay thế, xếp lại rủi ro, tiếp tục theo dõi | Case đóng, khách được theo dõi | Báo cáo |

Trình tự 1–10 tổng hợp từ tài liệu nghề 📙 [N4]; bước 7–10 theo mẫu của Việt Nam 📗 [N1]. Phân L1, L2 là cách phổ biến ở ngân hàng, không phải yêu cầu của luật.

**Bốn quy tắc dễ làm sai**

1. **Ba chữ ký, không phải hai.** Mẫu có *người lập*, *người kiểm soát* và *người đại diện hợp pháp*. Hai vai sau được phép là một người. Bản thiết kế trước chỉ có "người duyệt" là thiếu.
2. **Phải báo cả giao dịch chưa hoàn thành**, và không phụ thuộc số tiền (Điều 7.2).
3. **Báo cáo và quan hệ khách là hai quyết định riêng.** Gửi STR không tự động khóa tài khoản hay chấm dứt quan hệ.
4. **Không gửi mẫu STR này cho cơ quan khác.** Báo cho cơ quan khác theo Điều 37.3 phải dùng kênh khác (Điều 7.1).

---

## 3. Báo cáo giao dịch đáng ngờ gồm những gì

Nguồn: **Mẫu số 01/Phụ lục III**, dành cho ngân hàng, theo Thông tư 58/2026, hiệu lực 01/12/2026 📗 [N1]. Đây là đầu ra quan trọng nhất của đội AML, nên màn hình soạn STR phải bám đúng mẫu.

| Phần | Nội dung | Ai điền được | Ghi chú cho thiết kế |
|---|---|---|---|
| Đầu | Bổ sung hoặc thay thế báo cáo số nào | Máy | Phải có quan hệ giữa các báo cáo |
| **I** | Ngân hàng, người chịu trách nhiệm, người lập | Máy | Cấu hình |
| **II** | Người hoặc tổ chức thực hiện: định danh, nghề, địa chỉ, **mọi tài khoản và trạng thái**, người được ủy quyền, chủ sở hữu hưởng lợi | Máy, từ KYC | Thiếu trường thì chỉ ra thiếu gì, không tự bịa |
| **III** | Người, tổ chức liên quan | Máy | Chỉ điền trường có thông tin |
| **IV.1** | Khoản nào của Điều 27, 28; hoặc dấu hiệu tự xác định | Máy gợi ý, người chọn | Mỗi luật phải gắn sẵn điều khoản |
| **IV.2** | Hoàn thành hay chưa; tổng tiền; **bảng tiền vào, tiền ra theo từng đối tác** | Máy, bằng SQL | Tài khoản đáng ngờ toàn bộ: 20 đối tác lớn nhất, còn lại gộp |
| **IV.3** | Mô tả, phân tích lý do | **LLM viết nháp**, người sửa | Mỗi câu phải trỏ về bằng chứng |
| **IV.4** | Cơ sở hợp lý để nghi ngờ | **LLM viết nháp**, người quyết định | Đây là phần chịu trách nhiệm nhất |
| **IV.5** | Loại tội phạm có thể liên quan, 28 lựa chọn | LLM gợi ý, người chọn | |
| **IV.6** | Ngày phát hiện | Máy | Lấy từ `detected_at`, không cho sửa lặng lẽ |
| **V** | Việc đã xử lý | Máy, từ nhật ký | |
| **VI** | Hồ sơ mở tài khoản; **sao kê từ ít nhất 6 tháng trước**; **sơ đồ dòng tiền, bắt buộc nếu giao dịch đã hoàn thành**; sơ đồ quan hệ nếu có | Máy | Đồ thị phải xuất được thành tài liệu |

**Kết luận quan trọng:** phần lớn mẫu là dữ liệu có cấu trúc. Máy điền bằng truy vấn; LLM chỉ nên viết IV.3, IV.4 và gợi ý IV.1, IV.5. Cho LLM điền cả mẫu là tự rước lỗi số liệu.

Hai điều kiện kiểm tự động khác: mọi người trong cùng báo cáo phải có liên hệ với nhau và liên hệ đó phải nằm trong phần mô tả; khoảng thời gian và tổng tiền phải khớp bảng dòng tiền.

---

## 4. Luồng gian lận và lừa đảo

| # | Bước | Ai | Việc | Màn hình |
|:---:|---|---|---|---|
| 1 | **Chấm lúc chuyển** | Hệ thống | Điểm người gửi, người nhận, bối cảnh; vượt mức thì hỏi khách | `bank-demo` |
| 2 | **Hỏi khách** | Khách, LLM đọc | Hai, ba câu theo tình huống; khách hủy hoặc tiếp tục | `bank-demo` |
| 3 | **Gọi lại** | Nhân viên gian lận | Với ca rủi ro cao: gọi qua số đã đăng ký, theo kịch bản, giúp khách tự nhận ra mình bị lừa | Bàn xử lý gian lận |
| 4 | **Quyết định** | Nhân viên gian lận | Cho đi, khách hủy, hoặc chuyển cấp nếu có căn cứ giữ theo luật | Bàn xử lý gian lận |
| 5 | **Khách báo bị lừa** | Tổng đài | Ghi lời kể, giao dịch, kênh kẻ gian dùng; **bấm giờ ngay** | Vụ lừa đảo |
| 6 | **Tra soát** | Nhân viên gian lận | Gửi yêu cầu cho ngân hàng nhận, theo dõi hạn trả lời, nhắc, chuyển cấp | Tra soát |
| 7 | **Lần theo tiền** | Gian lận | Xem tiền còn ở đâu, đã chuyển tiếp chưa; báo ngân hàng kế tiếp | Dòng tiền |
| 8 | **Xử lý tài khoản nhận** | Gian lận, KYC | Rà mule: chủ thật, cho thuê, hay bị chiếm. Hạn chế theo thẩm quyền | Mule |
| 9 | **Chuyển AML** | Hệ thống | Tạo tín hiệu trong ngày; AML **tự quyết định** riêng | Case |
| 10 | **Khép lại với khách** | Gian lận | Kết quả, tiền lấy lại được, việc khách nên làm | Vụ lừa đảo |

**Vì sao cần bước 3.** Đánh giá độc lập chính sách chống lừa đảo của Anh ghi rằng đội chuyên trách thường phải nói chuyện trực tiếp với khách để phá thế bị thao túng 📗 [N2]. Cảnh báo trên màn hình chưa đủ.

**Vì sao cần bước 6, 7.** Cùng báo cáo: ngân hàng gửi chỉ lấy lại **16% giá trị**, và lấy lại được một phần hoặc toàn bộ ở **28% số vụ**. Chặn trước vẫn hơn đuổi theo sau.

**Ở Việt Nam:** có sổ tay phối hợp giữa các ngân hàng qua NAPAS (Quyết định 71/QĐ-HHNH) nhưng đây là thỏa thuận tự nguyện, không phải căn cứ phong tỏa 📰 [N5]. Vì vậy hạn trả lời ở màn hình Tra soát phải là **cấu hình**, không ghi cứng.

---

## 5. Luồng biết khách hàng

Theo Điều 4 Thông tư 27/2025 đã sửa 📗 [N1]:

| Bước | Quy định | Hệ thống phải có |
|---|---|---|
| Xếp rủi ro | Thấp, trung bình, cao; ngay hoặc trong **10 ngày làm việc** sau khi nhận biết khách | Việc tự sinh, có hạn |
| Rà lại | Tối thiểu **5 năm, 2 năm, 1 năm** một lần cho thấp, trung bình, cao; có thay đổi thì cập nhật ngay | Lịch rà và rà theo sự kiện |
| Tính chu kỳ | Từ ngày hoàn thành lần nhận biết hoặc cập nhật gần nhất | Lưu ngày hoàn thành, không dùng ngày mở việc |
| Khách rủi ro cao, cá nhân | Thu nhập trung bình ít nhất 6 tháng; nơi làm việc; nguồn tiền | Checklist riêng |
| Khách rủi ro cao, tổ chức | Ngành chính; doanh thu 2 năm; nguồn tiền | Checklist riêng |
| Phê duyệt khách rủi ro cao | Cao hơn **ít nhất một cấp** so với khách trung bình | Tuyến duyệt theo mức rủi ro |
| Có nghi ngờ | **Không được** áp dụng biện pháp giảm nhẹ | Tín hiệu đáng ngờ phải tự tắt chế độ giảm nhẹ |

**Việc tồn đọng có hạn:** hồ sơ đã quá chu kỳ vào ngày 01/12/2026 phải cập nhật xong trong tối đa **6 tháng** (Điều 8 Thông tư 58). Đây là một hàng đợi lớn, rất hợp để demo.

**Sàng lọc:** tên trùng danh sách → so từng trường → trùng, không trùng, hoặc cần thêm thông tin → nếu trùng thì chuyển cấp ngay. Hệ thống quét danh sách là **bắt buộc** với đơn vị được chuyển tiền điện tử (Điều 10.1b).

---

## 6. Luồng vận hành phía sau

| Luồng | Các bước | Vì sao phải có |
|---|---|---|
| **Đổi luật** | Đề xuất → chạy thử trên dữ liệu cũ → người khác duyệt → chạy bóng → bật → theo dõi → quay lại nếu cần | Đổi ngưỡng sai là ngập alert hoặc bỏ sót |
| **Báo cáo định kỳ** | Gom giao dịch giá trị lớn và chuyển tiền điện tử → kiểm lỗi → gửi → xử lý phản hồi | Bắt buộc, có hạn hằng ngày |
| **Kiểm chất lượng** | Lấy mẫu case đã đóng → người khác chấm theo checklist → trao đổi lại | Người điều tra cũng sai |
| **Ước lượng bỏ sót** | Lấy ngẫu nhiên khách dưới ngưỡng → trộn vào hàng đợi mà không báo → ước lượng | Khác biệt K1 |
| **Kiểm định model** | Người độc lập chạy lại → so nhóm khách → duyệt hoặc trả | Model không tự duyệt mình |
| **Quản lý đội** | Xem tải, hạn, tồn đọng → chuyển việc → xem lý do case bị trả lại | Tồn đọng là rủi ro pháp lý |

---

## 7. Các đồng hồ phải chạy

| Việc | Hạn | Nguồn |
|---|---|:---:|
| STR | 3 ngày làm việc từ ngày phát sinh, **hoặc** 1 ngày làm việc từ ngày phát hiện | Luật, Điều 37.2 📗 |
| Có dấu hiệu tội phạm: báo cơ quan có thẩm quyền và NHNN | 24 giờ từ khi phát hiện | Luật, Điều 37.3 📗 |
| Cục xác nhận đã nhận STR | 5 ngày làm việc từ khi nhận đủ | Điều 7.3 [N1] 📗 |
| Báo cáo giá trị lớn và chuyển tiền điện tử | Trước **16 giờ** ngày làm việc kế tiếp | Điều 10.2 [N1] 📗 |
| Ngưỡng chuyển tiền điện tử | Trong nước từ **500 triệu đồng**; quốc tế từ **1.000 USD** | Điều 9.1 [N1] 📗 |
| Tự phát hiện báo cáo điện tử có sai sót | Sửa trong 1 ngày làm việc | Điều 10.3a [N1] 📗 |
| Cục báo thiếu hoặc sai | 7 ngày làm việc | Điều 10.3b [N1] 📗 |
| Xếp rủi ro khách mới | 10 ngày làm việc | Điều 4.1c [N1] 📗 |
| Trì hoãn giao dịch có căn cứ | Tối đa 3 ngày làm việc | Luật, Điều 44 📗 |

Lịch ngày làm việc phải có ngày nghỉ lễ Việt Nam. Hoãn case không làm dừng các đồng hồ này.

---

## 8. Chưa chắc

- Thời gian L1, L2 mỗi case: các nguồn nghề nêu số rất khác nhau (5–10 phút và 20–40 phút cho L1), nên **không dùng làm mục tiêu**. Phải tự đo.
- Sổ tay của Hiệp hội Ngân hàng: mới đọc qua báo, chưa có bản gốc.
- Quy định chờ tối thiểu 24 giờ với chuyển tiền lớn tới người nhận mới (công văn 6190/NHNN-TT) mới đọc qua báo. Cần bản gốc trước khi làm vào `bank-demo`.
- Định dạng tệp gửi Cục Phòng, chống rửa tiền không công khai. Đồ án chỉ xuất bản theo mẫu giấy.
- Cách ngân hàng Việt Nam chia L1, L2 trong thực tế: chưa có nguồn. Cần phỏng vấn.

---

## 9. Nguồn

| Mã | Nguồn | Đọc |
|---|---|:---:|
| N1 | [Văn bản hợp nhất 124/2026/VBHN-TT-NHNN](https://datafiles.chinhphu.vn/cpp/files/vbpq/2026/12/124-vbhn-nhnn.signed.pdf), 23/12/2026: Thông tư 27/2025 đã sửa bởi Thông tư 58/2026. Đọc Điều 4–10 và Mẫu 01 | 📗 |
| N2 | [Frontier Economics cho PSR (Anh)](https://www.frontier-economics.com/media/2ctd3jq2/app-fraud-evaluation-final-summary-report-26-06-26.pdf), đánh giá chính sách lừa đảo APP, 2026. Đọc phần kết luận, hành động của ngân hàng, kết quả với khách và chi phí | 📗 |
| N3 | [Luật Phòng, chống rửa tiền hợp nhất 159/2026](https://datafiles.chinhphu.vn/cpp/files/vbpq/2026/10/159-vbhn-vpqh.signed.pdf) | 📗 |
| N4 | Tài liệu nghề về quy trình điều tra: Sanction Scanner, LedgerDrift; trích đoạn sổ tay FFIEC | 📙 |
| N5 | Báo Việt Nam về Quyết định 71/QĐ-HHNH, SIMO, công văn 6190/NHNN-TT | 📰 |
