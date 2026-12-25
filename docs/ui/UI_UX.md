# UI/UX và frontend

> Ngày: 24/12/2026 · Trạng thái: `console` cho vụ rửa tiền đã chạy ([frontend/](../../frontend)); màn hình lừa đảo, biết khách hàng và `bank-demo` chưa làm
> Bản mẫu bấm được: [mockup.html](mockup.html), dữ liệu giả · Phạm vi: [PLATFORM_SCOPE](../product/PLATFORM_SCOPE.md) · Kiến trúc: [TARGET_ARCHITECTURE](../architecture/TARGET_ARCHITECTURE.md)

## Mục lục

1. [Hiện trạng và quyết định](#1-hiện-trạng-và-quyết-định)
2. [Người dùng](#2-người-dùng)
3. [Danh sách màn hình](#3-danh-sách-màn-hình)
4. [Các màn hình chính](#4-các-màn-hình-chính)
5. [Quy tắc thiết kế có căn cứ](#5-quy-tắc-thiết-kế-có-căn-cứ)
6. [Vòng đời case](#6-vòng-đời-case)
7. [Hệ thiết kế](#7-hệ-thiết-kế)
8. [Kiến trúc frontend](#8-kiến-trúc-frontend)
9. [API còn thiếu](#9-api-còn-thiếu)
10. [Kiểm thử và đo](#10-kiểm-thử-và-đo)

---

## 1. Hiện trạng và quyết định

Bản mẫu đầu tiên bị chê đúng: trống, thiếu màn hình, khó hiểu luồng. Bản này làm lại sau khi xem ảnh màn hình thật của các hãng.

| Quyết định | Lý do |
|---|---|
| **Hai app:** `console` cho nhân viên, `bank-demo` cho khách chuyển tiền | Hai nhóm người dùng khác hẳn nhau |
| **Trang chủ và menu đổi theo vai** | Điều tra viên cần việc sắp hết hạn, đội gian lận cần cuộc gọi đang chờ. Một trang chung không phục vụ được cả hai |
| **Case luôn hiện bước hiện tại và một việc tiếp theo** | Trả lời thẳng lỗi "khó hiểu luồng dùng" |
| **Mỗi màn hình chỉ nêu một việc cần làm** | Bản trước hiện 6 tab và 4 ô cùng lúc nên khó hiểu. Giờ cột phải đổi theo bước: kiểm tra, rồi kết luận, rồi soạn báo cáo |
| **Menu tối đa 7 mục**, màn hình con nằm ở hàng tab phía trên | Vai quản lý trước đây có 17 mục |
| **Dùng tiếng Việt thường** | "Vụ việc", "cảnh báo", "tài khoản trung gian" thay cho case, alert, mule. Từ nào khó thì bấm vào có giải thích |
| **Có hướng dẫn 12 bước** | Đi hết một vụ từ phát hiện tới đủ chữ ký, rồi sang phía lừa đảo và quản lý |
| Dày thông tin như phần mềm ngân hàng, gọn và thoáng như fintech | Theo yêu cầu: kết hợp cả hai |
| Dùng lại khung frontend của ecommerce | Đã chạy được: Next.js, TypeScript, Keycloak, client sinh từ OpenAPI |
| `console` ưu tiên từ 1.280 px, `bank-demo` ưu tiên điện thoại | Theo nơi dùng thật |

### Học gì từ màn hình thật của các hãng

Xem ảnh trong tài liệu và trang công khai của họ, không phải dùng thử sản phẩm.

| Hãng | Thấy trong ảnh | Mình làm theo |
|---|---|---|
| **Marble** | Nhiều hộp thư theo cấp; trang case có hồ sơ khách, alert, dòng thời gian và ô AI; nút "case chưa ai nhận tiếp theo" | Bố cục hai cột của case, nút nhận case tiếp theo |
| **Hummingbird** | Case là một danh sách bước, có vòng tiến độ "3 trên 11" và số ngày còn lại | Thanh sáu bước và danh sách kiểm tra bắt buộc |
| **Flagright** | Hạn theo từng trạng thái, bảng đội ngũ, bảng chấm chất lượng, mô phỏng agent trước khi bật | Đội ngũ, Kiểm chất lượng, Trung tâm agent |
| **Unit21** | Menu hành động kèm danh sách kiểm tra | Chưa đủ bước thì chưa kết luận được |
| **Sumsub** (chỉ đọc chữ) | Mẫu case theo loại việc, chia tải, báo cáo tự động | Báo cáo định kỳ |
| **Jube** | Tab dày, tên trường thô, mã GUID, biểu đồ tròn | Ví dụ nên tránh: luôn dịch dữ liệu thô thành câu |

---

## 2. Người dùng

| Vai | Việc hằng ngày | Cần nhất | Không được thấy hoặc làm |
|---|---|---|---|
| **Điều tra viên AML** (người lập) | Xem case, kết luận, soạn STR | Đủ bằng chứng ở một chỗ, biết case nào gấp | Tự ký kiểm soát báo cáo mình lập |
| **Người kiểm soát** | Đọc, ký hoặc trả lại STR | Thấy ngay phần AI viết và điểm còn yếu | Ký báo cáo mình lập |
| **Người đại diện hợp pháp** | Ký lần cuối | Tóm tắt ngắn, hạn, ai đã ký | Ký trước khi kiểm soát xong |
| **Nhân viên gian lận** | Gọi lại khách, tra soát | Bối cảnh cuộc gọi trong vài giây | Biết khách có STR hay case AML |
| **Nhân viên KYC** | Rà khách, trùng tên, báo cáo định kỳ | So hai hồ sơ cạnh nhau | Lý do phía sau "biện pháp tăng cường" |
| **Quản lý phát hiện** | Chỉnh luật, xem model, chia việc | Biết trước số alert tăng hay giảm | Tự bật luật mình sửa |
| **Người kiểm định, kiểm toán** | Kiểm model, tra nhật ký | Truy ngược được mọi quyết định | Sửa bất cứ thứ gì |
| **Khách hàng** | Chuyển tiền | Hiểu vì sao bị hỏi | Thông tin về AML hay về người nhận |

Người kiểm soát và người đại diện hợp pháp có thể là một người, người lập thì không. Đây là vai suy ra từ luật và tài liệu các hãng, **chưa phỏng vấn người thật**. Bản mẫu có sáu vai, chưa có vai kiểm toán riêng.

---

## 3. Danh sách màn hình

"Có" nghĩa là bấm thử được trong bản mẫu. Tên ở đây là tên chức năng; nhãn trên menu dùng từ dễ hiểu hơn, ví dụ "Tra soát" là "Tìm lại tiền".

**Menu:** Trang chủ · Vụ rửa tiền · Vụ lừa đảo · Báo cáo · Khách hàng · Phát hiện · Vận hành.

| Nhóm | Màn hình | Vai chính | Bản mẫu | Yêu cầu |
|---|---|---|:---:|---|
| Công việc | Trang chủ theo vai | Mọi vai | Có | US-1.14 |
| | Hàng đợi AML | Điều tra viên | Có | US-1.4, 1.5, 1.7 |
| | **Chi tiết case** | Điều tra viên | Có | US-1.7, 1.13, 3.10, 3.15 |
| | **Xử lý lừa đảo** | Gian lận | Có | US-4.7, 4.10, 4.12 |
| | Tra soát | Gian lận | Có | US-4.11 |
| | Phê duyệt | Kiểm soát, đại diện | Có | US-1.6, 3.14 |
| Điều tra | Khách hàng 360 | Mọi vai, mỗi vai thấy khác nhau | Có | US-1.10, 4.9 |
| | Dòng tiền toàn màn hình | Điều tra viên | Có | US-2.9 |
| | **Soạn báo cáo STR** | Điều tra viên | Có | US-3.4, 3.12, 3.13 |
| | Hỏi dữ liệu | Điều tra viên, quản lý | Có | US-6.8 |
| Biết khách hàng | Sàng lọc tên | KYC | Có | US-5.4, 5.5 |
| | Rà soát hồ sơ | KYC | Có | US-5.2, 5.3, 5.9 |
| | Báo cáo định kỳ | KYC, đại diện | Có | US-5.8 |
| Phát hiện | **Kịch bản và luật** | Quản lý | Có | US-2.6, 2.8 |
| | Model | Quản lý, kiểm định | Có | US-2.7, 6.2 |
| | **Độ phủ và bỏ sót** | Quản lý, kiểm định | Có | US-6.1, 6.4, 6.9 |
| Vận hành | Trung tâm agent | Quản lý, điều tra viên | Có | US-3.5, 3.9 |
| | Đội ngũ | Quản lý | Có | US-6.9 |
| | Kiểm chất lượng | Kiểm soát | Có | US-6.10, 6.12 |
| | Nhật ký | Kiểm toán | Có | US-1.12 |
| Khách | **Chuyển tiền và câu hỏi** (`bank-demo`) | Khách hàng | Có | US-4.5, 4.7 |
| Chung | Đăng nhập; báo cáo bổ sung hoặc thay thế; hoãn case | Tùy màn hình | Chưa | US-1.9, 3.14 |

**Đã có trong `frontend/`:** trang chủ, hàng đợi AML, chi tiết case, phê duyệt, khách hàng, dòng tiền toàn màn hình, soạn báo cáo, kịch bản và luật, nhật ký của từng vụ. Các màn hình còn lại chưa làm.

Mục nào vai không có quyền thì ẩn. Mở thẳng địa chỉ thì thấy trang báo hết quyền, và **server vẫn phải tự kiểm**.

---

## 4. Các màn hình chính

### 4.1 Hàng đợi

```text
┌ Hộp thư: AML chung ▾ ────────── Hôm nay 100 chỗ · còn 37 · 4 case gấp ┐
│ [Lấy case tiếp theo]   Lọc: module ▾ hạn ▾ lý do ▾ người xử lý ▾     │
├───────┬──────────────────┬──────────────────────┬─────────┬──────────┤
│ Hạn   │ Khách            │ Vì sao có ở đây      │ Số tiền │ Trạng    │
│       │                  │                      │ 7 ngày  │ thái     │
├───────┼──────────────────┼──────────────────────┼─────────┼──────────┤
│ 5 giờ │ KH-20418         │ 23 nguồn → 1 đích    │ 1,84 tỷ │ Mới      │
│ 1 ngày│ KH-11873         │ Vòng tiền 4 bước     │ 620 tr  │ Đang xem │
│ 2 ngày│ KH-30992         │ Nhiều khoản sát ngưỡng│ 395 tr │ Mới      │
└───────┴──────────────────┴──────────────────────┴─────────┴──────────┘
```

- Sắp theo hạn trước, điểm sau. Hạn luật không được nhường cho điểm model.
- Nêu **lý do bằng chữ**, điểm số để phụ.
- Case lấy mẫu dưới ngưỡng: hệ thống lưu nguồn gốc, nhưng nhãn này **ẩn khỏi điều tra viên** tới khi họ kết luận, để không làm lệch cách xem.
- "Lấy case tiếp theo" giúp tránh chọn case dễ.
- Trạng thái rỗng: "Hết case hôm nay", kèm số case đang chờ duyệt.

### 4.2 Chi tiết case

```text
┌ Nguyễn Văn Khải KH-20418 · Rủi ro cao · Phải xong trước hết ngày mai ─────┐
│ ✓Chuẩn bị │ ▶Kiểm tra │ Kết luận │ Lập báo cáo │ Kiểm soát │ Ký và gửi    │
├──────────────────────────────────────────────┬────────────────────────────┤
│ Tổng quan · Giao dịch · Khách và lịch sử ·   │ Việc của bạn: kiểm tra 0/5 │
│ Hỏi chi nhánh                                │ ☐ Xem hồ sơ khách     [Mở] │
│                                              │ ☐ Xem giao dịch       [Mở] │
│ Vì sao cần xem                               │ ...                        │
│ • 23 người gửi trong 2 ngày [xem 23 giao dịch]├───────────────────────────┤
│ Dòng tiền                                    │ ▸ Hỏi trợ lý AI về vụ này  │
│ Trợ lý AI đã tìm thấy                        │                            │
│   Nghiêng về đáng ngờ │ Nghiêng về bình thường│                           │
│   Chưa biết                                  │                            │
└──────────────────────────────────────────────┴────────────────────────────┘
```

- **Cột phải luôn là một việc.** Đủ năm mục thì ô kiểm tra đổi thành ô kết luận, lưu xong thì đổi thành nút soạn báo cáo.
- **Mở ra là thấy bằng chứng.** Phần AI viết hiện sau khi điều tra viên ghi nhận định; gợi ý kết luận phải bấm mới hiện (xem 5.1).
- Bấm "xem 3 giao dịch" thì mở bảng và tô đúng các dòng đó.
- Chưa trình báo cáo thì còn sửa lại kết luận được, có ghi nhật ký.
- Vai khác mở vụ việc thì chỉ xem được, và thấy ai đang xử lý.
- "Hỏi trợ lý AI" chỉ trả lời từ bằng chứng của vụ đang mở, không gọi công cụ, không chạy SQL.
- Yêu cầu gửi chi nhánh bị chặn nếu có từ làm lộ việc điều tra.

| Phím | Việc | Phím | Việc |
|---|---|---|---|
| `N` | Case tiếp theo | `G` | Tới đồ thị |
| `J` / `K` | Bằng chứng kế, trước | `T` | Tới dòng thời gian |
| `C` | Mở hộp kết luận | `?` | Xem mọi phím |

Phím tắt không bao giờ tự nộp hay đóng case; luôn có bước xác nhận.

### 4.3 Luật và chạy thử

Vòng đời: **nháp → chạy thử trên dữ liệu cũ → chờ duyệt → chạy ngầm → bật → tắt**.

Bên trái là điều kiện và ngưỡng. Bên phải hiện ngay kết quả chạy thử:

| | Bản đang bật | Bản nháp |
|---|---:|---:|
| Alert mỗi ngày | | |
| Case đúng trong ngân sách | | |
| Chuỗi bị mất so với bản cũ | | |
| Typology tụt nhiều nhất | | |

Nút "Gửi duyệt" chỉ mở khi đã chạy thử. Người sửa không tự duyệt được.

### 4.4 Khách chuyển tiền

1. Nhập người nhận và số tiền như thường.
2. Rủi ro thấp: đi thẳng, không thêm bước.
3. Rủi ro cao: dừng và hỏi 2–3 câu theo tình huống. Ví dụ "Có ai đang gọi điện và hướng dẫn bạn chuyển khoản này không?"
4. Giải thích bằng lời dễ hiểu dựa trên **câu trả lời của khách**, và để lựa chọn mặc định an toàn: **Hủy chuyển tiền**. Không nói gì về tài khoản người nhận, ví dụ "mới mở" hay "nhận tiền từ nhiều người": đó là thông tin của người khác, và cũng chỉ cho kẻ gian biết mình bị phát hiện ở đâu.
5. Khách vẫn chuyển được sau khi xác nhận, trừ khi có căn cứ giữ theo luật.

Câu chữ cấm: "rửa tiền", "đáng ngờ theo AML", "đã báo cáo", "đang bị điều tra".

### 4.5 Soạn STR

Bám sáu phần của Mẫu số 01. Chi tiết từng trường ở [BUSINESS_WORKFLOWS](../product/BUSINESS_WORKFLOWS.md).

- Trái là mục lục, mục nào thiếu thì ghi "Thiếu". Giữa là nội dung. Phải là kết quả kiểm tự động và góp ý của agent phản biện.
- Mỗi phần ghi rõ **máy điền** hay **AI viết nháp**.
- Bảng đối tác giữ 20 dòng lớn nhất, phần còn lại gộp một dòng.
- Còn thiếu thì nút chính ghi "Điền N mục còn thiếu" và đưa tới đúng chỗ. Đủ rồi mới thành nút trình.
- Người kiểm soát trả lại thì phải ghi lý do; người lập thấy lý do đó ngay đầu báo cáo.

### 4.6 Xử lý lừa đảo

- Vụ vào đây khi **khách chọn** để ngân hàng gọi lại, không phải vì model tự giữ tiền.
- Hai cột: bên trái là ai đang chờ, bên phải là cuộc gọi. Phần ghi chép và kết quả chỉ hiện sau khi bấm gọi.
- AI chuẩn bị câu hỏi và tóm tắt cuộc gọi. Người gọi, sửa và lưu.
- Người nhận chỉ hiện mức tín hiệu rủi ro. Không có dấu vết nào của case AML.

### 4.7 Hỏi dữ liệu và Trung tâm agent

- **Hỏi dữ liệu** là nơi duy nhất dùng text-to-SQL. Luôn hiện cách hệ thống hiểu câu hỏi, câu SQL và nhãn "Khám phá". Xin số định danh hay ghi dữ liệu thì bị chặn.
- **Trung tâm agent** cho thấy từng lần chạy, từng bước, agent được và không được làm gì, và nút tắt tất cả. Tắt agent thì case vẫn xử lý được.

### 4.8 Độ phủ và ước lượng bỏ sót

Màn hình khác biệt nhất của dự án, gồm hai phần:

- **Bỏ sót:** "Trong 28 ngày, ước tính có **X** khách đáng xem nằm dưới ngưỡng, khoảng tin cậy 95% từ A tới B, dựa trên M khách lấy mẫu." Mẫu quá nhỏ thì ghi "chưa đủ mẫu", không hiện số.
- **Độ phủ:** 14 dấu hiệu của Điều 28 trên một bảng, mỗi ô có luật, model, test và ngày kiểm gần nhất. Ô trống nghĩa là chưa ai canh.
- **Kết luận đặt trên cùng**, kèm việc nên làm. Mỗi dấu hiệu ghi bằng chữ, không chỉ ghi số khoản, và dấu hiệu chưa canh nằm trên.

---

## 5. Quy tắc thiết kế có căn cứ

### 5.1 Đừng để AI làm người tự tin quá mức

Một nghiên cứu 2026 với 37 người và 3.735 lượt xem case gian lận thử tám kiểu giải thích SHAP: **không kiểu nào làm người đúng hơn rõ rệt, nhưng vài kiểu làm họ tự tin hơn nhiều**. Kiểu nào cũng không giúp nhanh hơn một cách chắc chắn ở ca khó ([nguồn](https://arxiv.org/abs/2604.22662), đọc một phần; số người phân tích chuyên nghiệp trong bài ghi không nhất quán).

Vì vậy:
1. Mặc định nêu **sự việc so với mức thường của chính khách đó**. Biểu đồ SHAP để ở phần nâng cao cho người kiểm định.
2. Gợi ý kết luận của AI ẩn tới khi bấm. Ở một phần case, bắt người chọn trước rồi mới xem.
3. Luôn có mục "Phản đối" và "Chưa biết".
4. Đo tỷ lệ người theo AI khi AI **sai**, không chỉ tỷ lệ đồng ý.

### 5.2 Đồ thị phải đọc được

Theo nghiên cứu của Mastercard và Feedzai ([nguồn](https://arxiv.org/abs/2605.10522)), chỉ có ba chuyên gia và hai case, nên xem là gợi ý:

1. Trục cố định: mỗi hàng một ngân hàng, từ trái sang phải theo thời gian. Không dùng bố cục tự trôi.
2. Trên khoảng 15 tài khoản thì gom nhóm. **Không bao giờ gom** nạn nhân, mule hay tài khoản đã bị kết luận.
3. Nhóm bấm mở được và xem được từng tài khoản.
4. Ít nút hơn không có nghĩa là dễ điều tra hơn. Gom theo số tiền nhìn gọn nhất nhưng bị chê là ít giá trị phân tích nhất.
5. Mặc định gom trong 24 giờ, cho người dùng chỉnh.
6. Luôn có bảng giao dịch tương đương cho người không đọc được đồ thị.

### 5.3 Bảo mật nằm trong giao diện

- Số tài khoản che bớt; bấm để xem đủ và ghi nhật ký.
- Trạng thái STR chỉ vai AML thấy. Vai khác không thấy cả số đếm.
- Chép, xuất và in đều ghi nhật ký.
- Nội dung chuyển khoản, tên khách là dữ liệu không tin cậy: hiện dạng chữ thuần, không dựng HTML hay link.

---

## 6. Vòng đời case

```mermaid
stateDiagram-v2
  [*] --> Moi
  Moi --> DangXem: nhận case
  DangXem --> ChoThongTin: hỏi chi nhánh hoặc hoãn
  ChoThongTin --> DangXem: có trả lời hoặc tới ngày
  DangXem --> DongKhongDangNgo: kết luận, có lý do
  DangXem --> SoanBaoCao: có cơ sở nghi ngờ
  SoanBaoCao --> ChoKiemSoat: người lập trình
  ChoKiemSoat --> SoanBaoCao: trả lại, có lý do
  ChoKiemSoat --> ChoKyGui: người kiểm soát ký
  ChoKyGui --> SoanBaoCao: trả lại, có lý do
  ChoKyGui --> SanSangGui: người đại diện hợp pháp ký
  SanSangGui --> DaGui: người gửi và nhập mã xác nhận
  DaGui --> SoanBaoCao: bổ sung hoặc thay thế, tạo bản mới
  DongKhongDangNgo --> [*]
  DaGui --> [*]
```

- Hệ thống **không tự gửi** cho Cục. Người gửi qua kênh chính thức rồi nhập mã xác nhận.
- Báo cáo bổ sung hoặc thay thế là bản mới, trỏ về bản cũ. Không sửa bản đã gửi.
- **Hoãn không dừng đồng hồ luật.** Không cho hoãn quá hạn.
- Case có tín hiệu mới sau khi đóng thì mở case mới có liên kết, không sửa kết luận cũ.
- Đóng ca không đáng ngờ có cần người thứ hai hay không là cấu hình theo mức rủi ro.
- Mọi chuyển trạng thái do server kiểm. Hai người cùng sửa thì người sau được báo xung đột.

---

## 7. Hệ thiết kế

Lấy token và thành phần của ecommerce làm gốc: biến CSS, sáng và tối, menu trái nền tối, một màu nhấn xanh, Be Vietnam Pro và Inter, shadcn/ui trên Radix. Tài liệu DESIGN_SYSTEM bên đó tự ghi là bản nháp chưa nghiên cứu, nên chỉ lấy phần nền.

| Hạng mục | Quy tắc |
|---|---|
| Màu | Đỏ chỉ dành cho quá hạn và rủi ro cao. Luôn kèm chữ hoặc hình, không dùng riêng màu |
| Mật độ | Hàng bảng 36 px ở console; nút tối thiểu 44 px ở `bank-demo` |
| Số | Cột số thẳng hàng; tiền ghi `1.840.000.000 ₫`; rê chuột xem số đủ khi viết tắt |
| Thời gian | Giờ Việt Nam; rê chuột xem UTC; ghi rõ giờ giao dịch hay giờ phát hiện |
| Dữ liệu giả | Dải "Dữ liệu mô phỏng" luôn hiện |
| Tiếp cận | WCAG 2.2 AA, dùng hết bằng bàn phím |

**Thành phần riêng cần xây:** `QueueRow`, `DeadlineBadge`, `ReasonList`, `EvidenceRef`, `MoneyFlowGraph`, `CaseTimeline`, `AgentPanel`, `ForAgainst`, `ApprovalBar`, `MaskedValue`, `DiffView`, `RuleSimulationTable`, `CoverageMatrix`, `EstimateWithInterval`, `CaseStepper`, `NextAction`, `ReportSectionNav`, `SignatureChain`, `CallbackPanel`, `AgentTrace`, `SqlAnswer`.

Mỗi màn hình phải có đủ: đang tải, rỗng, lỗi một phần, hết quyền, dữ liệu cũ. Lỗi một phần quan trọng nhất: **agent hoặc đồ thị hỏng thì người vẫn kết luận được bằng bảng giao dịch.**

---

## 8. Kiến trúc frontend

```text
frontend/
  apps/
    console/        # nhân viên
    bank-demo/      # khách chuyển tiền
  packages/
    ui/  api-client/  auth/  telemetry/  config/
  e2e/
```

| Chủ đề | Cách làm |
|---|---|
| Nền | Next.js App Router, React, TypeScript, Tailwind, pnpm và Turborepo; lấy phiên bản đang dùng ở ecommerce lúc bắt đầu |
| Đăng nhập | Keycloak. Trình duyệt chỉ giữ cookie phiên HttpOnly, không giữ access token |
| Gọi API | Trình duyệt → server của Next.js → service. Client sinh từ OpenAPI, CI báo lỗi khi lệch |
| Quyền | Next.js ẩn mục; **service mới là nơi quyết định** |
| Trợ lý | Truyền dần qua SSE; có nút dừng; mất kết nối thì đọc lại từ nhật ký, không chạy lại agent |
| Bảng dài | Phân trang bằng con trỏ, chỉ vẽ hàng đang thấy |
| Đồ thị | Tự vẽ SVG vì trục cố định, chuyển sang canvas khi đo thấy chậm |
| Trace | Nối từ trình duyệt tới service bằng OpenTelemetry |

Không cần từ ecommerce: `seller`, giỏ hàng, gói `tracking` đầy đủ, thí nghiệm A/B trên khách.

---

## 9. API còn thiếu

`case_manager` đã có, đều cần đăng nhập: trang chủ theo vai, hàng đợi, toàn bộ vòng đời vụ việc, dòng thời gian, bằng chứng, điểm, nhật ký, yêu cầu thông tin, hồ sơ khách. Danh sách đầy đủ ở trang `/docs` của service.

Ba điều giao diện cần biết:
- Mỗi thao tác gửi kèm `version` đang thấy. Trả về 409 nghĩa là vụ việc vừa đổi: tải lại rồi cho người dùng xem lại.
- `GET /v1/cases/{id}/scores` trả 409 cho tới khi điều tra viên gọi `:assess`.
- Yêu cầu thông tin có câu chữ lộ vụ việc trả 422 kèm các từ vi phạm.

| Cần thêm | Cho màn hình | Slice |
|---|---|:---:|
| `POST /v1/rules/{id}/versions`, `:simulate`, `:activate` | Luật | 2 |
| `POST /v1/cases/{id}/runs`, `GET /v1/runs/{id}/events`, `POST /v1/runs/{id}:cancel` | Trợ lý | 3 |
| `POST /v1/cases/{id}/reports`, `GET /v1/reports/{id}:export` | STR | 3 |
| `POST /v1/reports/{id}:submit`, `:sign`, `:return`, `:supplement`, `:replace` | STR, phê duyệt | 3 |
| `POST /v1/cases/{id}/questions` | Hỏi trong case | 3 |
| `GET /v1/callbacks`, `POST /v1/callbacks/{id}:complete` | Xử lý lừa đảo | 4 |
| `GET /v1/recalls`, `POST /v1/recalls` | Tra soát | 4 |
| `POST /v1/transfers:assess`, `POST /v1/transfers/{id}/answers` | `bank-demo` | 4 |
| `GET /v1/screening/hits`, `POST /v1/screening/hits/{id}:decide` | Sàng lọc | 5 |
| `GET /v1/regulatory-reports/{date}` | Báo cáo định kỳ | 5 |
| `GET /v1/coverage`, `GET /v1/estimates/missed` | Giám sát | 6 |
| `POST /v1/data-questions` | Hỏi dữ liệu | 6 |

Danh tính luôn lấy từ token, không nhận từ body.

---

## 10. Kiểm thử và đo

**Kiểm thử**

| Loại | Phải có |
|---|---|
| Playwright | Từ hàng đợi tới đủ ba chữ ký; người lập tự ký và ký sai thứ tự đều bị chặn; hết quyền; agent hỏng vẫn kết luận được |
| Bảo mật | Nhân viên gian lận gọi thẳng API không thấy STR; nội dung chuyển khoản chứa mã độc không chạy |
| Tiếp cận | axe không có lỗi nghiêm trọng; xử lý xong một case chỉ bằng bàn phím |
| Câu chữ | Quét thông báo cho khách, không có từ cấm |

**Đo người dùng thử**

Cho 3–5 người làm 10 case giả, một nửa có trợ lý, đổi thứ tự giữa người:

- Thời gian xong một case.
- Tỷ lệ đúng so với đáp án.
- Tỷ lệ theo AI khi AI sai.
- Số lần phải rời màn hình để tìm thông tin.

**Đã tự kiểm trên bản mẫu, 24/12/2026**

- Mở mọi màn hình ở cả sáu vai, cỡ 1.280 px và 375 px: không tràn ngang, không có nút dẫn tới trang bị cấm.
- Đi hết các luồng: ký đủ ba người, trả lại rồi trình lại, đóng vụ, gọi lại khách, gửi báo cáo hằng ngày, chia việc, chạy thử luật, tắt trợ lý AI.
- Quét chữ: vai gian lận và KYC không thấy báo cáo đáng ngờ.
- **Chưa kiểm:** người dùng thật, trình đọc màn hình, đi hết bằng bàn phím.

Với 3–5 người thì chỉ tìm được lỗi giao diện, không kết luận được về hiệu quả.
