# PRD: platform chống tội phạm tài chính

> Trạng thái: Draft, chờ chủ repo duyệt · Ngày: 25/12/2026
> Trang này chỉ chốt **làm gì, cho ai, thế nào là xong**. Chi tiết nằm ở tài liệu được dẫn link.

## 1. Vấn đề

Từ cảnh báo tới quyết định có quá nhiều việc tay. Điều tra viên phải:

- mở nhiều hệ thống để ráp bằng chứng;
- gõ lại số liệu vào mẫu báo cáo;
- làm việc mà không ai biết hệ thống đã bỏ sót bao nhiêu.

Bằng chứng và mức độ tin cậy: [PAIN_POINTS](PAIN_POINTS.md).

## 2. Sản phẩm

**Platform nói rõ nó có thể đã bỏ sót gì, và bắt AI đưa cả bằng chứng chống lại chính nó.** Trung tâm là chống rửa tiền; lừa đảo, tài khoản trung gian và biết khách hàng dùng chung nền. Ba điểm khác biệt K1, K2, K3: [PLATFORM_SCOPE mục 4](PLATFORM_SCOPE.md#4-điểm-khác-biệt).

| Người dùng của bản đầu | Cần làm được |
|---|---|
| Điều tra viên | Biết vụ nào gấp, thấy đủ bằng chứng, kết luận, soạn báo cáo |
| Người kiểm soát | Đọc, ký hoặc trả lại |
| Người đại diện hợp pháp | Ký lần cuối |

Các vai còn lại: [UI_UX mục 2](../ui/UI_UX.md#2-người-dùng). Nghiệp vụ: [BUSINESS_WORKFLOWS](BUSINESS_WORKFLOWS.md).

## 3. Bản đầu gồm gì

Tương ứng bước 1–4 trong [ROADMAP](ROADMAP.md#thứ-tự-làm).

| Có trong bản đầu | Yêu cầu |
|---|---|
| Clone về chạy được; giao dịch đáng ngờ thành vụ việc có điểm, giờ, số tiền và lý do đúng | Slice 0, trừ phần đo lại model |
| Đăng nhập, phân vai, nhật ký chỉ ghi thêm | US-1.9, 1.12 |
| Hàng đợi theo khách, có hạn xử lý | US-1.1, 1.4, 1.5, 1.14 |
| Chi tiết vụ việc: lý do, dòng thời gian, sơ đồ dòng tiền, hồ sơ khách | US-1.7, 1.10, 1.13 |
| Người lập khác người duyệt | US-1.6 |
| Lấy mẫu ngẫu nhiên khách dưới ngưỡng, để sau này ước lượng bỏ sót (K1) | US-1.11 |
| Xem bằng chứng trước, điểm model sau | US-1.15 |
| AI tóm tắt, hỏi đáp, nêu bằng chứng ủng hộ và phản đối (K2) | US-3.1, 3.3, 3.6 đến 3.10, 3.15, 3.16 |
| Nháp báo cáo theo Mẫu 01, đủ ba chữ ký (K3) | US-3.4, 3.12, 3.14 |

**Chưa có trong bản đầu**
- Màn hình lừa đảo, biết khách hàng, quản trị. Bản mẫu đã vẽ, làm ở slice 4–6.
- Model mới và số đo model mới. Bản đầu dùng model hiện có qua API.
- Agent tự chọn bước và agent kiểm tra chéo (US-3.2, 3.5), chạy ngầm so với người (US-3.11), hồ sơ đính kèm tự động (US-3.13).
- Con số ước lượng bỏ sót. Bản đầu chỉ thu mẫu.
- Tìm vòng tiền trên toàn bộ giao dịch (US-2.10, bước 5). Bản đầu chỉ kiểm giao dịch đã bị gắn cờ, nên vòng mà model bỏ sót thì vẫn sót.
- Kết luận rửa tiền tác động lại giao dịch kế tiếp (US-4.13, bước 7).

**Không làm:** tự đóng vụ việc, tự gửi báo cáo, tự khóa tài khoản, dùng dữ liệu khách hàng thật.

## 4. Thế nào là đạt

Các mức dưới đây là **đề xuất, chưa đo**.

| Câu hỏi | Đạt khi |
|---|---|
| Chạy được không? | Máy mới: một lệnh bật hệ thống, một lệnh gửi giao dịch thử, thấy vụ việc trong 60 giây |
| Dữ liệu đúng không? | Giờ, số tiền, điểm trong vụ việc khớp giao dịch gốc và kết quả chấm, ở mọi ca thử |
| Có mất dữ liệu không? | Tắt Kafka hoặc database giữa chừng rồi bật lại: đủ giao dịch và vụ việc, không trùng |
| Thiếu dữ liệu có bị giấu không? | Tắt kho feature: vụ việc ghi rõ là thiếu dữ liệu, không hiện như tài khoản sạch |
| Có bảo mật không? | Không có token thì bị từ chối; người lập tự duyệt thì bị từ chối |
| Giao diện dùng được không? | Xử lý xong một vụ từ hàng đợi tới đủ chữ ký, chỉ dùng bàn phím |
| AI có bịa không? | Mọi mã tài khoản, số tiền, ngày trong nháp đều truy được về bằng chứng, trên cả bộ đánh giá |
| Tắt AI thì sao? | Vẫn xử lý được trọn một vụ |
| Người dùng có tin AI quá không? | Cài bản nháp sai vào case thử, báo tỷ lệ phát hiện. Chưa đặt mức đạt vì chưa có người thử |
| AI có ích không? | So với mẫu điền sẵn theo [AGENT_IMPACT mục 8](AGENT_IMPACT.md#8-đo-tác-động). Không hơn thì giữ mẫu |

Chưa đặt chỉ tiêu cho độ chính xác của model: số cũ bị méo, phải đo lại ở bước 6 rồi mới đặt.

## 5. Ràng buộc và rủi ro

- **Dữ liệu là mô phỏng** (IBM HI-Medium). Kết quả không nói được gì về một ngân hàng thật.
- **LLM ngoài** chỉ nhận dữ liệu mô phỏng hoặc đã ẩn danh.
- **Máy 15 GB RAM** không chạy hết platform cùng lúc, phải chia nhóm: [TARGET_ARCHITECTURE mục 9](../architecture/TARGET_ARCHITECTURE.md#9-chạy-trên-máy-hiện-tại).
- **Chưa phỏng vấn người dùng thật.** Vấn đề ở mục 1 lấy từ tài liệu. Câu hỏi đã soạn sẵn: [PAIN_POINTS mục 8](PAIN_POINTS.md#8-câu-hỏi-phỏng-vấn).
- **Phạm vi dễ phình.** Thêm việc vào bản đầu thì phải bỏ ra một việc khác.

## 6. Còn phải chốt

| Câu hỏi | Chốt trước |
|---|---|
| Mỗi ngày hàng đợi có bao nhiêu khách (N), lấy mẫu dưới ngưỡng bao nhiêu (k) | Bước 3 |
| Dùng dịch vụ LLM nào, ngân sách bao nhiêu | Bước 4 |
| Ai chấm bộ đánh giá AI, vì hiện chỉ có chủ repo | Bước 4 |
