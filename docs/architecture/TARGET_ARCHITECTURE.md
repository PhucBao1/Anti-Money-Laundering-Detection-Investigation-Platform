# Kiến trúc đích và khoảng cách với ecommerce

> Ngày: 24/12/2026 · Trạng thái: đề xuất, chưa code
> Phạm vi: [PLATFORM_SCOPE](../product/PLATFORM_SCOPE.md) · Giao diện: [UI_UX](../ui/UI_UX.md) · Lỗi và cách dời: [RESTRUCTURE_PLAN](../RESTRUCTURE_PLAN.md) · Thứ tự: [ROADMAP](../product/ROADMAP.md)

## 1. Kết luận

- Giữ 5 service đang có. Thêm **2 service** (`party`, `agent`) và **2 app** frontend. Không tách mỗi module thành một service.
- Module chỉ khác nhau ở **bộ phát hiện**. Hàng đợi, case, duyệt, nhật ký dùng chung.
- Hai đường xử lý riêng: **tức thời** cho chuyển tiền, **theo ngày** cho AML.
- So với ecommerce, repo này mạnh hơn ở streaming, tính đúng thời điểm và gate model. Thiếu gần hết phần sản phẩm: giao diện, đăng nhập, tài liệu, SLO, mô hình đe dọa.

## 2. Sơ đồ

```mermaid
flowchart LR
  subgraph FE[Frontend]
    CON[console]
    BANK[bank-demo]
  end
  KC[Keycloak]
  subgraph RT[Đường tức thời]
    ING[ingestion_api] --> K[(Kafka)]
    SCORE[model_serving<br/>luật, model, chính sách]
    K --> FL[streaming_engine] --> FM[feature_materializer] --> RD[(Redis)]
    RD --> SCORE
  end
  subgraph BATCH[Đường theo ngày]
    K --> LAKE[(Iceberg)] --> JOBS[Spark, dbt, chấm theo khách]
  end
  subgraph CORE[Lõi chung]
    PARTY[party<br/>khách, rủi ro, sàng lọc]
    CASE[case_manager<br/>tín hiệu, case, duyệt, báo cáo]
    AG[agent<br/>chỉ đọc]
    GW[LLM gateway]
  end
  BANK --> SCORE
  SCORE -- tín hiệu --> CASE
  JOBS -- tín hiệu --> CASE
  PARTY -- tín hiệu --> CASE
  CON --> CASE & PARTY
  CASE --> AG --> GW
  AG -- đọc --> CASE & PARTY
  CON -.đăng nhập.-> KC
```

## 3. Service

| Service | Trạng thái | Giữ dữ liệu gì | Việc |
|---|---|---|---|
| `ingestion_api` | Có | Không | Nhận giao dịch, kiểm hợp đồng dữ liệu |
| `streaming_engine`, `feature_materializer` | Có | Redis, Iceberg | Feature tức thời |
| `model_serving` | Có, mở rộng | Phiên bản luật và model | Chấm điểm; chính sách cho đi, hỏi, giữ theo căn cứ luật |
| `case_manager` | Có, mở rộng | Tín hiệu, case, duyệt, báo cáo, nhật ký | Lõi vận hành |
| **`party`** | **Mới**, slice 5 | Khách, liên kết tài khoản, mức rủi ro, danh sách, kết quả sàng lọc | Biết khách |
| **`agent`** | **Tách ra** từ `case_manager`, slice 3 | Lần chạy, từng bước, chi phí | Điều tra, soạn nháp |

**Vì sao tách `agent`:** nó đọc nội dung không tin cậy và giữ khóa LLM. Tách ra thì nó không cầm mật khẩu database case và có thể tắt riêng mà điều tra viên vẫn làm việc được.

**Vì sao chưa tách những thứ khác:** luật, mule, lừa đảo đều chấm điểm giống nhau. Tách thêm chỉ tăng chi phí cho một người làm. Slice 1 chưa cần `party`; bảng ánh xạ tài khoản về khách nằm tạm ở `case_manager`.

## 4. Những quy tắc phải giữ

1. **Tín hiệu là hợp đồng duy nhất** giữa bộ phát hiện và lõi. Khuôn ở [PLATFORM_SCOPE mục 2.1](../product/PLATFORM_SCOPE.md#21-cách-cắm-một-module). Tín hiệu đến trùng chỉ xử lý một lần.
2. **Hai mốc giờ:** `occurred_at` là giờ giao dịch, `observed_at` là giờ hệ thống biết. Sửa luôn lỗi B2.
3. **Ghi case và phát sự kiện trong cùng một giao dịch database** (outbox), như ecommerce. Không để case đã đóng mà nhật ký không có.
4. **Nhật ký chỉ ghi thêm.** Lưu ai, việc gì, lúc nào, phiên bản luật, model, prompt, dữ liệu đã thấy.
5. **Mỗi service một database logic.** Agent chỉ đọc qua API với token hẹp.
6. **Hỏng thì vẫn an toàn:**

| Hỏng | Hệ thống làm gì |
|---|---|
| Model | Dùng luật; đánh dấu kết quả thiếu model |
| Redis | Chấm bằng luật không cần feature, ghi rõ thiếu dữ liệu |
| Agent hoặc LLM | Case vẫn mở được, người tự điều tra |
| Danh sách trừng phạt quá cũ | Báo động; không ghi "sạch" |
| Kafka | Outbox giữ lại, gửi sau |

7. **Chính sách nằm ngoài model.** Model trả điểm; chính sách có phiên bản quyết định làm gì với điểm đó.

## 5. Phân quyền

| Quyền | Điều tra (người lập) | Kiểm soát | Đại diện hợp pháp | Gian lận | KYC | Quản lý phát hiện | Kiểm toán | Agent |
|---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| Xem case AML | ✅ | ✅ | ✅ | ❌ | ❌ | ✅ | ✅ | Case được giao |
| Biết khách nào có STR | ✅ | ✅ | ✅ | ❌ | ❌ | ✅, vì chia việc AML | ✅ | ❌ |
| Gửi kết luận | ✅ | ❌ | ❌ | Vụ gian lận | Trùng tên | ❌ | ❌ | ❌ |
| Ký kiểm soát STR | ❌ | ✅, khác người lập | Được, nếu kiêm kiểm soát | ❌ | ❌ | ❌ | ❌ | ❌ |
| Ký gửi STR | ❌ | ❌ | ✅, sau kiểm soát | ❌ | ❌ | ❌ | ❌ | ❌ |
| Sửa luật nháp | ❌ | ❌ | ❌ | ❌ | ❌ | ✅ | ❌ | ❌ |
| Bật luật | ❌ | ❌ | ❌ | ❌ | ❌ | ✅, khác người sửa | ❌ | ❌ |
| Hỏi dữ liệu tổng hợp | ✅ | ❌ | ❌ | ❌ | ❌ | ✅ | ❌ | Chỉ A6 |
| Xem nhật ký | Case mình | ✅ | ✅ | Vụ mình | Hồ sơ mình | Luật, agent | ✅ | ❌ |

Người kiểm soát và người đại diện hợp pháp có thể là một người. Agent A8 (hỗ trợ lừa đảo) không được đọc case AML. Agent A9 (chấm chất lượng) chỉ đọc case đã đóng.

Agent dùng token riêng, gắn với một case và hết hạn cùng lần chạy.

## 6. Mục tiêu dịch vụ

Mục tiêu tự đặt cho bản demo, sẽ chỉnh sau lần đo đầu.

| Hành trình | Mục tiêu |
|---|---|
| Chấm một lần chuyển tiền | p99 dưới 150 ms |
| Hỏi khách rồi có quyết định | p95 dưới 10 giây sau khi trả lời |
| Mở một case | p95 dưới 1 giây |
| Hàng đợi ngày | Có trước 07:00, 95% số ngày |
| Case quá hạn luật mà không có cảnh báo | 0 |
| Tín hiệu bị mất | 0, đối soát hằng ngày |
| Agent gom bằng chứng | p95 dưới 60 giây, chạy trước khi người mở case |

## 7. Đe dọa cần test

| # | Đe dọa | Chặn bằng |
|---|---|---|
| T1 | Nội dung chuyển khoản ra lệnh cho agent | Dữ liệu tách khỏi chỉ dẫn; tool chỉ đọc; test tấn công |
| T2 | Lộ việc đã báo cáo STR | Quyền ở API, test câu chữ gửi khách |
| T3 | Người lập tự ký, hoặc ký sai thứ tự | Server so danh tính trong token và trạng thái báo cáo |
| T4 | Khách hoặc agent giả danh nhân viên | Danh tính chỉ lấy từ token |
| T5 | Sửa nhật ký | Tài khoản database chỉ có quyền thêm; chuỗi băm để phát hiện sửa |
| T6 | Dữ liệu cá nhân tới LLM ngoài | Thay bằng mã trước khi gọi, test quét |
| T7 | Dò ngưỡng qua câu hỏi chuyển tiền | Giới hạn số lần; không nói điểm hay ngưỡng |
| T8 | Nhãn bị đầu độc | Kết luận chưa duyệt không vào huấn luyện |
| T9 | File model bị tráo | Kiểm checksum khi nạp; bỏ pickle ở lần train sau |

## 8. Khoảng cách với ecommerce

Đã đọc bộ tài liệu và khung code của `ecommerce-mlops-platform`, không chỉ README. Repo đó hiện ở nhánh `slice-1/reco-new-items`.

### 8.1 Khác nhau ở bài toán

| | ecommerce | Platform này |
|---|---|---|
| Người dùng chính | Khách mua hàng | Nhân viên điều tra |
| Đo thành công | Click, đơn hàng, A/B | Bắt đúng trong ngân sách, đúng hạn, bỏ sót |
| Agent | Hành động thay khách, theo mức ủy quyền | **Chỉ đọc** và soạn nháp |
| Khó nhất | Giữ kho và tiền nhất quán khi thanh toán | Nhãn hiếm, trễ và lệch; phải truy vết được |
| Thử nghiệm | A/B trên khách | Chạy ngầm và chạy lại dữ liệu cũ. Không A/B việc phát hiện tội phạm |

### 8.2 Thiếu gì và lấy gì

| Hạng mục | ecommerce có | Ở đây | Lấy về | Khi nào |
|---|---|---|---|:---:|
| Frontend | 3 app, 6 gói dùng chung, Playwright | Không có | Khung, đăng nhập, sinh client, CI | Slice 1 |
| Đăng nhập | Keycloak, role, 403 | API key; case API không có gì | Lấy gần nguyên | Slice 1 |
| Chuẩn API | Lỗi thống nhất, phân trang, chống gửi trùng | Mỗi service một kiểu | Lấy nguyên | Slice 0 |
| Chuẩn sự kiện | Envelope, tương thích ngược, DLQ, outbox | Có Avro và DLQ; thiếu envelope, outbox | Lấy, bỏ trường của bán hàng | Slice 0, 1 |
| Gói dùng chung | Auth, DB, Kafka, log, lỗi, trace | Rải rác trong `libs` | Theo mẫu `ecom_common` | Dời repo |
| LLM gateway | LiteLLM, ngân sách theo khóa | Gọi thẳng trong service | Lấy | Slice 3 |
| Đánh giá agent | Theo trạng thái cuối, chạy k lần, có ca "không làm gì" | 4 case | Lấy cách chấm, viết ca mới | Slice 3 |
| Threat model | 2 bản, mỗi mục có test | Không | Lấy mẫu, dùng mục 7 | Slice 1, 3 |
| SLO, runbook, checklist phát hành | Có | Không | Lấy mẫu, bản ngắn | Slice 1 |
| Biên bản chốt slice | Ghi cả tiêu chí **không đạt** | Không | **Rất nên chép** | Mỗi slice |
| ADR | 18 | 0 | Viết khi có quyết định thật | Từ slice 0 |
| PRD, PRFAQ | 6 và 3 | Không | Một PRD cho mỗi slice, viết ngay trước khi làm; bỏ PRFAQ | Mỗi slice |
| Chi phí | Có ngân sách | Không | Bản ngắn cho LLM và GPU | Slice 3 |
| Hỏi dữ liệu | Có thiết kế | Không | Lấy: DB bản sao chỉ đọc, giới hạn bảng | Slice 6 |
| Tìm kiếm, giỏ, kho, thanh toán, A/B | Có | Không | **Không lấy** | |

### 8.3 Ở đây có, đừng làm hỏng

- Feature giống nhau giữa Flink và Spark, có test so khớp.
- Tính đúng thời điểm, không nhìn trước tương lai.
- Chọn model theo ngân sách alert.
- Agent đã kiểm trích dẫn và chặn vượt quyền.

### 8.4 Đừng chép chỗ yếu của họ

- Còn import chéo giữa các gói, chưa có công cụ chặn.
- Hai app `seller` và `ops` mới là khung. Ở đây chỉ tạo app khi có màn hình dùng thật.
- Bộ tài liệu rất lớn trước khi có code. Ở đây viết tài liệu theo slice.
- Máy 15 GB đã làm một lần đo của họ không đạt SLO vì thiếu RAM. Vì vậy phải chia nhóm chạy như mục 9.

## 9. Chạy trên máy hiện tại

Máy có 15 GB RAM và lúc kiểm chỉ còn khoảng 2 GB trống, với 27 container đang chạy. **Không chạy cả platform cùng lúc.**

| Nhóm compose | Gồm | Dùng khi |
|---|---|---|
| `console` | Postgres, Keycloak, `case_manager`, app | Làm giao diện, với dữ liệu mẫu |
| `realtime` | Kafka, Flink, Redis, `model_serving` | Làm luồng chuyển tiền |
| `batch` | MinIO, Spark, dbt | Chấm theo ngày |
| `agent` | `agent`, LLM gateway | Làm trợ lý, gọi API ngoài với dữ liệu đã ẩn |
| `observe` | Prometheus, Grafana, Jaeger | Khi đo |

Demo đầy đủ: chạy `batch` trước để sinh tín hiệu, rồi tắt và bật `console` cùng `agent`.

## 10. Thư mục thêm vào

Bổ sung cho [RESTRUCTURE_PLAN mục 9](../RESTRUCTURE_PLAN.md#9-cấu-trúc-đích):

```text
frontend/                    # apps/console, apps/bank-demo, packages, e2e
services/party/  services/agent/
libs/aml_core → libs/fincrime_core/   # tên mới vì không chỉ AML
ml/aml/  ml/mule/  ml/scam/  ml/screening/
configs/rules/  configs/typologies/  configs/policies/
data_sim/                    # bộ mô phỏng nối các module
```

Luật import thêm: các thư mục trong `ml/` **không import nhau**; phần chung đưa xuống `fincrime_core`.

## 11. Quyết định cần ghi thành ADR

| # | Quyết định | Đề xuất |
|---|---|---|
| 1 | Module cắm vào bằng gì | Khuôn tín hiệu chung |
| 2 | Có tách service theo module không | Không |
| 3 | Đơn vị case | Khách hàng |
| 4 | Agent có quyền gì | Chỉ đọc, chạy riêng |
| 5 | Model có được chặn giao dịch không | Không; chỉ hỏi khách hoặc tạo alert |
| 6 | Frontend | Hai app, dùng lại khung ecommerce |
| 7 | Vẽ đồ thị | Trục cố định, SVG |
