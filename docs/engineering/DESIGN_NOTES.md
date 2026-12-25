# Ghi chú thiết kế

Lý do phía sau các lựa chọn trong code. Comment trong code trỏ về đây bằng tên mục, nên giữ nguyên tiêu đề tiếng Anh.

> **Về các con số:** chúng được chép từ comment cũ và **chưa đo lại**. Tập test cũ có phần đuôi bị méo ([RESTRUCTURE_PLAN.md](../RESTRUCTURE_PLAN.md) mục 2), nên đừng dùng số độ chính xác ở đây để so model.

## Investigation agent

`services/case_manager/src/case_manager/agent.py`

**Quyết định.** Dùng một chuỗi bước cố định: gom bằng chứng, soạn, kiểm tra. Hỏng thì soạn lại một lần, hỏng nữa thì vụ việc mở mà không có bài viết. Bước soạn gồm ba lần gọi model nối tiếp:

| Vai | Nhận | Trả về |
|---|---|---|
| Tường thuật | Bằng chứng | `priority`, `summary`, `narrative` |
| Tuân thủ | Bằng chứng, bài tường thuật, dấu hiệu từ tài liệu | `typology`, `citations` |
| Khuyến nghị | Bằng chứng, bài tường thuật, loại hành vi | `recommended_action`, `reasoning` |

**Lý do.**
- Ba việc hỏng theo ba kiểu khác nhau. Tách ra thì biết khâu nào hỏng, và model nhỏ chỉ phải lo một việc mỗi lần.
- Model không được tự gọi công cụ. Mọi bằng chứng do code lấy sẵn, nhờ vậy mới kiểm được bài viết có bịa hay không.
- Bản nháp hỏng bị bỏ hẳn, không hiện kèm cảnh báo, vì người đang vội sẽ tin nó.

**Đánh đổi.** Mỗi lần soạn tốn khoảng gấp ba thời gian và token so với một lần gọi.

## Guardrails

`services/case_manager/src/case_manager/guardrails.py`

| Kiểm tra | Chặn gì |
|---|---|
| Bám bằng chứng | Mã tài khoản không có trong hồ sơ |
| Chèn lệnh | Văn bản tự do ra lệnh cho model |
| Cấu trúc | Thiếu trường, hoặc hành động không tồn tại |
| Thẩm quyền | Model tự điền kết luận hoặc trạng thái vụ việc |
| Trích dẫn | Tài liệu không được đưa cho model |

**Giới hạn.** Kiểm bám bằng chứng chỉ xét **mã tài khoản**. Số tiền, ngày tháng và nhận định trong bài chưa được kiểm. Bộ lọc chèn lệnh chỉ bắt các mẫu câu đã biết.

## Ring queries

`services/case_manager/src/case_manager/graph.py`

**Vòng tiền không được làm feature của model.** Vòng A→B→C→A chỉ tồn tại khi lần chuyển cuối xảy ra. Gắn nhãn "nằm trong vòng" cho lần chuyển đầu là dùng thông tin tương lai: điểm lúc train đẹp nhưng lúc chạy thật không tính được. Câu hỏi hợp lệ là: *giao dịch này có khép một vòng không*, vì mọi lần chuyển khác đều đã xảy ra.

**Vòng tiền là bằng chứng, không phải kết luận.** Đa số vòng là thương mại bình thường, nên kết quả được xếp theo tỷ lệ tiền quay về.

**Vì sao đi từng bước.** Tìm đường về từ người nhận tới người gửi, mỗi lần một bước, bỏ ngay các nhánh sai thời gian. Hai cách đã loại:

| Cách | Vấn đề |
|---|---|
| `shortestPath` kèm điều kiện thời gian | Theo ghi chép cũ, nó chọn đường ngắn nhất rồi mới lọc, nên trả "không có vòng" với một vòng 12 bước có thật. Một bước từng mất 26,7 giây |
| `[:PAID*1..11]` kèm điều kiện | Dựng mọi đường trước rồi mới lọc. Trung bình mỗi tài khoản có 15 lần chuyển đi, tức cỡ 15^11 đường |

**Số đo cũ, truy vấn `[:PAID*2..n]` trên một tài khoản:**

| Số bước | Thời gian |
|---:|---:|
| 9 | 1,79 giây |
| 10 | 2,32 giây |
| 11 | 6,09 giây |
| 12 | Quá giờ |

Vì vậy `MAX_HOPS = 10` cho truy vấn theo yêu cầu. Cách đi từng bước tìm được vòng 12 bước trong khoảng 152 ms.

**Số khác:** tam giác đúng thứ tự thời gian có tỷ lệ rửa tiền cao gấp 271 lần mức nền. LightGBM bắt được 56,4% giao dịch dạng CYCLE, thấp nhất trong tám loại.

## Ring scan

`pipelines/graph/scan_rings.py`, `pipelines/graph/evaluate_rings.py`, `services/case_manager/src/case_manager/rings.py`

**Vì sao.** `graph.py` chỉ hỏi "giao dịch này có khép vòng không" khi model đã gắn cờ. Vòng mà model bỏ sót thì không ai thấy. Bản quét đi từ **mọi** giao dịch.

**Cách làm.** Nạp 29,3 triệu giao dịch vào RAM, sắp theo tài khoản và thời gian, rồi đi theo từng đồng tiền: lần chuyển sau phải muộn hơn và số tiền quy đổi gần bằng lần trước (lệch tối đa khoảng 25%). Nạp khoảng 40 giây, quét khoảng 7 giây, đỉnh RAM khoảng 4 GB. Không cần Neo4j.

**Kết quả**, so đủ cả chuỗi tài khoản với 367 vòng có đáp án. Đáp án chỉ dùng để đo:

| Cảnh báo tối đa mỗi ngày | Tổng cảnh báo | Vòng có đáp án tìm được | Tỷ lệ cảnh báo trúng |
|---:|---:|---:|---:|
| 10 | 217 | 158 (43%) | 70,5% |
| **20** (mặc định) | 424 | 205 (56%) | 47,2% |
| 50 | 974 | 259 (71%) | 25,1% |
| 100 | 1.733 | 280 (76%) | 14,9% |
| Không giới hạn | 5.838 | 316 (86%) | 4,9% |

**Yếu ở vòng 2 bước.** Hai công ty trả qua trả lại trông y hệt vòng 2 bước, nên chúng bị xếp cuối: ở mức 20 mỗi ngày chỉ tìm được 13/104. Vòng từ 4 bước trở lên tìm được 179/230.

**Đọc số này cẩn thận.** HI-Medium là dữ liệu giả lập, giao dịch rửa tiền được cài theo mẫu gọn. Vòng ngoài đáp án bị tính là sai dù có thể đáng xem. Không suy ra tỷ lệ này cho ngân hàng thật. Điểm xếp hạng là quy tắc chọn tay, không phải xác suất.

**Giống chạy hằng đêm.** Xếp hạng đi theo ngày và không dùng thông tin của ngày sau, nên chạy lại lịch sử ra đúng kết quả của từng đêm.

## Account edges

`services/case_manager/src/case_manager/lakehouse.py`, `pipelines/spark/account_edges.py`, `pipelines/jobs/build_transfers.py`

**Quyết định.** Bảng `gold.account_edges` ghi mỗi giao dịch hai lần, mỗi đầu tài khoản một dòng, chia 256 nhóm theo tài khoản.

**Lý do.** Câu `src IN (...) OR dst IN (...)` trên `gold.transaction_features` không cho Iceberg bỏ qua file nào: mỗi bước phải đọc đủ 31,9 triệu dòng, khoảng 2,3 GB. Ghi hai lần thì chỉ cần lọc một cột `node`.

**Đánh đổi.** 63,8 triệu dòng thay vì 31,9 triệu.

## Retrieval

`memory.py`, `semantic.py`, `regulatory.py` trong `services/case_manager/src/case_manager/`

| Câu hỏi | Cách tìm |
|---|---|
| Tài khoản hoặc ngân hàng này từng xuất hiện chưa | SQL, vì câu trả lời là chính xác |
| Vụ nào giống vụ này | Vector, trên bằng chứng đã chuẩn hóa chứ không phải bài viết của model |
| Tài liệu nào mô tả hành vi này | Lọc đúng loại hành vi trước, rồi xếp hạng bằng vector |

Cả ba đều là phần thêm. Hỏng thì vụ việc vẫn mở với điểm, luật và vòng tiền.
