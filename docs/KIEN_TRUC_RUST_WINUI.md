# KT-0 · Kiến trúc Rust và WinUI 3 cho phòng khám

Mốc kiểm kê `f87db9981cc83b262588daa083e641ffe1d4d524` (12/12/2026). **HIỆN CÓ** là kết quả đọc mã, tài liệu hoặc kiểm đếm như ghi tại từng mục. **ĐỀ XUẤT** là thiết kế chưa triển khai. **RỦI RO** gồm các tình huống cần thử, không hàm ý lỗi đã xảy ra. Các số hiệu dòng đều theo mốc trên.

## 1. Quyết định đã chốt

- Đích bản mới: máy chủ và máy trạm Windows 11 (chủ đầu tư chốt 12/12/2026).
- Máy trạm: ứng dụng WinUI 3 viết bằng C#, gọi máy chủ qua HTTPS/JSON trong LAN. KHÔNG nhúng Rust vào máy trạm, KHÔNG COM/FFI ở máy trạm. Máy trạm không giữ dữ liệu nghiệp vụ, không truy cập CSDL trực tiếp.
- Máy chủ: lõi nghiệp vụ + API bằng Rust, thay Python DẦN DẦN theo từng nhóm endpoint; Python vẫn là đường chính cho tới khi nhóm tương ứng đạt đối chiếu. PostgreSQL giữ nguyên là nguồn dữ liệu duy nhất.
- Giao diện web hiện có GIỮ chạy song song trong suốt thời gian chuyển (đường lùi), chỉ bỏ khi chủ đầu tư duyệt.
- Tiền/quyết toán/kho chuyển CUỐI CÙNG, cần chủ đầu tư duyệt riêng. Không viết lại toàn bộ một lần.

**HIỆN CÓ.** Máy trạm mở web sau khi cài chứng chỉ (`docs/CAI_DAT_TUNG_BUOC.md:96–111`). CI còn kiểm Chrome 109 (`.github/workflows/clinic-tests.yml:121–153`). LAN yêu cầu PostgreSQL và HTTPS (`app/config.py:17–32`). Python phục vụ FastAPI (`app/main.py:148`), đã có đối chiếu hàm Rust và trả kết quả Python ở chế độ shadow (`app/rust_core.py:56–75,120–130`). Đây chưa phải máy chủ HTTP Rust.

**ĐỀ XUẤT triển khai quyết định.** Toàn bộ máy trạm chuyển Windows 11 chạy WinUI 3 theo quyết định của Tuấn ngày 12/12/2026. Phạm vi này thay Windows 7 + Chrome 109 cho bản mới. Giữ web làm đường lùi trong lúc chuyển. Cả hai giao diện gọi cùng địa chỉ HTTPS và cùng nghiệp vụ trên máy chủ. Mỗi module khép kín chỉ có một hệ thống được quyền ghi tại mỗi thời điểm.

**RỦI RO.** Chuyển giao diện không đồng nghĩa chuyển quyền ghi. Nếu hai dịch vụ cùng nhận lệnh, một lần bấm có thể thành hai giao dịch. Cấm gọi hai lần thu tiền, xuất kho hoặc cấp thuốc để đối chiếu, kể cả khi dự định hủy lần thứ hai.

## 2. Bản đồ API LAN

**HIỆN CÓ.** Đếm theo cặp phương thức và mẫu đường dẫn, mỗi tham số động tính một lần. Đối chiếu bảng với `app.openapi()` tạo trong bộ nhớ theo cấu hình LAN, bỏ khởi tạo CSDL khi kiểm kê, không gửi yêu cầu nghiệp vụ. Có **247** thao tác, gồm 122 GET, 86 POST, 36 PUT, 1 PATCH và 2 DELETE. Đã tính router biểu mẫu (`app/main.py:899–900`, `app/forms_api.py:152`) và báo cáo đăng ký động (`app/s2e_reports.py:504–542`).

Ngoài 247 thao tác, GET/HEAD `/` trả HTML và GET/HEAD `/assets/{path}` phục vụ tệp tĩnh, đều mở trong mạng được phép, không ghi nghiệp vụ, không có cờ, nhóm Đ (`app/main.py:156,207–208`). Chỉ ở demo, FastAPI mở GET/HEAD cho `/api/openapi.json` (JSON), `/api/docs`, `/docs/oauth2-redirect` và `/redoc` (HTML), không ghi và không yêu cầu phiên (`app/main.py:148`). Không có API LAN trả trang HTML in. **13** thao tác sinh bản in PDF, gồm 4 chỉ PDF, 7 PDF hoặc Word DOCX, 2 PDF hoặc XLSX. Không tính tải tệp có sẵn, ảnh chữ ký hoặc 10 tuyến chỉ XLSX vào số bản in.

**ĐỀ XUẤT phân nhóm.** Cột cờ và nhóm là đánh giá để xếp lịch, không phải thuộc tính OpenAPI. Đánh dấu theo nghiệp vụ liên quan, kể cả kiểm điều kiện, danh mục nguồn, số đếm, báo cáo và nhánh tùy vai trò. T = tiền, giá, công nợ hoặc quyết toán, K = kho/cấp phát, D = dị ứng hoặc nguồn đối chiếu đơn thuốc, H = KSK. Dấu – nghĩa là không gắn bốn cờ này. Ví dụ, audit có thể trả chi tiết từ cả bốn miền (`app/main.py:891–896`), còn đánh dấu vắng chịu chốt quyết toán và liên quan số tiền theo đoàn (`app/ksk_k3a.py:124–139`, `app/ksk_billing.py:47–59`). Một tuyến có nhiều cờ chỉ tính một lần vào nhóm cao nhất.

| Thứ tự | Nhóm | Số | Cách dùng |
|---|---|---:|---|
| 1 | Đ | 51 | Chỉ đọc không tiền và không có cờ đặc biệt |
| 2 | G | 51 | Ghi không tiền và không có cờ đặc biệt |
| 3 | S | 62 | Kho, dị ứng hoặc KSK chưa gắn T. Chỉ khảo sát kho ở đây, chuyển kho cuối cùng |
| 4 | T | 83 | Có cờ tiền, kể cả khi chỉ đọc hoặc đi cùng cờ khác |

**RỦI RO khi dùng bảng.** “Ghi” tính thay đổi nghiệp vụ, tệp, cấu hình, tài khoản hoặc tạo/hủy phiên. GET có thể gia hạn phiên hoặc ghi audit, kể cả xuất phiếu (`app/auth.py:137–155`, `app/main.py:175–193`, `app/forms_api.py:84–86`). Không phát lại toàn bộ yêu cầu vào máy chủ shadow. POST xem trước Excel và in đoàn không lưu nghiệp vụ (`app/price_import.py:204–210`, `app/ksk_import.py:227–233`, `app/ksk_k3a.py:165–172`). POST mở Mẫu 03 có thể tạo hồ sơ (`app/ksk_mau03.py:361–367`). Nhóm Đ vẫn có thể chứa thông tin sức khỏe nhạy cảm.

**Đọc cột quyền.** Mở = chưa cần phiên, Phiên = đã xác thực, Chủ = chính tài khoản đó. A admin, Q manager, L reception, B doctor, N nurse, X technician, T cashier, P pharmacy, O stock_owner, H ksk, CR controlled_reviewer, CP controlled_pharmacy. Dấu / là một trong các vai trò, + là đồng thời. T trong cột quyền là thu ngân. Đường dẫn nguồn tương đối dưới `app/`.

- Bảng ghi cửa kiểm quyền của tuyến. Vẫn kiểm phân công, trường được trả và trạng thái đối tượng. Bác sĩ phụ trách, điều dưỡng được giao, lễ tân không xem công nợ, đơn M6 chỉ cho L/P xem khi đã khóa, chữ ký thuộc người lập/duyệt (`main.py:219–235,435–450`, `workflows_v050.py:96–113`, `m6.py:407–419`, `document_signatures.py:123–135`). KSK kiểm đoàn, người khám, người kết luận và phần được ký (`ksk.py:17,359–363`, `ksk_mau03.py:83–96,399–415,444–451`). Xét nghiệm và ảnh có điều kiện riêng (`m5.py:236–248,385–393,502–508`, `imaging.py:55–68`).
- Kho kiểm thêm A/O cho giá vốn, nhập có giá và mức tồn. Thuốc kiểm soát có thể cần controlled_prescriber khi kê, CP khi cấp, CR khi duyệt, tách người duyệt độc lập (`stock.py:24–25,307–308,353–355`, `catalog.py:68–70`, `main.py:682–716`, `domain.py:84–92`). Báo cáo động kiểm Q/A tại `s2e_reports.py:508–516`.
- ¹ Theo loại phiếu, `/api/print` cần L/A cho intake, T/Q cho receipt, B cho phần còn lại. `/api/forms` cần L/A cho intake, B cho visit/order/followup, B/P cho rx, B/X cho kết quả. Biểu mẫu theo lượt cần L/A cho reception, B cho clinical/followup. Theo chỉ định cần B phụ trách cho order, B/X cho result (`main.py:1002–1041,1114–1148`, `forms_api.py:68–104`).

### Kiểm kê từng thao tác

| HTTP | Đường dẫn | Quyền | Ghi | Cờ | Nhóm | Trả về khi thành công | Tệp:dòng |
|---|---|---|---|---|---|---|---|
| GET | `/api/health` | Mở | Không | – | Đ | JSON | main.py:210 |
| POST | `/api/login` | Mở | Có | – | G | JSON | auth.py:39 |
| GET | `/api/me` | Phiên | Không | – | Đ | JSON | auth.py:159 |
| POST | `/api/logout` | Phiên | Có | – | G | JSON | auth.py:163 |
| GET | `/api/staff` | A/Q/L/B | Không | – | Đ | JSON | main.py:240 |
| POST | `/api/patients` | L/A | Có | – | G | JSON | main.py:286 |
| GET | `/api/patients` | L/B/N/A | Không | D | S | JSON | main.py:303 |
| GET | `/api/patients/{patient_id}` | L/B/N/A | Không | D | S | JSON | main.py:325 |
| POST | `/api/appointments` | L/A | Có | – | G | JSON | main.py:359 |
| GET | `/api/appointments` | L/B/A | Không | – | Đ | JSON | main.py:371 |
| POST | `/api/visits` | L/A | Có | T | T | JSON | main.py:390 |
| GET | `/api/services` | L/A/Q | Không | T | T | JSON | main.py:410 |
| GET | `/api/visits` | L/B/N/X/T/P/Q/A | Không | D | S | JSON | main.py:415 |
| GET | `/api/visits/{visit_id}` | B/N/L/T/A | Không | D | S | JSON | main.py:435 |
| PUT | `/api/visits/{visit_id}/clinical` | B | Có | – | G | JSON | main.py:467 |
| POST | `/api/orders` | B/N | Có | T | T | JSON | main.py:489 |
| GET | `/api/orders` | B/N/X | Không | T | T | JSON | main.py:534 |
| PUT | `/api/orders/{order_id}/result` | X | Có | – | G | JSON | main.py:560 |
| POST | `/api/orders/{order_id}/approve` | B | Có | – | G | JSON | main.py:577 |
| POST | `/api/orders/{order_id}/attachment` | X | Có | – | G | JSON | main.py:599 |
| GET | `/api/orders/{order_id}/attachment` | B/X | Không | – | Đ | Tệp | main.py:651 |
| POST | `/api/prescriptions` | B | Có | KD | S | JSON | main.py:682 |
| GET | `/api/prescriptions` | B/P | Không | KD | S | JSON | main.py:717 |
| GET | `/api/dues` | T/Q | Không | T | T | JSON | main.py:773 |
| POST | `/api/payments` | T | Có | T | T | JSON | main.py:800 |
| GET | `/api/stock` | P/Q/A/O | Không | TK | T | JSON | stock.py:310 |
| GET | `/api/medicines` | P/Q/A/O | Không | K | S | JSON | stock.py:316 |
| PUT | `/api/medicines/{mid}/min-stock` | P/Q/A/O | Có | K | S | JSON | stock.py:322 |
| PUT | `/api/stock/lots/{lid}/cost` | P/Q/A/O | Có | TK | T | JSON | stock.py:331 |
| POST | `/api/stock/receipts` | P/Q/A/O | Có | TK | T | JSON | stock.py:346 |
| POST | `/api/stock/issues` | P/Q/A/O | Có | TK | T | JSON | stock.py:393 |
| GET | `/api/stock/summary` | P/Q/A/O | Không | TK | T | JSON | stock.py:436 |
| GET | `/api/stock/documents/{kind}` | P/Q/A/O | Không | TK | T | JSON | stock.py:451 |
| GET | `/api/stock/documents/{kind}/{document_id}` | P/Q/A/O | Không | TK | T | JSON | stock.py:458 |
| GET | `/api/stock/documents/{kind}/{document_id}/print` | P/Q/A/O | Không | TK | T | PDF | stock.py:464 |
| GET | `/api/reports/stock` | P/Q/A/O | Không | TK | T | JSON | stock.py:474 |
| GET | `/api/stock/export.xlsx` | P/Q/A/O | Không | TK | T | XLSX | stock.py:481 |
| GET | `/api/reports/stock/export` | P/Q/A/O | Không | TK | T | PDF/XLSX | stock.py:491 |
| GET | `/api/reports/revenue` | Q/A | Không | TH | T | JSON | s2e_reports.py:520 |
| GET | `/api/reports/revenue/export` | Q/A | Không | TH | T | XLSX | s2e_reports.py:531 |
| GET | `/api/reports/visits` | Q/A | Không | – | Đ | JSON | s2e_reports.py:520 |
| GET | `/api/reports/visits/export` | Q/A | Không | – | Đ | XLSX | s2e_reports.py:531 |
| GET | `/api/reports/cashier` | Q/A | Không | TH | T | JSON | s2e_reports.py:520 |
| GET | `/api/reports/cashier/export` | Q/A | Không | TH | T | XLSX | s2e_reports.py:531 |
| GET | `/api/reports/corrections` | Q/A | Không | T | T | JSON | s2e_reports.py:520 |
| GET | `/api/reports/corrections/export` | Q/A | Không | T | T | XLSX | s2e_reports.py:531 |
| POST | `/api/visits/{visit_id}/settle` | T/A | Có | T | T | JSON | s2e_settlements.py:107 |
| POST | `/api/visits/{visit_id}/settlement-waiver` | A | Có | T | T | JSON | s2e_settlements.py:114 |
| POST | `/api/visits/{visit_id}/settlement-reopen` | A | Có | T | T | JSON | s2e_settlements.py:124 |
| GET | `/api/financial-settlements` | Q/A (đóng: A) | Không | T | T | JSON | s2e_settlements.py:142 |
| GET | `/api/overview` | Phiên | Không | TK | T | JSON | main.py:838 |
| GET | `/api/audit` | A | Không | TKDH | T | JSON | main.py:891 |
| GET | `/api/payments` | T/Q | Không | T | T | JSON | main.py:914 |
| POST | `/api/adjustments` | T | Có | T | T | JSON | main.py:931 |
| GET | `/api/adjustments` | T/Q | Không | T | T | JSON | main.py:955 |
| POST | `/api/adjustments/{adj_id}/review` | Q | Có | T | T | JSON | main.py:974 |
| GET | `/api/print/{kind}/{item_id}` | L/A hoặc B hoặc T/Q¹ | Không | T | T | PDF | main.py:1002 |
| GET | `/api/forms/{kind}/{object_id}` | L/A hoặc B hoặc B/P hoặc B/X¹ | Không | – | Đ | PDF/DOCX | main.py:1114 |
| GET | `/api/patient-catalog` | A/L/B | Không | – | Đ | JSON | patient_catalog.py:220 |
| POST | `/api/patient-catalog/import` | A | Có | – | G | JSON | patient_catalog.py:226 |
| PATCH | `/api/patients/{pid}/administrative` | L | Có | – | G | JSON | administrative.py:187 |
| PUT | `/api/patients/{pid}/administrative` | L | Có | – | G | JSON | administrative.py:191 |
| PUT | `/api/visits/{vid}/child-details` | B | Có | – | G | JSON | administrative.py:195 |
| GET | `/api/practitioners` | A | Không | – | Đ | JSON | practitioners.py:80 |
| PUT | `/api/practitioners/{uid}` | A | Có | – | G | JSON | practitioners.py:92 |
| GET | `/api/accounts` | A | Không | – | Đ | JSON | accounts.py:54 |
| POST | `/api/accounts` | A | Có | – | G | JSON | accounts.py:63 |
| PUT | `/api/accounts/{uid}` | A | Có | – | G | JSON | accounts.py:73 |
| POST | `/api/accounts/{uid}/password` | A | Có | – | G | JSON | accounts.py:114 |
| POST | `/api/password` | Phiên | Có | – | G | JSON | accounts.py:127 |
| GET | `/api/catalog` | A/Q/P | Không | TK | T | JSON | catalog.py:32 |
| POST | `/api/catalog/services` | A/Q | Có | T | T | JSON | catalog.py:38 |
| PUT | `/api/catalog/services/{sid}` | A/Q | Có | T | T | JSON | catalog.py:52 |
| POST | `/api/catalog/medicines` | A/Q/P | Có | K | S | JSON | catalog.py:66 |
| GET | `/api/catalog/services/import/template` | A/Q | Không | T | T | XLSX | price_import.py:199 |
| POST | `/api/catalog/services/import/preview` | A/Q | Không | T | T | JSON | price_import.py:267 |
| POST | `/api/catalog/services/import/confirm` | A/Q | Có | T | T | JSON | price_import.py:271 |
| GET | `/api/ksk` | H/Q/A | Không | H | S | JSON | ksk.py:365 |
| POST | `/api/ksk/companies` | H/Q/A | Có | H | S | JSON | ksk.py:377 |
| PUT | `/api/ksk/companies/{company_id}` | H/Q/A | Có | H | S | JSON | ksk.py:382 |
| POST | `/api/ksk/contracts` | H/Q/A | Có | TH | T | JSON | ksk.py:387 |
| GET | `/api/ksk/contracts/{contract_id}` | H/Q/A | Không | TH | T | JSON | ksk.py:392 |
| PUT | `/api/ksk/contracts/{contract_id}` | H/Q/A | Có | TH | T | JSON | ksk.py:397 |
| POST | `/api/ksk/contracts/{contract_id}/status` | H/Q/A | Có | TH | T | JSON | ksk.py:402 |
| POST | `/api/ksk/contracts/{contract_id}/packages` | H/Q/A | Có | TH | T | JSON | ksk.py:418 |
| PUT | `/api/ksk/contracts/{contract_id}/packages/{package_id}` | H/Q/A | Có | TH | T | JSON | ksk.py:423 |
| POST | `/api/ksk/contracts/{contract_id}/groups` | H/Q/A | Có | H | S | JSON | ksk.py:428 |
| PUT | `/api/ksk/contracts/{contract_id}/groups/{group_id}` | H/Q/A | Có | H | S | JSON | ksk.py:433 |
| GET | `/api/ksk/groups/{group_id}` | H/Q/A | Không | H | S | JSON | ksk.py:438 |
| POST | `/api/ksk/groups/{group_id}/members` | H/Q/A | Có | H | S | JSON | ksk.py:450 |
| DELETE | `/api/ksk/groups/{group_id}/members/{member_id}` | H/Q/A | Có | H | S | JSON | ksk.py:463 |
| POST | `/api/ksk/groups/{group_id}/admit` | H/Q/A | Có | TH | T | JSON | ksk.py:480 |
| GET | `/api/ksk/import/template` | H/Q/A | Không | H | S | XLSX | ksk_import.py:221 |
| POST | `/api/ksk/groups/{group_id}/import/preview` | H/Q/A | Không | H | S | JSON | ksk_import.py:263 |
| POST | `/api/ksk/groups/{group_id}/import/confirm` | H/Q/A | Có | H | S | JSON | ksk_import.py:267 |
| GET | `/api/ksk/mau-03/settings` | A | Không | H | S | JSON | ksk_mau03.py:278 |
| PUT | `/api/ksk/mau-03/settings` | A | Có | H | S | JSON | ksk_mau03.py:283 |
| GET | `/api/ksk/mau-03/groups` | H/Q/A/B | Không | H | S | JSON | ksk_mau03.py:292 |
| GET | `/api/ksk/mau-03/groups/{group_id}` | H/Q/A/B | Không | H | S | JSON | ksk_mau03.py:303 |
| PUT | `/api/ksk/mau-03/groups/{group_id}/assignment` | H/Q/A | Có | H | S | JSON | ksk_mau03.py:317 |
| POST | `/api/ksk/mau-03/groups/{group_id}/open` | H/Q/A/B | Có | H | S | JSON | ksk_mau03.py:337 |
| GET | `/api/ksk/mau-03/records/{member_id}` | H/Q/A/B | Không | H | S | JSON | ksk_mau03.py:369 |
| PUT | `/api/ksk/mau-03/records/{member_id}/sections/{key}` | H/Q/A/B | Có | H | S | JSON | ksk_mau03.py:376 |
| POST | `/api/ksk/mau-03/records/{member_id}/sections/{key}/sign` | B | Có | H | S | JSON | ksk_mau03.py:399 |
| POST | `/api/ksk/mau-03/records/{member_id}/unlock` | B | Có | H | S | JSON | ksk_mau03.py:444 |
| GET | `/api/ksk/mau-03/records/{member_id}/pdf` | H/Q/A/B | Không | H | S | PDF | ksk_mau03.py:460 |
| GET | `/api/ksk/k3a/groups/{group_id}/progress` | H/Q/A/B | Không | H | S | JSON | ksk_k3a.py:104 |
| PUT | `/api/ksk/k3a/groups/{group_id}/members/{member_id}/absence` | H/Q/A | Có | TH | T | JSON | ksk_k3a.py:124 |
| POST | `/api/ksk/k3a/groups/{group_id}/delivery` | H/Q/A | Có | H | S | JSON | ksk_k3a.py:143 |
| POST | `/api/ksk/k3a/groups/{group_id}/print` | H/Q/A | Không | H | S | PDF | ksk_k3a.py:165 |
| GET | `/api/ksk/k3a/report/{scope}/{scope_id}` | H/Q/A | Không | H | S | PDF/XLSX | ksk_k3a.py:174 |
| GET | `/api/ksk-billing/contracts/{contract_id}` | Q | Không | TH | T | JSON | ksk_billing.py:117 |
| GET | `/api/ksk-billing/contracts/{contract_id}/export` | Q | Không | TH | T | XLSX | ksk_billing.py:122 |
| POST | `/api/ksk-billing/contracts/{contract_id}/close` | Q | Có | TH | T | JSON | ksk_billing.py:134 |
| POST | `/api/ksk-billing/contracts/{contract_id}/reopen` | Q | Có | TH | T | JSON | ksk_billing.py:151 |
| POST | `/api/ksk-billing/contracts/{contract_id}/receipts` | Q | Có | TH | T | JSON | ksk_billing.py:163 |
| POST | `/api/ksk-billing/contracts/{contract_id}/receipts/{receipt_id}/void` | Q | Có | TH | T | JSON | ksk_billing.py:191 |
| POST | `/api/charges/{cid}/manual-price` | T/Q | Có | T | T | JSON | manual_prices.py:72 |
| POST | `/api/charges/{cid}/manual-price-requests` | T/Q | Có | T | T | JSON | manual_prices.py:91 |
| GET | `/api/manual-price-requests` | T/Q | Không | T | T | JSON | manual_prices.py:125 |
| GET | `/api/manual-price-requests/count` | T/Q | Không | T | T | JSON | manual_prices.py:138 |
| POST | `/api/manual-price-requests/{rid}/review` | Q | Có | T | T | JSON | manual_prices.py:145 |
| GET | `/api/reports/manual-prices` | Q | Không | T | T | JSON | manual_prices.py:171 |
| GET | `/api/cls-services` | B/N/A/Q | Không | T | T | JSON | workflows_v042.py:49 |
| GET | `/api/charges/{visit_id}` | T/Q/A | Không | T | T | JSON | workflows_v042.py:58 |
| POST | `/api/orders/{order_id}/request-cancel` | B | Có | T | T | JSON | workflows_v042.py:75 |
| GET | `/api/orders/cancellation-requests` | Q/A/B | Không | T | T | JSON | workflows_v042.py:94 |
| POST | `/api/orders/cancellation-requests/{request_id}/review` | Q | Có | T | T | JSON | workflows_v042.py:107 |
| GET | `/api/dispensable-medicines` | B/P/Q/A | Không | TK | T | JSON | workflows_v042.py:146 |
| PUT | `/api/medicines/{medicine_id}/price` | Q/A | Có | TK | T | JSON | workflows_v042.py:157 |
| POST | `/api/prescriptions/{prescription_id}/dispense` | P | Có | TKD | T | JSON | workflows_v042.py:176 |
| GET | `/api/dispensations` | P/T/Q | Không | TK | T | JSON | workflows_v042.py:183 |
| GET | `/api/nurses` | B/A | Không | – | Đ | JSON | workflows_v042.py:191 |
| POST | `/api/visits/{visit_id}/nurses` | B/A | Có | – | G | JSON | workflows_v042.py:198 |
| PUT | `/api/visits/{visit_id}/vitals` | N | Có | – | G | JSON | workflows_v042.py:216 |
| POST | `/api/visits/{visit_id}/complete` | B | Có | K | S | JSON | workflows_v042.py:232 |
| POST | `/api/visits/{visit_id}/addenda` | B | Có | – | G | JSON | workflows_v042.py:256 |
| GET | `/api/visits/{visit_id}/addenda` | B/Q/A | Không | – | Đ | JSON | workflows_v042.py:268 |
| GET | `/api/visits/addenda/pending` | Q/A | Không | – | Đ | JSON | workflows_v042.py:277 |
| POST | `/api/visits/addenda/{addendum_id}/review` | Q | Có | – | G | JSON | workflows_v042.py:286 |
| POST | `/api/orders/{oid}/authorize` | B/N | Có | T | T | JSON | workflows_v050.py:89 |
| GET | `/api/visits/{vid}/settlement` | B/N/L/T/P/Q/A | Không | TK | T | JSON | workflows_v050.py:96 |
| POST | `/api/charges/{cid}/reprice` | Q | Có | T | T | JSON | workflows_v050.py:115 |
| POST | `/api/adjustments/{aid}/reverse` | Q | Có | T | T | JSON | workflows_v050.py:140 |
| POST | `/api/medicines/{mid}/units` | Q/A | Có | K | S | JSON | workflows_v050.py:153 |
| GET | `/api/medicines/{mid}/units` | B/P/Q/A | Không | K | S | JSON | workflows_v050.py:165 |
| POST | `/api/prescriptions/{rid}/cancel` | B/P | Có | K | S | JSON | workflows_v050.py:170 |
| GET | `/api/dispensations/{did}/items` | P/T/Q | Không | TK | T | JSON | workflows_v050.py:184 |
| POST | `/api/dispensations/{did}/returns` | P | Có | TK | T | JSON | workflows_v050.py:189 |
| GET | `/api/medication-returns` | P/Q/T | Không | TK | T | JSON | workflows_v050.py:214 |
| POST | `/api/medication-returns/{rid}/review` | Q | Có | TK | T | JSON | workflows_v050.py:226 |
| POST | `/api/prescriptions/{rid}/controlled-approval` | B+CR | Có | K | S | JSON | workflows_v050.py:262 |
| POST | `/api/controlled-receipts` | P+CP | Có | K | S | JSON | workflows_v050.py:278 |
| GET | `/api/controlled-receipts` | CP/CR | Không | K | S | JSON | workflows_v050.py:296 |
| POST | `/api/controlled-receipts/{rid}/review` | Q+CR | Có | K | S | JSON | workflows_v050.py:301 |
| GET | `/api/controlled-ledger` | CP/CR | Không | K | S | JSON | workflows_v050.py:321 |
| GET | `/api/nurse/completed-today` | N | Không | – | Đ | JSON | workflows_v050.py:326 |
| GET | `/api/visits/{vid}/care` | B/N | Không | – | Đ | JSON | workflows_v050.py:339 |
| POST | `/api/visits/{vid}/care-notes` | N | Có | – | G | JSON | workflows_v050.py:347 |
| POST | `/api/visits/{vid}/nursing-tasks` | B | Có | – | G | JSON | workflows_v050.py:359 |
| POST | `/api/nursing-tasks/{tid}/execute` | N | Có | – | G | JSON | workflows_v050.py:372 |
| POST | `/api/nursing-tasks/{tid}/cancel` | B | Có | – | G | JSON | workflows_v050.py:384 |
| GET | `/api/visits/{vid}/revisions` | B | Không | – | Đ | JSON | workflows_v050.py:396 |
| POST | `/api/visits/{vid}/cancel` | Q | Có | TK | T | JSON | workflows_v050.py:403 |
| GET | `/api/visits/{vid}/nurses` | B/A | Không | – | Đ | JSON | workflows_v050.py:430 |
| GET | `/api/controlled-review-queue` | B+CR | Không | K | S | JSON | workflows_v050.py:438 |
| GET | `/api/manager/visits` | Q | Không | T | T | JSON | manager_visits.py:163 |
| GET | `/api/manager/visits/{vid}` | Q | Không | T | T | JSON | manager_visits.py:176 |
| PUT | `/api/patients/{pid}/allergies` | L/B | Có | D | S | JSON | doctor_workspace.py:90 |
| GET | `/api/doctor/queue` | B | Không | D | S | JSON | doctor_workspace.py:116 |
| GET | `/api/visits/{vid}/patient-history` | B | Không | – | Đ | JSON | doctor_workspace.py:122 |
| GET | `/api/visits/{vid}/payment-status` | B | Không | T | T | JSON | doctor_workspace.py:144 |
| POST | `/api/visits/{vid}/close-abandoned` | L/B | Có | TK | T | JSON | doctor_workspace.py:164 |
| GET | `/api/ui-settings` | Phiên | Không | – | Đ | JSON | ui_settings.py:145 |
| PUT | `/api/ui-settings` | A | Có | – | G | JSON | ui_settings.py:149 |
| GET | `/api/queue-counts` | Phiên | Không | TK | T | JSON | queue_counts.py:15 |
| GET | `/api/prescription-settings` | Phiên | Không | D | S | JSON | m6.py:421 |
| PUT | `/api/prescription-settings` | A | Có | D | S | JSON | m6.py:425 |
| GET | `/api/drugs` | B/A | Không | D | S | JSON | m6.py:436 |
| PUT | `/api/drugs/{did}` | A | Có | D | S | JSON | m6.py:450 |
| POST | `/api/drugs/{did}/merge` | A | Có | D | S | JSON | m6.py:469 |
| POST | `/api/clinical-prescriptions` | B | Có | D | S | JSON | m6.py:488 |
| PUT | `/api/clinical-prescriptions/{rid}` | B | Có | D | S | JSON | m6.py:504 |
| GET | `/api/clinical-prescriptions` | B/L/P | Không | D | S | JSON | m6.py:516 |
| GET | `/api/clinical-prescriptions/{rid}` | B/L/P | Không | D | S | JSON | m6.py:571 |
| POST | `/api/clinical-prescriptions/{rid}/lock` | B | Có | D | S | JSON | m6.py:590 |
| POST | `/api/clinical-prescriptions/{rid}/cancel` | B | Có | D | S | JSON | m6.py:631 |
| GET | `/api/clinical-prescriptions/{rid}/json` | B | Không | D | S | JSON | m6.py:646 |
| GET | `/api/clinical-prescriptions/{rid}/form` | B/L/P | Không | D | S | PDF/DOCX | m6.py:655 |
| GET | `/api/controlled-substances` | A | Không | – | Đ | JSON | controlled_substances.py:85 |
| POST | `/api/controlled-substances/aliases` | A | Có | – | G | JSON | controlled_substances.py:93 |
| GET | `/api/drugs/template` | A | Không | D | S | XLSX | m6_import.py:53 |
| POST | `/api/drugs/import` | A | Có | D | S | JSON | m6_import.py:60 |
| GET | `/api/lab/catalog` | A/X/B | Không | – | Đ | JSON | m5.py:324 |
| POST | `/api/lab/catalog` | A | Có | – | G | JSON | m5.py:329 |
| PUT | `/api/lab/catalog/{tid}` | A | Có | – | G | JSON | m5.py:335 |
| GET | `/api/lab/services` | A | Không | – | Đ | JSON | m5.py:341 |
| PUT | `/api/lab/services/{sid}` | A | Có | – | G | JSON | m5.py:351 |
| GET | `/api/lab/queue` | X/B/L | Không | – | Đ | JSON | m5.py:363 |
| POST | `/api/lab/orders/{oid}/reports` | X | Có | – | G | JSON | m5.py:368 |
| GET | `/api/lab/reports/{rid}` | X/B/L | Không | – | Đ | JSON | m5.py:385 |
| GET | `/api/lab/reports/{rid}/review` | B | Không | – | Đ | JSON | m5.py:394 |
| PUT | `/api/lab/reports/{rid}` | X | Có | – | G | JSON | m5.py:404 |
| POST | `/api/lab/reports/{rid}/submit` | X | Có | – | G | JSON | m5.py:426 |
| POST | `/api/lab/reports/{rid}/approve` | B | Có | – | G | JSON | m5.py:439 |
| POST | `/api/lab/reports/{rid}/adjust` | X | Có | – | G | JSON | m5.py:463 |
| GET | `/api/lab/visits/{vid}/results` | B | Không | – | Đ | JSON | m5.py:476 |
| GET | `/api/lab/visits/{vid}/history/{tid}` | B | Không | – | Đ | JSON | m5.py:487 |
| GET | `/api/lab/reports/{rid}/form` | X/B/L | Không | – | Đ | PDF/DOCX | m5.py:502 |
| GET | `/api/lab/catalog-file` | A | Không | – | Đ | XLSX | m5_import.py:104 |
| POST | `/api/lab/catalog-import` | A | Có | – | G | JSON | m5_import.py:110 |
| GET | `/api/standards/config` | A/B/L | Không | – | Đ | JSON | d0.py:158 |
| PUT | `/api/standards/settings` | A | Có | – | G | JSON | d0.py:163 |
| GET | `/api/standards/imports` | A | Không | – | Đ | JSON | d0.py:171 |
| POST | `/api/standards/{kind}/import` | A | Có | – | G | JSON | d0.py:176 |
| GET | `/api/standards/pl02/review` | A | Không | – | Đ | JSON | d0.py:213 |
| GET | `/api/standards/icd10/{code}/children` | B/A | Không | – | Đ | JSON | d0.py:222 |
| GET | `/api/standards/{kind}` | A/B/L/X | Không | – | Đ | JSON | d0.py:230 |
| PUT | `/api/visits/{vid}/diagnosis-codes` | B | Có | – | G | JSON | d0.py:236 |
| GET | `/api/standards/links/{kind}` | A | Không | – | Đ | JSON | d0.py:262 |
| GET | `/api/standards/unlinked/services` | A | Không | – | Đ | JSON | d0.py:285 |
| PUT | `/api/standards/services/{sid}` | A | Có | – | G | JSON | d0.py:290 |
| GET | `/api/standards/unlinked/lab-tests` | A | Không | – | Đ | JSON | d0.py:336 |
| PUT | `/api/standards/lab-tests/{tid}` | A | Có | – | G | JSON | d0.py:341 |
| GET | `/api/standards/geography/unmatched` | A | Không | – | Đ | JSON | d0.py:352 |
| PUT | `/api/standards/geography/link` | A | Có | – | G | JSON | d0.py:357 |
| GET | `/api/orders/{oid}/result/versions` | X/B | Không | – | Đ | JSON | order_result_versions.py:33 |
| GET | `/api/clinic-profile` | A | Không | – | Đ | JSON | clinic_profile.py:46 |
| PUT | `/api/clinic-profile` | A | Có | – | G | JSON | clinic_profile.py:52 |
| PUT | `/api/users/{user_id}/signature` | A | Có | – | G | JSON | clinic_profile.py:65 |
| GET | `/api/users/{user_id}/signature` | Chủ/A | Không | – | Đ | Ảnh | clinic_profile.py:86 |
| GET | `/api/document-signatures/{kind}/{object_id}` | B | Không | – | Đ | JSON | document_signatures.py:137 |
| POST | `/api/document-signatures/{kind}/{object_id}` | B | Có | – | G | JSON | document_signatures.py:145 |
| GET | `/api/imaging/templates` | A/B/X | Không | – | Đ | JSON | imaging.py:139 |
| PUT | `/api/imaging/templates/{code}` | A | Có | – | G | JSON | imaging.py:147 |
| GET | `/api/orders/{oid}/imaging-reports` | B/X | Không | – | Đ | JSON | imaging.py:156 |
| POST | `/api/orders/{oid}/imaging-reports` | B/X | Có | – | G | JSON | imaging.py:164 |
| GET | `/api/imaging/reports/{rid}` | B/X | Không | – | Đ | JSON | imaging.py:183 |
| PUT | `/api/imaging/reports/{rid}` | B/X | Có | – | G | JSON | imaging.py:192 |
| POST | `/api/imaging/reports/{rid}/corrections` | B/X | Có | – | G | JSON | imaging.py:212 |
| POST | `/api/imaging/reports/{rid}/images` | B/X | Có | – | G | JSON | imaging.py:231 |
| GET | `/api/imaging/reports/{rid}/images/{iid}` | B/X | Không | – | Đ | Ảnh | imaging.py:284 |
| DELETE | `/api/imaging/reports/{rid}/images/{iid}` | B/X | Có | – | G | JSON | imaging.py:296 |
| GET | `/api/imaging/reports/{rid}/form` | B/X | Không | – | Đ | PDF/DOCX | imaging.py:315 |
| GET | `/api/visits/{visit_id}/forms/{kind}` | L/A hoặc B¹ | Không | – | Đ | PDF/DOCX | forms_api.py:68 |
| GET | `/api/orders/{order_id}/forms/{kind}` | B hoặc B/X¹ | Không | – | Đ | PDF/DOCX | forms_api.py:88 |
| GET | `/api/prescriptions/{rx_id}/forms/prescription` | B/P | Không | – | Đ | PDF/DOCX | forms_api.py:131 |

## 3. Hợp đồng API với máy trạm

| Nội dung | HIỆN CÓ · đọc mã | ĐỀ XUẤT · phần còn thiếu | RỦI RO và cách kiểm |
|---|---|---|---|
| Đăng nhập và phiên | POST login nhận JSON gồm `username` và `password`, trả user và vai trò. LAN cấp cookie phiên Secure, HttpOnly, SameSite Strict cùng cookie CSRF. Máy chủ lưu băm, hết hạn sau 8 giờ hoặc 20 phút không hoạt động. GET me, POST logout, khóa tài khoản, đổi quyền và đặt lại mật khẩu có cơ chế thu hồi (`app/auth.py:10–13,27–29,80–91,107–166`, `app/accounts.py:103–125`). | Dùng HttpClient và CookieContainer riêng cho từng phiên, chỉ trong RAM. Gọi me khi người dùng trở lại màn hình, xóa phiên khi thoát, xử lý 401 bằng đăng nhập lại. Không dùng Bearer của demo. Mỗi người một tài khoản. | Không gọi me định kỳ để giữ phiên sống. Kiểm đổi người dùng, thu hồi giữa chừng, hết hạn trong lúc nhập và việc xóa nội dung cũ khỏi màn hình. |
| HTTPS và yêu cầu ghi | Kiểm mạng nguồn, HTTPS, Origin đúng tuyệt đối và `X-Clinic-Request: 1` cho phương thức ngoài GET/HEAD/OPTIONS. Khi có cookie phiên và không phải login, kiểm `X-CSRF-Token` với cookie CSRF (`app/main.py:158–174`). | WinUI lấy origin từ cấu hình quản trị, gửi đủ header kể cả lúc đăng nhập theo quy tắc trên. Chỉ cho phép một máy chủ, cấm chuyển hướng mang cookie sang nơi khác. Không log hoặc lưu token thuần, mật khẩu, nội dung khám hay header nhạy cảm. | Thử thiếu/sai CSRF, sai origin, chứng chỉ giả và chuyển hướng. Header tự đặt được nên vẫn phải xác thực phiên và quyền. |
| Phân quyền | Kiểm vai trò chung và quyền theo đối tượng, có kiểm lại vai trò trong giao dịch thu (`app/main.py:219–235,800–808`). Không phải mọi tuyến đều có cùng điều kiện. | Lập bộ ca cho từng vai trò đơn/kết hợp, tác giả, người được giao, đoàn, trạng thái và trường được phép thấy. Cả hai máy chủ kiểm tại API, từ chối mặc định. | Đổi ID trên URL, dùng tài khoản khác đoàn, bị rút quyền sau khi mở màn hình. So cả trường vắng mặt và giá trị null, kiểm audit từ chối. Không dựa vào ẩn nút. |
| Gửi lại lệnh | Thu dùng `idempotency_key`, cùng nội dung trả ID cũ, khác nội dung trả 409. Chỉ định LAN, kho và thu KSK dùng `request_key` (`app/main.py:486–506,784–808`, `app/stock.py:70–79,93–124`, `app/ksk_billing.py:163–175`). | Chưa có quy ước và tra cứu kết quả chung. Ghi rõ tên khóa theo từng API, một khóa ngẫu nhiên cho một ý định, ràng buộc người gửi, nội dung và kết quả nguyên tử. Tra cứu có phân quyền trên máy chủ trước khi gửi lại. | Mất phản hồi sau commit, nhấp đôi, hai trạm cùng lúc và khởi động lại. Nếu mất khóa trong RAM hoặc tuyến chưa hỗ trợ, dừng để đối soát trên máy chủ, không tự tạo khóa khác. |
| Lỗi | `detail` có thể là chuỗi hoặc danh sách lỗi 422. Có 400 sai HTTPS, 401 phiên, 403 quyền, 404 thiếu, 409 xung đột, 429 tạm khóa đăng nhập, 503 bận, 507 thiếu chỗ (`app/main.py:158–174,1197–1219`, `app/auth.py:60–63,121–136`, `app/database.py:101–110`). | Bổ sung mã ổn định, thông điệp tiếng Việt, lỗi theo trường, mã đối soát và chỉ dẫn thử lại. Giữ tương thích detail cho web. 409 yêu cầu tải lại/đối soát, 507 báo quản trị, 503 tôn trọng Retry-After khi có và chỉ thử lại khi an toàn. | Không phân nhánh bằng so chuỗi tiếng Việt. Kiểm lỗi không tiết lộ dữ liệu nhập, câu SQL hoặc chi tiết hệ thống. Phân biệt mất mạng với từ chối rõ ràng. |
| Kiểu và phiên bản | LAN tắt URL OpenAPI. Có version chống ghi đè, snapshot và tải nhị phân (`app/main.py:148,450–480`, `app/m6.py:590–626,646–668`). | Xuất đặc tả từ build cho từng phiên bản kèm mẫu giả. Khóa kiểu số, null, ngày ISO, giờ Việt Nam, Unicode, thứ tự, phân trang, giới hạn tải, MIME và cách đọc tệp. Kiểm phiên bản tối thiểu của máy trạm trước khi cho ghi. | Thử máy trạm hiện hành và bản liền trước với máy chủ mới. Lỗi giải mã không được biến thành số 0 hoặc kết quả bình thường. |

## 4. Lộ trình và chuyển quyền ghi

**HIỆN CÓ.** Phần Python giữ giao dịch, khóa ghi và chốt chặn sao lưu (`app/database.py:89–110`). Tạo lượt có thể sinh phí ngay (`app/main.py:390–408`). Cấp thuốc liên quan cả đơn, tồn lô và tiền (`app/domain.py:77–119`). Do đó số tuyến ở mục 2 không quyết định ranh giới chuyển.

**ĐỀ XUẤT.** Mỗi dòng là một PR độc lập, mặc định tắt tính năng mới. Với các dòng ghi “mỗi module”, lặp lại mẫu PR riêng cho từng module, tách PR đọc và PR chuyển ghi. Giữ hợp đồng cũ hoạt động sau từng lần hợp nhất. Chỉ đi tiếp khi có kết quả kiểm chứng trên đúng bản dựng.

| Gói | Phạm vi | Đối chiếu và điều kiện sang gói sau | Quay lui |
|---|---|---|---|
| A | Dịch vụ HTTP Rust riêng chỉ nghe loopback, đúng một GET `/api/standards/icd10/{code}/children` (`app/d0.py:222–228`). Python xác thực, vẫn trả kết quả chính. Rust kiểm chữ ký ngắn hạn của máy chủ gắn với đường dẫn, vai trò và thời hạn, không nhận cookie của trạm. Tài khoản CSDL chỉ có SELECT trên danh mục. | So status, kiểu, nội dung và thứ tự cho mã cha, lá, không tồn tại, Unicode, thiếu quyền B/A trên cùng phiên bản danh mục. Kiểm trực tiếp từ LAN bị chặn, không tạo phiên/audit thứ hai, Rust treo không ảnh hưởng đáp án. Phải có mẫu thực thi, 0 lệch, 0 lỗi ngoài ca gây lỗi, đạt mục 6. | Tắt gửi mẫu, dừng dịch vụ Rust. |
| B | WinUI 3 C# đăng nhập, xem một màn mã ICD con bằng Python, thoát. CI Windows build x64 và chạy thử, chưa đưa vào bộ cài. | So cùng ca với web, kiểm TLS, CSRF, đăng xuất, hết phiên, lỗi 403/404 và không còn dữ liệu sau thoát. Bản mới chạy được trên máy thử sạch. | Đóng ứng dụng, dùng web. |
| C1 | Hoàn tất module tra cứu ICD chỉ đọc, chuyển đọc có công tắc sau A và B. Lặp với từng danh mục không tiền. | So cả tìm kiếm, thứ tự trang, mã con, quyền và lỗi khi danh mục đổi. Đủ toàn bộ hành trình, không lệch hoặc rò trường. | Trả tuyến đọc về Python. |
| C2 | Mỗi module ghi không tiền, bắt đầu bằng xem và bật/tắt mẫu chẩn đoán hình ảnh (`app/imaging.py:139–154`). | Chạy cùng kịch bản trên hai CSDL thử độc lập cùng mốc. So kết quả, lọc mẫu theo vai trò, mẫu vô hiệu, cập nhật đồng thời, lỗi giữa giao dịch và audit. Thử đổi chủ ghi rồi đổi lại. | Khóa nhận lệnh mới, đối soát và trả quyền theo ma trận. |
| C3 | Từng module lâm sàng độc lập, lần lượt xét nghiệm, dị ứng/kê đơn M6, Mẫu 03 KSK. Giữ cấp thuốc, tiếp nhận phát sinh giá, thu đoàn ở Python. | Kiểm đủ chuỗi tạo, duyệt, khóa, sửa có lịch sử và xuất lại. Đạt bất biến mục 5, kể cả phân quyền âm và cạnh tranh web/WinUI. Không tách nếu còn giao dịch chung. | Trả cả module về Python, kiểm lại phiên bản và snapshot. |
| D | Mỗi họ phiếu một PR, bắt đầu với xem trước phiếu xét nghiệm từ snapshot máy chủ. | So nội dung PDF/DOCX, số trang, chữ ký, bản đính chính. Chỉ bật sau khi thử máy in thật đạt ma trận. | Chọn trình dựng Python và in qua web. |
| E1 | Kho độc lập sau duyệt riêng của chủ đầu tư. Giữ giao dịch chung cấp phát và tiền trên cùng chủ ghi cũ nếu chưa chuyển được nguyên khối. | Đối chiếu từng lô với sổ, cách ly, hủy, nhập trùng và xuất đồng thời trên bản thử. Nếu không cô lập được ghi tồn với cấp phát, hoãn E1 đến gói chung. | Đóng ghi kho, kiểm lô và sổ rồi chuyển lại. |
| E2 | Cuối cùng, sau duyệt riêng, từng module tài chính khép kín gồm cả luồng kho gắn tiền, điều chỉnh và quyết toán liên quan. | So chính xác từng đồng, khóa gửi lại, hoàn, duyệt, phí chưa xác định, sổ lô và audit. Thử sự cố sau commit, khôi phục toàn bản và kiểm lại qua HTTPS. | Dừng ghi, đối soát giao dịch chưa rõ, trả chủ ghi cũ khi tương thích. Không phục hồi đè lên giao dịch mới. |

### Ma trận chuyển quyền ghi

**HIỆN CÓ.** Phê duyệt hủy chỉ định có thể vô hiệu khoản phí (`app/workflows_v042.py:107–141`). Tiếp nhận KSK chụp giá gói và không lập phí cá nhân tương ứng (`app/ksk.py:338–350`).

**ĐỀ XUẤT.** Hai giao diện đi qua một điểm định tuyến trên máy chủ. “Python → Rust” là hai giai đoạn loại trừ nhau. Không cấp quyền ghi cho dịch vụ shadow. Đối chiếu ghi dùng dữ liệu giả trên các bản sao thử cô lập, không phát lại lệnh sản xuất.

| Biên nghiệp vụ | A–B và khi shadow | Sau nghiệm thu | Nếu phải lùi |
|---|---|---|---|
| Phiên, tài khoản, audit truy cập | Python | Python cho tới PR xác thực riêng | Thu hồi phiên bị ảnh hưởng |
| Danh mục ICD | Python ghi, Rust chỉ đọc | C1 chỉ chuyển đọc, nhập vẫn Python | Tắt đọc Rust |
| Quản trị mẫu chẩn đoán hình ảnh | Python | C2 Python → Rust cho trạng thái mẫu | So danh sách khả dụng và audit |
| Lịch hẹn và tiếp nhận | Python | Giữ Python tới E2 vì tạo lượt vừa cập nhật lịch vừa sinh phí | So lịch, liên kết lượt và phí |
| Xét nghiệm, đơn M6, Mẫu 03 | Python | C3 Python → Rust từng module gồm sửa, ký và khóa | So lịch sử, mã băm, tệp |
| Dựng phiếu | Chủ nghiệp vụ lưu snapshot | D chỉ đổi trình dựng, audit in một lần | Dùng lại snapshot gốc |
| Kho, cấp phát, thu, hoàn, KSK có giá, quyết toán | Python | E1/E2 Python → Rust sau duyệt và kiểm toàn bộ đường ghi chung | So sổ tiền, lô và khóa gửi lại |

**RỦI RO.** Chỉ đổi URL có thể bỏ sót tác vụ nền hoặc lệnh đang chạy. Khi chuyển hay lùi, chặn lệnh mới của module, đợi giao dịch cũ kết thúc, đối soát lệnh chưa rõ, thu quyền ghi cũ, chuyển tuyến và cấp quyền mới, thử phủ định chủ cũ rồi mở lại. Nếu quyền CSDL hoặc bảng dùng chung chưa cô lập được, giữ Python. Không tự chuyển sang máy chủ khác khi một POST bị mất phản hồi.

## 5. Rủi ro và nghiệm thu

### 5.1. Bất biến khi thay máy chủ

| Module | HIỆN CÓ · đọc mã | ĐỀ XUẤT kiểm bắt buộc | RỦI RO nếu lệch |
|---|---|---|---|
| Tiền | `app/domain.py:14–38`, `app/main.py:800–832,974–1000`, `app/financial_state.py:5–7`, `app/s2e_settlements.py:107–141` | Giữ đơn vị tiền nguyên, một khóa cho một giao dịch. Ghi tiền, chứng từ và audit nguyên tử. Không suy chưa có giá thành 0. Giữ chặn phí âm, phân biệt thu trước, thu tạm, hoàn và giảm phí đã duyệt. Kiểm tự duyệt, đảo điều chỉnh, khóa/mở lại, mất mạng sau commit. | Thu hai lần, hoàn sai, chốt khi còn chờ duyệt hoặc lộ công nợ. |
| Kho và dược | `app/domain.py:77–120`, `app/stock.py:393–432`, `app/workflows_v050.py:189–260` | FEFO theo hạn rồi ID, loại lô cách ly/hết hạn khi cấp, hủy hết hạn chọn đúng lô. Thử thiếu hàng, hai trạm tranh lô cuối, nhiều dòng cùng thuốc, trả cách ly, kiểm soát đặc biệt. Tồn từng lô khớp sổ biến động, không âm, không cấp trùng. | Có thể đúng tổng tồn nhưng sai lô hoặc phí. Cấp, sổ và phí phải cùng thành công hoặc cùng hủy. |
| Dị ứng | `app/doctor_workspace.py:15–30,90–114`, `app/m6.py:20–31,177–191,580–600` | Phân biệt chưa khai và không dị ứng. So NFC/NFD, đ, ký tự vô hình, tên và hoạt chất. Đổi dị ứng giữa kê và khóa phải kiểm lại căn cứ xác nhận, lý do và cảnh báo. | Mất cảnh báo hoặc tái dùng xác nhận cũ. Không suy diễn dị ứng chéo từ khớp chuỗi. |
| KSK | `app/ksk.py:302–350`, `app/ksk_mau03.py:337–367,399–458`, `app/ksk_billing.py:134–189` | Khớp mã và thành viên đúng đoàn, đúng người ký theo phần, giữ khóa kết luận và lịch sử mở lại. Kiểm vắng, bàn giao, giá lúc tiếp nhận, chốt hợp đồng, thu đoàn không cộng vào phí cá nhân. | Nhầm người, lộ kết quả cho doanh nghiệp hoặc thu hai sổ. |
| Xét nghiệm | `app/m5.py:177–233,385–399,439–475`, `app/order_result_versions.py:33–48` | So theo tuổi, giới, đơn vị, dấu thập phân, cận bằng và loại trừ, thiếu tham chiếu. Kiểm nháp, gửi, duyệt, đính chính, kết quả cũ và phiếu đã ký. | Cờ sai hoặc in nháp như kết quả đã duyệt. |
| Dữ liệu và migration | `app/main.py:60–106,599–662`, `app/m6.py:626,646–653`, `app/document_signatures.py:123–165`, `.github/scripts/Test-UpgradeMatrix.ps1:204–212` | Một đầu mối migration. Ưu tiên thay đổi tương thích hai phiên bản, thử chạy lại trên CSDL giả cũ. So khóa, từng bản ghi theo ID, quan hệ, snapshot, audit, lịch sử, chữ ký và SHA-256 từng đính kèm. Thử lỗi sau migration rồi phục hồi cả mã và CSDL trước khi nhận ghi mới. | Đếm dòng không phát hiện đổi nội dung. Nếu đã nhận ghi mới, đóng ghi và đối soát trước khi lùi để tránh mất dữ liệu. |

### 5.2. In ấn và hai giao diện

**HIỆN CÓ.** Python tạo PDF với ReportLab và DOCX với python-docx (`app/forms.py:12–18`, `app/print_forms.py:1–18`). Một số phiếu dùng mô hình chung (`app/s2c_forms.py:236–244,368,548–552`). Đơn khóa có snapshot, kiểm chữ ký khi in (`app/m6.py:626,655–668`). Không suy ra mọi phiếu đều đã có snapshot bất biến.

**ĐỀ XUẤT.** Máy chủ kiểm quyền, chốt phiên bản dữ liệu và tạo snapshot có mã băm. Giữ trình dựng Python trước. Thử Rust tạo mô hình in, dùng Typst với phông đóng gói để dựng PDF và docx-rs để xuất Word trên máy chủ. Chỉ thay khi khớp bản duyệt. WinUI C# nhận luồng tệp qua HTTPS, xem trước PDF trong bộ nhớ bằng Windows.Data.Pdf, chọn máy in và in bằng giao diện in WinUI. Dùng bản PDF cùng snapshot để xem trước khi cần Word, kiểm DOCX riêng trên máy nghiệm thu. Không tự dựng lại số liệu trên máy trạm. Không lưu hồ sơ vào thư mục tải về hoặc bộ nhớ đệm lâu dài.

**RỦI RO.** Hai giao diện dễ khác thứ tự bước, cảnh báo hoặc cách hiểu lỗi. Chạy cùng bộ ca giả trên cả hai, so lệnh gửi, quyền, trạng thái, audit và bản in. Thử máy in thật với A4/A5, chữ Việt dài, ngắt trang, chữ ký, mã quét, hủy và in lại. Kiểm hàng đợi máy in không giữ bản sau in. Nếu chưa bảo đảm xóa tệp tạm và dữ liệu spool thì chưa triển khai. Giữ dấu bản thử nghiệm theo mẫu hiện tại.

### 5.3. Cài và cập nhật trong LAN cô lập

**HIỆN CÓ.** Inno Setup tạo EXE máy chủ (`.github/workflows/clinic-tests.yml:288`), WinSW vận hành dịch vụ Python (`deploy/windows/CaiDat.ps1:342–343`, `docs/CAI_DAT_TUNG_BUOC.md:251–256`). Máy trạm hiện nhận chứng chỉ và lối tắt web. Máy chủ kiểm địa chỉ riêng, SAN và thời hạn chứng chỉ (`scripts/run_lan.py:13–40`).

**ĐỀ XUẤT.**

1. Giữ Inno Setup và WinSW ở máy chủ. Dịch vụ Rust riêng, tài khoản hạn quyền, tắt mặc định. Firewall chỉ mở HTTPS cho mạng trạm được phép, đóng PostgreSQL và cổng shadow với LAN. Không gọi Internet lúc chạy, kể cả tra cứu, cập nhật, phông và đo đạc.
2. Chọn **MSIX x64, WinUI 3 self-contained** cho Windows App SDK và .NET, đóng kèm runtime theo phiên bản đã ghim. Tạo gói ở CI Windows, kiểm phụ thuộc trong manifest. Đưa cả gói phụ thuộc x64 còn cần vào bộ phát hành LAN và cài offline trước MSIX. Thử máy sạch không Store, không tải runtime từ Internet. Bản unpackaged chỉ dùng phát triển. Mỗi bản vá runtime phải dựng và ký lại gói.
3. Quản lý ký tập trung tại máy ký được kiểm soát. Khóa riêng không xuất xuống trạm, tuyệt đối không đưa .pfx xuống máy trạm. Publisher phải khớp chứng chỉ ký. Phân phối chuỗi tin cậy công khai bằng chính sách quản trị, tách khỏi CA HTTPS. Trên Windows 11 kiểm dấu vân tay CA qua kênh độc lập, cài CA công khai vào kho tin cậy máy, kiểm SAN khớp tên/IP, giờ máy, hạn, gia hạn và thu hồi qua LAN. Chặn khi không xác minh được, không tắt kiểm chứng chỉ hoặc Smart App Control.
4. Thư mục phát hành LAN chỉ quản trị phát hành được ghi, trạm chỉ đọc. Công bố nguyên bộ MSIX, phụ thuộc, manifest có phiên bản, kiến trúc, phiên bản API tương thích, SHA-256 từng tệp và chữ ký manifest. Xác thực người ký, chữ ký MSIX và hash trước cài. Báo “Có bản cập nhật. Hãy hoàn tất thao tác trước khi cập nhật.” Triển khai thử một trạm, kiểm đăng nhập, tra cứu và in trước khi mở rộng.
5. Nếu lỗi, ngừng phát hành, báo “Cập nhật chưa thành công. Vui lòng dùng giao diện web.” Giữ bản trước đã kiểm trên máy chủ. Nếu chính sách MSIX chặn hạ phiên bản, phát hành lại mã bản trước với số phiên bản cao hơn, ký lại và kiểm tương thích API. Không hạ CSDL theo một máy trạm.

**RỦI RO.** Dung lượng gói lớn, chứng chỉ hết hạn, thiếu thành phần hệ thống, chính sách cấm cài ứng dụng hoặc trạm mất mạng giữa cập nhật. Không chạy tệp chỉ vì hash khớp một manifest chưa xác thực. Khi mất LAN dừng ghi và báo rõ, không xếp hàng lệnh nghiệp vụ trên trạm.

### 5.4. Sao lưu

**HIỆN CÓ.** Chỉ lưu trên máy chủ, kiểm đích cục bộ (`scripts/backup_policy.py:82–99`), kiểm gói trước khi dọn, mặc định giữ 14 theo ngân sách dung lượng (`scripts/backup_job.py:396–416`). Đã có kịch bản khôi phục qua HTTPS (`lan_tests/test_s4b1_restore.py:130`).

**ĐỀ XUẤT.** Giữ nguyên chính sách. Cả hai dịch vụ tuân thủ cùng khóa sao lưu cho CSDL và tệp. Kiểm mã hóa, manifest và checksum. Trước chuyển quyền và sau thay đổi định dạng, diễn tập phục hồi vào CSDL và thư mục riêng trên máy chủ, so lượt, thu/hoàn, công nợ, quyết toán, tồn lô, lịch sử, audit và tệp qua kiểm tra có phân quyền. Thử sai khóa, sửa gói, đích không rỗng. Không đưa bản sao lưu vào thư mục phát hành.

**RỦI RO.** Hỏng ổ, mất máy, mã độc hoặc mất khóa có thể làm mất cả dữ liệu và khả năng phục hồi (`docs/CAI_DAT_TUNG_BUOC.md:145–149`). Có tệp băm chưa chứng minh khôi phục chạy được.

### 5.5. Ma trận nghiệm thu máy thật Windows 11

**HIỆN CÓ.** CI kiểm máy Windows được cấp tạm (`.github/workflows/clinic-tests.yml:215,345–357`). **ĐỀ XUẤT** dưới đây là các ca chưa chạy ở KT-0. **RỦI RO** còn mở cho tới khi ghi nhận thiết bị, phiên bản, số đo và kết quả đạt trên máy thật bằng dữ liệu giả.

| Thiết bị | Ca thử | Điều kiện đạt |
|---|---|---|
| Máy chủ i3/8 GB và trạm x64 sạch | Ngắt Internet, cài gói, khởi động lại, đăng nhập tài khoản thường | Đủ runtime, đúng chữ ký, không ra Internet, không cần quyền quản trị để chạy |
| Hai trạm khác vai trò | Đổi ID, hết phiên, thu hồi quyền, sai CA/SAN, rút LAN giữa lệnh | Không lộ dữ liệu, không bỏ kiểm TLS, không ghi lặp, nhật ký không chứa token |
| Trạm cũ và mới | Gói sửa một byte, mất LAN khi tải, đổi chứng chỉ, phục hồi phiên bản trước | Chặn gói lỗi, báo tiếng Việt, bản tin cậy hoặc web vẫn làm việc |
| Web và WinUI trên hai trạm | Cùng sửa hồ sơ, cùng khóa đơn, cùng yêu cầu cấp trên dữ liệu giả | Một chủ ghi, xung đột rõ, không mất lịch sử, chỉ một hiệu ứng hợp lệ |
| Trạm có máy in và máy quét thực tế | A4/A5, nhiều trang, hiển thị 100/125/150%, máy in mất kết nối | Không cắt chữ, quét đúng, hủy/in lại không đổi nghiệp vụ, không lưu bản cục bộ |
| Máy chủ và 10 trạm | Tải đồng thời, sao lưu, đầy đĩa thử, khởi động lại, lùi sau migration | Đạt mục 6, đối chiếu tuyệt đối sau phục hồi, lịch sao lưu và HTTPS hoạt động |

## 6. Tài nguyên và điều chưa biết

**HIỆN CÓ.** Cấu hình tham chiếu PostgreSQL nghe loopback, 20 kết nối, shared_buffers 128 MB, work_mem 4 MB (`deploy/postgresql/minhduc-8gb.conf:1–16`). Mặc định Python một worker, pool tối đa 4, đồng thời 48, một lượt xuất, dự trữ đĩa 10 GiB (`app/resources.py:44–59`). Đây là cấu hình đọc từ mã, chưa phải số đo máy chủ đích.

**ĐỀ XUẤT đo trước khi bật.**

1. Ghi CPU cụ thể, RAM khả dụng, SSD, dung lượng trống, cấu hình thật, phiên bản và kích thước bộ giả. Đo nền Python + PostgreSQL, sau đó thêm Rust không tải rồi shadow 1%, 10%, 100% lượt đọc đã chọn. Bắt đầu với tối đa hai kết nối Rust, dành chỗ cho sao lưu và quản trị.
2. Mỗi cấu hình chạy cùng dữ liệu và nhịp tải 1, 5, 10 trạm. Làm nóng 5 phút, đo 30 phút, lặp ba lần. Đo riêng đợt xuất phiếu, nhập tệp và sao lưu trùng giờ. Dừng Rust giữa lượt để thử đường lùi. Không tăng pool hoặc giảm độ bền PostgreSQL để làm đẹp số.
3. Dùng Performance Monitor lấy mẫu mỗi 5 giây cho CPU, RAM khả dụng, private bytes từng tiến trình, phân trang, độ trễ và hàng đợi đĩa. Theo dõi kết nối, chờ khóa PostgreSQL, độ trễ p50/p95/p99 theo thao tác, thông lượng, 503/507, thời gian sao lưu, số lần so và số lệch. Chỉ lưu thống kê tổng hợp.
4. Ngưỡng thử đề xuất, chưa được duyệt hay đo thực tế: còn ít nhất 1 GiB RAM khả dụng, CPU trung bình 5 phút dưới 80%, p95 mỗi thao tác tăng tối đa 10% so với nền cùng tải, không thêm lỗi, không cạn pool, không vi phạm dự trữ đĩa, không lệch dữ liệu. Không đạt thì tắt shadow, kiểm lại nền và tìm nguyên nhân trước khi mở rộng.

**RỦI RO và điều chưa biết (suy đoán cần kiểm chứng).**

- Chưa biết tải đỉnh, số trạm hoạt động thực, tốc độ SSD và ảnh hưởng phần mềm bảo vệ. Đo tại phòng khám trước gói A.
- Chưa biết phiên bản Windows 11, chính sách MSIX, hạ tầng ký và khả năng kiểm thu hồi ngoại tuyến. Kiểm máy sạch và diễn tập đổi chứng chỉ trước phát hành.
- Chưa xác nhận thư viện PDF/Word thay thế giữ đúng phông, bố cục và chữ ký trên từng máy in. Duyệt từng họ phiếu với người sử dụng.
- Chưa chứng minh mọi đường ghi chung có thể tách quyền ở cấp CSDL, hoặc mọi thao tác có thể tra cứu sau mất phản hồi. Kiểm cả tác vụ nền, import và công cụ quản trị trước khi đổi chủ ghi.
- Chưa chốt thời gian ngừng cho phép, thời gian phục hồi và mức mất dữ liệu chấp nhận được. Đo bằng diễn tập và trình chủ đầu tư trước khi chuyển, không lấy kết quả CI làm cam kết.
