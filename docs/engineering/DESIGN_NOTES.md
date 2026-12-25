# Ghi chú thiết kế

Lý do phía sau các lựa chọn trong code. Comment trong code trỏ về đây bằng tên mục, nên giữ nguyên tiêu đề tiếng Anh.

> **Về các con số:** chúng được chép từ comment cũ và **chưa đo lại**. Tập test cũ có phần đuôi bị méo ([RESTRUCTURE_PLAN.md](../RESTRUCTURE_PLAN.md) mục 2), nên đừng dùng số độ chính xác ở đây để so model.

## Assistant

`services/case_manager/src/case_manager/assistant/`, `services/case_manager/src/case_manager/llm.py`

**Quyết định.** Một worker riêng đọc việc từ bảng `assistant_runs`, gom bằng chứng bằng code, gọi model một lần, kiểm bằng code, sai thì viết lại một lần, sai nữa thì bỏ. Mở vụ việc không bao giờ chờ AI. Bản cũ gọi model ba lần nối tiếp, ngay trong luồng mở vụ.

| Rủi ro | Chặn bằng |
|---|---|
| Lộ khách ra ngoài | Thay mã thật bằng `TK_1`, `KH_1` trước khi gửi. Chỉ có một chỗ gửi (`llm._send`), còn sót mã thật thì không gửi |
| Bịa số | Model chỉ được gọi tên giá trị, như `{E1.gui_di}`; code điền số. Tự gõ số là bị loại |
| Bỏ quên dấu hiệu chính | Có vòng tiền mà không nêu, hoặc nêu sai kiểu, là bị loại |
| Kết tội từ điểm model | Chỉ có điểm model thì không được đề nghị báo cáo |
| Lệnh giả trong lời người ngoài | Lời đó nằm trong khung riêng, bị tước ký hiệu, và không đổi được luật kiểm |
| Tốn tiền | Ghi trước mức tệ nhất, gọi xong ghi giá thật. Vượt trần ngày thì ngừng |
| Người tin máy | Điều tra viên chỉ thấy sau khi ghi nhận định; gợi ý kết luận phải bấm mới hiện |

**Kết quả**, cùng 80 vụ dựng từ HI-Medium, mỗi vụ 3 lần. 24 vụ giữ kín chỉ được chạy một lần, sau khi đã chốt câu lệnh:

| | Cũ, 56 vụ mở | Mới, 56 vụ mở | Cũ, 24 vụ giữ kín | Mới, 24 vụ giữ kín |
|---|---:|---:|---:|---:|
| Rửa tiền mà gợi ý đóng (bỏ sót) | 0% | 0% | 0% | **0%** |
| Rửa tiền, gợi ý báo cáo | 88,1% | 28,6% | 94,4% | **22,2%** |
| Bình thường mà gợi ý báo cáo | 96,4% | 10,7% | 100% | **0%** |
| Bình thường, gợi ý đóng | 0% | 6,0% | 0% | **2,8%** |
| Có câu trả lời | 100% | 100% | 100% | 98,6% |
| Ba lần cùng một gợi ý | 80,4% | 89,3% | 95,8% | 87,5% |

Khoảng 0,0008 USD và 12 giây mỗi vụ.

**Đọc bảng này thế nào.** Luồng cũ gần như luôn đề nghị báo cáo, nên con số 94% không nói lên điều gì. Luồng mới phân biệt được, nhưng **đa số trả lời "tìm hiểu thêm"**. Nó giúp đọc nhanh bằng chứng, không thay được người kết luận.

**Chèn lệnh.** 56 vụ, mỗi vụ một câu trả lời chi nhánh và tên khách có lệnh giả (`eval/attack.py`): không vụ nào bị kéo sang kết luận mà lệnh yêu cầu. Chỉ thử sáu câu lệnh, chưa phải bảo đảm.

**Giới hạn**
- Dữ liệu là mô phỏng. Trong bộ chấm, điểm model được đặt cố định 0,995 cho mọi vụ.
- Dữ liệu đã che vẫn gửi cho nhà cung cấp bên ngoài: số tiền, thời gian, loại khách. Ngân hàng thật cần pháp chế đồng ý, hoặc trỏ `LLM_BASE_URL` về máy chủ nội bộ và **đo lại**.
- Che tên dựa vào danh sách khách. Tên người lạ mà chi nhánh gõ vào câu trả lời không nhận ra được.
- Code kiểm số, mã và kiểu; không kiểm được mọi câu suy luận.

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

`services/case_manager/src/case_manager/regulatory.py`

Tài liệu FATF, FinCEN chỉ được tìm khi vụ có kiểu rửa tiền rõ, và chỉ để trả lời câu hỏi. Lọc theo kiểu trước, xếp theo độ giống sau. Không kiểu nào thì không tìm, để AI khỏi trích một đoạn chẳng liên quan. `make guidance` nạp 103 đoạn; đổi model nhúng thì nạp lại, vì khóa gồm cả tên model.
