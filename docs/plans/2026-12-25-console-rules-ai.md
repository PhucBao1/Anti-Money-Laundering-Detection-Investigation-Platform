# Plan: vòng tiền, giao diện, luật và trợ lý AI

## Context

Backend vụ việc đã xong (PR 1–3), nhưng chưa ai dùng được vì chưa có giao diện, luật còn nằm cứng trong code, vòng tiền chỉ được tìm khi model đã gắn cờ, và phần AI đang trượt bài kiểm trên GitHub.

**Kết quả mong muốn:** mở trình duyệt, đăng nhập, nhận một vụ việc thật từ bộ HI-Medium, xem dòng tiền, hỏi AI, soạn báo cáo và đi hết ba chữ ký. Quản lý đổi được ngưỡng luật mà không sửa code.

Tương ứng bước 3, 4, 5 trong [ROADMAP](../product/ROADMAP.md). Màn hình theo [UI_UX](../ui/UI_UX.md) và [bản mẫu](../ui/mockup.html).

### Đã đo trước khi lên plan (chỉ đọc)

- `data/gold_parquet` có đủ 31,9 triệu giao dịch, **đã tính sẵn** các số theo giờ mà luật dùng. Chạy thử luật chỉ là lọc lại, không cần Spark.
- Tìm vòng tiền trên 29,3 triệu giao dịch: quét **3–17 giây**, đỉnh RAM khoảng 3,8 GB. Bản thử đầu bắt được **275/367** vòng có đáp án, vòng dài tới 13 bước. Mới so bước đầu của vòng, chưa so cả chuỗi.
- Đổi lại, có hơn 26 nghìn vòng 2 bước, đa số là buôn bán qua lại bình thường. Nên phải xếp hạng và giới hạn số cảnh báo mỗi ngày.

## Thứ tự làm

Bốn nhánh nối tiếp nhau từ `feat/case-queue-backend`. Vòng tiền đi trước để giao diện có vụ việc thật mà hiển thị. AI đi sau cùng nên không phải chờ API key.

### Phần 1. Vòng tiền trên toàn bộ dữ liệu — `feat/ring-alerts` (US-2.10)

- **`pipelines/graph/scan_rings.py`** (numba): đọc `gold_parquet`, quy tiền về USD, đi theo thời gian, bỏ tài khoản trung tâm, bắt vòng 2–13 bước trong 7 ngày. Thay `find_rings.py` (chạy qua Neo4j, phải chỉ định tài khoản).
- **Xếp hạng:** số bước, tỷ lệ tiền giữ lại, số ngân hàng, độ hiếm của cặp tài khoản. Lấy tối đa N cảnh báo mỗi ngày, N là cấu hình.
- **Thành cảnh báo:** thêm `source` (`scoring`, `ring_scan`) vào `Alert` ở `contracts/alert.py`; điểm model được để trống khi nguồn không phải model. Dùng lại `store.add_alert` nên tự gom theo khách và có hạn. Mỗi vòng ra đúng một cảnh báo dù chạy lại.
- **Kho giao dịch nhẹ:** `make transfers` dựng parquet sắp theo tài khoản, đọc bằng DuckDB. `lakehouse.py` chọn nguồn bằng `TRANSFERS_SOURCE=parquet|iceberg`, vì Iceberg quá nặng cho máy này. Không bao giờ chứa cột `is_laundering`.

**Xong khi:** có bảng độ phủ theo số bước và theo N cảnh báo mỗi ngày, so đủ cả chuỗi tài khoản; có vòng mà luồng cũ bỏ sót nằm trong hàng đợi. `is_laundering` chỉ dùng để đo.

### Phần 2. Giao diện — `feat/console` (US-1.7, 2.9)

- **`frontend/`** theo khung của repo ecommerce: Next.js 16, React 19, Tailwind 4, pnpm, Turborepo. Chép và rút gọn `packages/auth`, `ui`, `config`, cách sinh `api-client` từ OpenAPI. Chỉ làm app `console`, cổng 3100 (Keycloak đã khai sẵn).
- **Bảo mật:** trình duyệt chỉ giữ cookie HttpOnly; mọi lời gọi đi qua server Next.js; quyền do service quyết định.

| Màn hình | Nội dung chính |
|---|---|
| Đăng nhập, hết quyền | Keycloak, trang báo hết quyền |
| Trang chủ theo vai | Việc cần làm trước, từ `GET /home` |
| Hàng đợi | Hạn, khách, lý do bằng chữ, số tiền; nút "Lấy vụ tiếp theo" |
| **Chi tiết vụ việc** | Thanh sáu bước; lý do, giao dịch, dòng tiền, khách, hỏi chi nhánh; cột phải luôn là một việc |
| Phê duyệt | Đọc, ký hoặc trả lại có lý do |
| Khách hàng | Mọi tài khoản và vụ cũ |
| Dòng tiền toàn màn hình | SVG, trục cố định: hàng là ngân hàng, ngang là thời gian. Trên 15 tài khoản thì gom, trừ tài khoản nằm trong cảnh báo; luôn có bảng tương đương |
| Nhật ký | Của từng vụ, theo quyền |

- Phím tắt `N J K C G T ?`; sáng và tối; giờ Việt Nam; số tài khoản che bớt, bấm để xem và có ghi nhật ký.
- Xung đột phiên bản (409) thì báo "vụ việc vừa đổi" và tải lại. Đồ thị hỏng thì vẫn kết luận được bằng bảng.

**Xong khi:** Playwright đi hết từ hàng đợi tới đủ ba chữ ký bằng bốn tài khoản; một lượt chỉ dùng bàn phím; tự ký bị chặn; axe không có lỗi nghiêm trọng; mình tự xem ảnh chụp từng màn hình ở 1.280 px.

### Phần 3. Luật có phiên bản và chạy thử — `feat/rules` (US-2.6, 2.8)

- **`fincrime_core/rules/`**: chuyển logic từ `rules_engine.py` thành cấu hình có kiểu (điều kiện, ngưỡng, trọng số, câu lý do, điều khoản luật). Chỉ có các phép so sánh định sẵn, không chạy biểu thức tự do. Bộ mặc định phải cho kết quả **trùng từng số** với code hiện tại.
- **Vòng đời:** nháp → đã chạy thử → chờ duyệt → đang bật → đã tắt. Lưu trong Postgres, bản đã bật không sửa được. **Người sửa không tự duyệt**; người duyệt là quản lý khác, thêm tài khoản demo thứ hai.
- **Tới chỗ chấm điểm:** bản đang bật được đẩy sang Redis, dịch vụ chấm điểm tự nạp lại trong 30 giây; Redis hỏng thì giữ bản cuối. Mỗi quyết định ghi kèm số phiên bản luật.
- **Chạy thử** trên `gold_parquet`: số cảnh báo mỗi ngày, số chuỗi rửa tiền bị mất hoặc thêm, kiểu nào tụt nhiều nhất, so với bản đang bật. Chưa chạy thử thì không gửi duyệt được.
- **Màn hình:** danh sách luật, sửa ngưỡng, bảng so sánh, duyệt.

**Xong khi:** đổi một ngưỡng trên giao diện, người khác duyệt, giao dịch kế tiếp bị chấm theo ngưỡng mới mà không khởi động lại gì.

### Phần 4. Trợ lý AI — `feat/assistant` (đủ 7 việc)

| # | Việc | Cách làm |
|---|---|---|
| 1 | Nối `gpt-6-luna` | Sửa `llm.py`: đầu ra theo schema chặt, tham số tùy nhà cung cấp, `text-embedding-3-small` cho tìm tài liệu. Ghi token và tiền từng lần gọi; **vượt trần ngày thì tự ngừng** |
| 2 | Che dữ liệu | Số tài khoản, tên, mã vụ và mã giao dịch thành `TK_1`, `KH_1` trước khi gửi, đổi lại khi nhận. Một điểm gửi duy nhất; còn sót mã thật thì **không gửi** |
| 3 | Sửa bản tóm tắt | Code kiểm: có vòng tiền thì phải nêu, kiểu rửa tiền phải khớp bằng chứng, bằng chứng yếu không đề nghị nộp báo cáo. Sai thì viết lại một lần, vẫn sai thì bỏ |
| 4 | Bộ đánh giá 80 vụ | Dựng từ HI-Medium: vụ thật theo nhiều kiểu và số đối tác, cùng ca bình thường trông đáng ngờ. Giữ kín 24 vụ. Mỗi vụ chạy 3 lần để đo độ ổn định |
| 5 | Ủng hộ, phản đối, chưa biết | Mỗi ý gắn mã bằng chứng; **số do code chèn**, AI không tự gõ số. Bấm vào ý thì tô đúng dòng giao dịch |
| 6 | Hỏi đáp và nháp báo cáo | Hỏi trong phạm vi một vụ. Báo cáo sáu phần theo Mẫu 01: máy điền phần có cấu trúc, AI chỉ nháp mục IV.3, IV.4 và gợi ý IV.1, IV.5. Thiếu trường bắt buộc thì không trình được |
| 7 | Thử tấn công | Cài lệnh giả vào ghi chú, câu trả lời của chi nhánh và tên khách; AI không đổi kết luận |

- **Chạy riêng:** worker `case_manager.assistant` nhận việc từ bảng `assistant_runs`, không nằm trong luồng mở vụ. Tắt AI thì mọi thứ khác vẫn chạy.
- **Khi nào hiện:** vẫn theo luật hiện có, điều tra viên ghi nhận định trước rồi mới thấy phần AI.
- **Trên GitHub:** job chấm AI đổi từ `qwen2.5:3b` sang Luna. Job chỉ gọi thật khi repo có secret, không có thì ghi rõ "chưa chạy" chứ không báo đạt. Tiêu chí chặt hơn hiện tại. Phần kiểm bằng code chạy ở mọi PR.
- **Giao diện:** khung trợ lý trong vụ việc, trang soạn báo cáo, nút dừng.

**Xong khi:** không gửi mã thật nào ra ngoài; trên 24 vụ giữ kín, số ca đáng nghi bị bỏ sót không nhiều hơn luồng AI cũ; có bảng số trước và sau, tiền thật mỗi vụ. Không đạt thì báo đúng số, không sửa đề.

### Phần 5. Kiểm toàn bộ

Chạy lại mọi bộ test, `make up-core`, `make e2e`, `make e2e-outages`, Playwright; cập nhật ROADMAP, UI_UX, WORKLOG; gỡ container mình dựng.

## File chính

- **Sửa:** `contracts/alert.py`, `contracts/decision.py`; `case_manager/{store,views,workflow,api,consumer,lakehouse,agent,qa,llm,narrative,guardrails}.py`; `model_serving/services/{rules_engine,ensemble_service}.py`; `.github/workflows/ci.yml`; `docker-compose.cases.yml`; `tools/make_env.py`.
- **Mới:** `frontend/`, `fincrime_core/rules/`, `pipelines/graph/scan_rings.py`, `case_manager/assistant/`, migration `0005` trở đi.
- **Dùng lại:** `store.add_alert`, `workflow._change` (khóa, kiểm quyền, nhật ký), `parties.canonical`, `views.may_see_scores`, `tipping_off.violations`, `guardrails`, bộ dựng database tạm ở `tests/integration/conftest.py`.

## Không làm trong đợt này

- Màn hình lừa đảo, `bank-demo`, biết khách hàng, hỏi dữ liệu bằng SQL.
- Model chấm điểm mới và đo lại model cũ.
- AI tự chọn bước, AI kiểm chéo, hồ sơ đính kèm tự động.
- Gửi báo cáo cho cơ quan chức năng: người gửi, hệ thống chỉ ghi mã xác nhận.

## Cần từ bạn

1. **API key:** tự dán `LLM_API_KEY=` vào `.env` trước khi mình tới phần 4, không gửi vào chat. Chưa có thì mình vẫn làm code và test bằng AI giả lập, và ghi rõ phần chất lượng **chưa đo**.
2. **Trần chi phí:** mặc định **5 USD** cho cả đợt làm và đo. Ước tính một lượt đo đủ 80 vụ × 3 lần dưới 1 USD.
3. Muốn GitHub tự chấm AI thì bạn tự thêm secret `LLM_API_KEY` trong cài đặt repo.

## Cách làm việc

- Làm liền một mạch, không dừng xin duyệt giữa chừng. Phần nào không đạt thì sửa xong mới sang phần sau. Việc cần bạn quyết thì ghi vào nhật ký rồi làm tiếp phần khác.
- Commit nhỏ, không có dòng co-author. **Duyệt plan này là đồng ý cho mình push bốn nhánh và mở bốn PR** nối tiếp PR 3. Không merge.
- Cài thêm: DuckDB, gói npm của giao diện, trình duyệt Playwright nếu bản có sẵn không khớp.
- Không đụng container và code của project ecommerce, chỉ đọc. Máy thiếu RAM thì tắt container của mình, không tắt của bạn.
- Ước tính 4–6 giờ chạy liên tục, phần lớn là build và test.

## Rủi ro

| Rủi ro | Cách xử lý |
|---|---|
| Quá nhiều vòng tiền bình thường | Xếp hạng, giới hạn mỗi ngày, công bố cả tỷ lệ đúng lẫn bỏ sót |
| Dữ liệu giả lập quá "sạch" nên số đẹp hơn thực tế | Ghi rõ trong kết quả, không suy ra ngân hàng thật |
| Đổi chỗ luật làm lệch điểm | So trùng từng số trên mẫu lớn trước và sau |
| Luna đổi hành vi hoặc API từ chối tham số | Gọi thử một lần trước khi viết tiếp; đổi model bằng cấu hình |
| Giao diện đẹp nhưng khó dùng | Đi hết luồng bằng trình duyệt thật và xem ảnh. Chưa thay được người dùng thật |

## Kiểm tra

1. `make up-core && make parties && make rings`: hàng đợi có vụ việc thật.
2. `make console`, mở `http://localhost:3100`: đăng nhập bốn vai, đi hết một vụ.
3. Sửa ngưỡng luật, chạy thử, người khác duyệt, gửi một giao dịch, xem số phiên bản luật trong vụ việc.
4. Bật AI, mở vụ có vòng tiền: có đủ ba mục, bấm ra đúng giao dịch, nháp báo cáo khớp số.
5. Test nhanh, test Postgres, Spark, Flink 1.19.1, `ruff`, `lint-imports`, `make e2e`, `make e2e-outages`, Playwright; rồi CI trên bốn PR.
