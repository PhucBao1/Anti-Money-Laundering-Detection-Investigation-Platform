# Pain point

> Ngày: 24/12/2026 · Trạng thái: giả thuyết có nguồn, **chưa phỏng vấn người làm nghề**
> Đi kèm: [BUSINESS_WORKFLOWS](BUSINESS_WORKFLOWS.md) · [AGENT_IMPACT](AGENT_IMPACT.md) · [ROADMAP](ROADMAP.md)
> **Mức đọc nguồn:** 📗 bản gốc, đọc phần liên quan · 📙 tóm tắt hoặc trích đoạn · 📰 báo, hãng · 🔧 suy luận của tôi

## Mục lục

1. [Kết luận](#1-kết-luận)
2. [Điều tra viên AML](#2-điều-tra-viên-aml)
3. [Đội gian lận](#3-đội-gian-lận)
4. [Người quản lý và kiểm định](#4-người-quản-lý-và-kiểm-định)
5. [Khách hàng](#5-khách-hàng)
6. [Pain point sinh ra từ luật mới ở Việt Nam](#6-pain-point-sinh-ra-từ-luật-mới-ở-việt-nam)
7. [Xếp ưu tiên](#7-xếp-ưu-tiên)
8. [Câu hỏi phỏng vấn](#8-câu-hỏi-phỏng-vấn)
9. [Nguồn](#9-nguồn)

---

## 1. Kết luận

**Vấn đề lớn nhất không phải thiếu model, mà là từ alert tới quyết định có quá nhiều việc tay.** Người điều tra mở nhiều hệ thống, chép dữ liệu, tự ráp câu chuyện, rồi gõ lại vào mẫu báo cáo.

Ba vấn đề đáng giải nhất, theo thứ tự:

1. **P1: Ráp bằng chứng từ nhiều nơi.** Bằng chứng khá nhất, và phần mềm giải được.
2. **P2: Lập báo cáo tốn công, dễ sai.** Mẫu mới của Việt Nam vừa đổi ngày 01/12/2026.
3. **P3: Không biết mình bỏ sót bao nhiêu.** Ít ai nói ra, và là chỗ khác biệt K1.

---

## 2. Điều tra viên AML

### P1. Ráp bằng chứng từ nhiều hệ thống

- **Chuyện xảy ra:** một case phải xem lõi ngân hàng, hồ sơ KYC, danh sách, case cũ, bảng tính, tìm trên web. Mỗi nơi một cách đăng nhập, một mã khách.
- **Bằng chứng:** phỏng vấn 15 người làm AML; vấn đề được nêu nhiều nhất là phải xoay nhiều ứng dụng để làm xong một việc. Nhiều hệ thống không phủ hết quy trình và thiếu dữ liệu, nên họ phải làm tay và tự tìm đường vòng 📙 [Q1].
- **Vì sao vẫn còn:** hệ thống mua theo từng phòng, không có mã khách chung.
- **Giải bằng:** hồ sơ khách chung, agent gom bằng chứng trước, một màn hình case.
- **Đo:** số lần rời màn hình mỗi case; phút từ lúc mở tới lúc đủ bằng chứng.

### P2. Lập báo cáo tốn công

- **Bằng chứng:** khảo sát 15 ngân hàng Mỹ từ 100 tỷ USD: trung bình **21,41 giờ** cho mỗi SAR, so với ước tính chính thức 1,98 giờ 📙 [Q2]. Đây là hiệp hội ngân hàng đi vận động giảm gánh nặng, nên họ có lợi khi số cao.
- **Ở Việt Nam:** Mẫu 01 có sáu phần, bảng tiền vào và ra theo từng đối tác, sao kê từ ít nhất 6 tháng trước, sơ đồ dòng tiền bắt buộc 📗 [Q3]. Hạn chỉ 1 ngày làm việc từ ngày phát hiện.
- **Giải bằng:** điền sẵn từ dữ liệu; LLM viết nháp phần tự luận; bộ kiểm bắt trường thiếu và số không khớp.
- **Đo:** phút lập một báo cáo; số lần bị trả lại; số trường bắt buộc còn trống.

### P3. Alert quá nhiều, đa số vô ích

- **Bằng chứng:** phỏng vấn 8 chuyên gia nêu báo nhầm nhiều, phát hiện kém, chi phí cao 📙 [Q4]. Ở OCBC, luật cũ đúng 61%, model mới 89% 📗 [Q5]. Lưu ý 61% đã là khá cao so với hình dung thường gặp về luật.
- **Hậu quả thật:** cơ quan quản lý New York phạt Block 40 triệu USD; lượng alert tồn của họ tăng từ khoảng 18.000 (2018) lên hơn 169.000 (2020), một phần vì không lường trước tốc độ tăng khách 📙 [Q6].
- **Giải bằng:** gom theo khách, xếp theo ngân sách, và **chỉ giảm alert khi biết mình mất gì** (xem P8).
- **Đo:** tỷ lệ case có ích ở N case mỗi ngày; tuổi của case cũ nhất.

### P4. Hai người xem cùng một case, ra hai kết luận

- **Bằng chứng:** một thí nghiệm có đáp án chuẩn cho thấy khoảng 30% điều tra viên lệch đáng kể so với đáp án, và chuyển tiếp nhiều hơn dự kiến 40% 📙 [Q7]. Chưa mở được bản gốc, không rõ cỡ mẫu.
- **Vì sao:** hướng dẫn chung chung, không ai phản hồi cho người làm.
- **Giải bằng:** checklist theo loại case, bằng chứng phản đối luôn hiện, kiểm chất lượng trên mẫu.
- **Đo:** độ đồng thuận khi hai người xem độc lập cùng case.

### P5. Hỏi chi nhánh rồi chờ

- **Chuyện xảy ra:** thiếu nguồn tiền thì phải hỏi. Trao đổi qua email, không ai theo dõi, câu hỏi lỡ lời thì lộ việc điều tra.
- **Bằng chứng:** 🔧 suy từ quy trình và Điều 40 về bảo mật. **Chưa có nguồn trực tiếp**, cần phỏng vấn.
- **Giải bằng:** yêu cầu thông tin nằm trong case, có hạn, có bộ lọc từ nhạy cảm.

---

## 3. Đội gian lận

### P6. Chạy đua với tiền, mà thường thua

- **Bằng chứng:** ở Anh, sau khi có chính sách bồi hoàn, ngân hàng gửi chỉ thu hồi được **16% giá trị**, và lấy lại được ít nhiều ở **28% số vụ** 📗 [Q8].
- **Vì sao:** tiền đi qua nhiều ngân hàng; dữ liệu theo thời gian thực giữa các ngân hàng còn yếu. Ba nguyên nhân được nêu: phải đủ nhiều nơi tham gia mới có ích, nơi nhỏ tốn kém hơn lợi ích, và không ai điều phối.
- **Giải bằng:** đồng hồ trên từng vụ, xem tiền đã đi tới đâu, soạn sẵn yêu cầu tra soát.
- **Đo:** phút từ lúc khách báo tới lúc gửi tra soát; phần trăm tiền còn giữ được.

### P7. Khách đang bị thao túng, cảnh báo không ăn thua

- **Bằng chứng:** đội chuyên trách thường phải nói chuyện trực tiếp để khách tỉnh ra 📗 [Q8]. Hãng Tunic Pay khảo sát cũng nói cảnh báo không cản được nhiều khách 📰.
- **Giải bằng:** câu hỏi đúng tình huống; màn hình gọi lại có bối cảnh, câu hỏi gợi ý và ghi chép tự động.
- **Đo:** tỷ lệ khách dừng sau cuộc gọi, trên các ca lừa thật; tỷ lệ khách bình thường bị làm phiền.

### Phối hợp giữa ngân hàng ở Việt Nam

Có sổ tay chung và SIMO, nhưng báo nêu các vướng mắc: "ngay lập tức" không rõ là bao lâu, việc phối hợp là tự nguyện, khách phát hiện muộn 📰 [Q9]. Platform chỉ giải được phần **của mình**: gửi nhanh, đủ thông tin, theo dõi hạn.

---

## 4. Người quản lý và kiểm định

### P8. Không biết đã bỏ sót gì

- **Chuyện xảy ra:** báo cáo chỉ có alert đã sinh ra. Khách nằm dưới ngưỡng thì không ai xem, nên không ai biết.
- **Bằng chứng:** OCBC tự nói recall 0,816 nghĩa là bỏ sót khoảng 1 trong 5, nhưng chỉ tính **trên các ca đã được xem**, chưa phải toàn bộ khách 📗 [Q5]. Trong số trang công khai của các hãng đã đọc, chưa thấy nơi nào báo số này.
- **Giải bằng:** K1, lấy mẫu dưới ngưỡng, báo khoảng tin cậy.
- **Đo:** độ rộng khoảng tin cậy; số ca tìm được từ mẫu.

### P9. Đổi luật như mò trong tối

- **Bằng chứng:** 🔧 suy từ việc nhiều hãng bán riêng tính năng chạy thử luật, và từ mô tả của OCBC: siết luật thì sót, nới luật thì ngập 📗 [Q5].
- **Giải bằng:** chạy thử trên dữ liệu cũ, thấy rõ case được thêm và case bị mất.

### P10. Không biết đội đang kẹt ở đâu

- **Bằng chứng:** Block ở P3 📙; Flagright bán màn hình số case mở, trễ hạn, thời gian trung bình theo từng người 📰.
- **Giải bằng:** tải theo người, tuổi case, lý do bị trả lại. **Không xếp hạng người theo tốc độ**, vì sẽ khuyến khích đóng ẩu.

---

## 5. Khách hàng

- **Bị hỏi vô cớ:** chuyển tiền bình thường mà bị chặn, không hiểu vì sao. Báo cáo ở Anh thấy có tăng phiền hà, chủ yếu với giao dịch rủi ro cao 📗 [Q8].
- **Mỗi nơi xử một kiểu:** cùng một chính sách, tỷ lệ bồi hoàn giữa các ngân hàng từ 21% tới 94%, một phần do cách ghi dữ liệu 📗 [Q8].
- **Khai lại nhiều lần:** 🔧 mỗi phòng hỏi một lần. Cần phỏng vấn.

---

## 6. Pain point sinh ra từ luật mới ở Việt Nam

Đây là chỗ hệ thống nước ngoài khó làm ngay, và luật vừa đổi nên ai cũng đang phải sửa. Nguồn: 📗 [Q3].

| Thay đổi | Việc phát sinh | Cơ hội |
|---|---|---|
| Mẫu STR mới từ 01/12/2026, theo từng loại đơn vị | Sửa biểu mẫu, quy trình, đào tạo lại | Soạn STR đúng mẫu |
| Rà lại khách 5, 2, 1 năm | Hồ sơ quá hạn phải xong trong tối đa 6 tháng | Hàng đợi rà KYC, xếp theo rủi ro |
| Xếp rủi ro trong 10 ngày làm việc | Thêm một đồng hồ | Việc tự sinh |
| Có nghi ngờ thì không được giảm nhẹ | KYC phải biết tín hiệu từ giám sát | Hồ sơ khách chung |
| Phải có phần mềm quét danh sách và cảnh báo | Đơn vị nhỏ chưa có | Bộ thử tên tiếng Việt |

Quy tắc "có nghi ngờ thì không giảm nhẹ" xung đột nhẹ với bảo mật: nhân viên KYC cần biết **phải làm kỹ hơn**, nhưng không được biết đã có STR. Hệ thống chỉ đưa ra mức biện pháp, không đưa lý do.

---

## 7. Xếp ưu tiên

| Mã | Đau tới đâu | Bằng chứng | Ta giải được không | Slice |
|---|:---:|:---:|---|:---:|
| **P1** Ráp bằng chứng | Cao | Khá | Có, trọn vẹn trong demo | 1, 3 |
| **P2** Lập báo cáo | Cao | Khá | Có, theo Mẫu 01 | 3 |
| **P8** Không biết bỏ sót | Cao | Trung bình | Có, với dữ liệu có nhãn còn kiểm được ước lượng đúng hay sai | 1, 6 |
| **P3** Quá nhiều alert | Cao | Khá | Có, trên dữ liệu mô phỏng | 1, 2 |
| **P6** Đua với tiền | Cao | Tốt | Một phần, vì cần ngân hàng khác | 4 |
| **P7** Khách bị thao túng | Cao | Tốt | Một phần, không có khách thật để thử | 4 |
| **P4** Kết luận lệch nhau | Trung bình | Yếu | Có | 6 |
| **P9** Đổi luật | Trung bình | Yếu | Có | 2 |
| **P5** Hỏi rồi chờ | Trung bình | Chưa có | Có | 1 |
| **P10** Đội bị kẹt | Trung bình | Yếu | Có | 6 |

---

## 8. Câu hỏi phỏng vấn

Hỏi 3–5 người, mỗi người 30 phút. **Hỏi về lần gần nhất, không hỏi "có muốn tính năng X không".** Không xin dữ liệu khách hay chi tiết vụ việc.

1. Kể case gần nhất anh chị đóng, từ lúc mở máy tới lúc xong. Đã mở những màn hình nào?
2. Bước nào phải chép tay từ chỗ này sang chỗ khác?
3. Lần gần nhất phải hỏi chi nhánh: hỏi qua đâu, chờ bao lâu?
4. Báo cáo gần nhất bị trả lại vì sao?
5. Khi nào anh chị thấy một alert là vô ích ngay từ đầu?
6. Mẫu báo cáo mới làm khó ở phần nào?
7. Với đội gian lận: từ lúc khách báo tới lúc gửi được tra soát mất bao lâu, kẹt ở đâu?
8. Nếu AI đã viết sẵn một phần, anh chị sẽ kiểm lại phần nào trước tiên?

**Đổi kế hoạch khi nào:** nếu ba người trở lên không coi việc ráp dữ liệu là chỗ tốn công nhất, phải xem lại thứ tự slice 1 và 3.

---

## 9. Nguồn

| Mã | Nguồn | Đọc |
|---|---|:---:|
| Q1 | Pyper, Wiese, CHI 2026, [An Exploratory Study of Sociotechnical Issues for AML Workers](https://doi.org/10.1145/3772318.3791584). **Chỉ đọc được tóm tắt và trích đoạn**, bản đầy đủ chặn đọc tự động | 📙 |
| Q2 | [Khảo sát của Bank Policy Institute](https://bpi.com/bpi-survey-finds-fincen-significantly-underestimates-sar-filing-demands/), 2024 | 📙 |
| Q3 | [Văn bản hợp nhất 124/2026/VBHN-TT-NHNN](https://datafiles.chinhphu.vn/cpp/files/vbpq/2026/12/124-vbhn-nhnn.signed.pdf) | 📗 |
| Q4 | Oztas và cộng sự, [Transaction monitoring in anti-money laundering](https://staffprofiles.bournemouth.ac.uk/display/journal-article/392020), 2024 | 📙 |
| Q5 | OCBC, [Detection, Attribution, Narration](https://arxiv.org/abs/2607.17586), 2026 | 📗 |
| Q6 | [NYDFS, vụ Block](https://www.dfs.ny.gov/reports_and_publications/press_releases/pr202504101), 10/04/2025 | 📙 |
| Q7 | [Phỏng vấn Chris Brannigan](https://thefinancialcrimenews.com/financial-crime-investigations-insights-from-working-with-financial-crime-experts-interview-with-chris-brannigan/) | 📙 |
| Q8 | [Frontier Economics, đánh giá chính sách lừa đảo APP](https://www.frontier-economics.com/media/2ctd3jq2/app-fraud-evaluation-final-summary-report-26-06-26.pdf), 2026 | 📗 |
| Q9 | Báo Việt Nam về Quyết định 71/QĐ-HHNH và SIMO | 📰 |
