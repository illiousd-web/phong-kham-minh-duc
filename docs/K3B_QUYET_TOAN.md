# K3b — Quyết toán hợp đồng khám sức khỏe đoàn

## Chốt hợp đồng và ghi nhận tiền về

Mở **Khám sức khỏe đoàn → Hợp đồng → Quyết toán** bằng vai **Quản lý**. Bảng kê gộp theo đoàn, gói và đơn giá tại lúc tiếp nhận. Người vắng hiện trong số đếm và có thành tiền bằng 0. Tổng phải thu là tổng đơn giá của những người đã tiếp nhận. Khoản phát sinh ngoài gói tiếp tục đi qua lượt khám cá nhân theo K1.

Sau khi chốt, hệ thống khóa tiếp nhận, thay đổi đoàn, danh sách, trạng thái vắng và giá gói. **Tải bảng kê Excel** lấy cùng số đã tiếp nhận, số vắng, thành tiền, đã thu và còn phải thu như màn hình. Dữ liệu chữ trong Excel được lưu dưới dạng văn bản, kể cả khi bắt đầu bằng ký tự công thức.

Mỗi lần tiền về, nhập số nguyên đồng dương và mã giao dịch ngân hàng. Hệ thống lấy thời điểm ghi nhận, tạo phiếu với `payment_status=paid` và `source=transfer`, rồi trừ số tiền khỏi khoản còn phải thu. Kiểm số còn phải thu, lưu phiếu và ghi nhật ký trong cùng một giao dịch `db(True)`. Mã thao tác `request_key` và mã giao dịch có ràng buộc duy nhất trong CSDL.

Khi nhập sai, chọn **Hủy phiếu nhập sai**, chọn đúng phiếu và ghi lý do. Hệ thống lưu chứng từ hủy và nhật ký có người thực hiện, thời điểm, lý do. Phiếu gốc giữ nguyên để đối chiếu. Số tiền của phiếu hủy được cộng lại vào số còn phải thu. Lịch sử phiếu trên màn hình thể hiện cả phiếu hủy và lý do.

## Báo cáo

- **Doanh thu** ghi tiền gói theo ngày tiếp nhận như K1. Tiền thực nhận vào cột **KSK chuyển khoản** theo ngày ghi phiếu giờ Việt Nam. Tổng thu bao gồm dòng này đúng một lần.
- **Sổ thu tiền** tách bảng và tổng phụ **KSK chuyển khoản**. Tổng tiền thu cộng cả hai nguồn. Các bảng theo người thu tại quầy, theo phương thức tại quầy và tiền mặt giữ phạm vi khoản thu theo lượt khám.
- **Xem báo cáo ngày** trong màn **Quản lý → Báo cáo** có dòng riêng **KSK chuyển khoản**. Các mục thu thường, thu tạm và ứng trước vẫn lấy phiếu theo lượt. Phần tổng hợp công nợ cá nhân của màn này vẫn đối chiếu theo từng lượt.
- Báo cáo và bảng kê tính theo phiếu còn hiệu lực. Khi hủy, số tiền cập nhật về ngày của phiếu gốc. Lịch sử hủy và lý do xem tại quyết toán và nhật ký.

## Giả định

- Vai **Quản lý** dùng toàn bộ chức năng quyết toán K3b. Quyền xem hợp đồng K1 và quyền báo cáo quản lý đã cấp tiếp tục áp dụng theo vai đang có. Tài khoản chỉ có vai lễ tân hoặc bác sĩ bị từ chối ở các API tài chính KSK.
- Chỉ chốt hợp đồng **Đang thực hiện** hoặc **Đã xong** khi có người đã tiếp nhận, mọi người trong danh sách đã được đối chiếu và toàn bộ người đã tiếp nhận đã được ghi nhận trả kết quả. Quyết toán có trạng thái riêng. Thao tác mở lại bỏ khóa quyết toán và áp tiếp điều kiện tiếp nhận của trạng thái hợp đồng K1.
- Chỉ ghi nhận tiền sau khi chốt. Cần đối chiếu hết phiếu có hiệu lực trước khi mở lại. Chức năng hủy dùng cho phiếu nhập sai. Giao dịch ngân hàng thực tế được đối chiếu bên ngoài phần mềm trước khi hủy.
- Mã giao dịch là bắt buộc, bỏ khoảng trắng hai đầu và đối chiếu chữ hoa trên toàn bộ phiếu KSK, kể cả phiếu đã hủy. Cùng khóa thao tác chỉ trả phiếu đã lưu khi khớp hợp đồng, người lập, số tiền và mã giao dịch. Mức tối đa của quyết toán là 999.999.999.999.999 đồng để ghi Excel chính xác.

## Nâng cấp và quay lui

Migration 026 áp sau 025. Nhà cài LAN chạy nâng cấp CSDL bằng tài khoản chủ sở hữu rồi cấp lại quyền ứng dụng theo quy trình của bộ cài. SQLite thử nghiệm áp khi mở ứng dụng.

Dừng ứng dụng và kiểm bản sao lưu trước khi chạy `python -m scripts.manage rollback-ksk-billing`. Trên LAN dùng tài khoản chủ sở hữu CSDL, trên SQLite chọn đúng tệp thử nghiệm. Lệnh từ chối khi đã có dữ liệu quyết toán hoặc phiếu, kể cả hợp đồng đã mở lại hay phiếu đã hủy. Quay lui khi các bảng đều trống rồi kiểm phiên bản 025 trước khi mở lại ứng dụng tương ứng.

## Đối chiếu mã và ca thử

| Điều kiện | Mã thực hiện | Ca thử |
|---|---|---|
| Loại người vắng, lấy đúng giá từng gói | `app/ksk_billing.py:47` | `test_ksk_billing_sqlite`, `test_ksk_billing_postgres` |
| Chốt, khóa giá và tiếp nhận, mở lại có lý do | `app/ksk_billing.py:135`, `app/ksk.py:156`, `app/ksk.py:210`, `app/ksk.py:299` | Hai ca API kiểm chốt sớm, khóa, lý do, nhật ký và tiếp nhận lại |
| Ghi chuyển khoản, chống trùng và thu vượt | `app/ksk_billing.py:107`, `app/ksk_billing.py:164`, `app/ksk_billing_migration.py:8` | Hai ca API và `test_ksk_billing_competing_payments_use_two_postgres_connections` |
| Hủy, giữ nguyên phiếu gốc | `app/ksk_billing.py:190`, `app/ksk_billing_migration.py:8` | Hai ca API kiểm 403, lý do, số còn phải thu, lịch sử và cấm sửa/xóa trực tiếp |
| Kiểm lại vai và phiên trong giao dịch | `app/ksk_billing.py:107`, `app/ksk.py:393`, `app/s2e_reports.py:508`, `app/manual_prices.py:172` | Hai ca API và `test_ksk_billing_requires_current_manager_role` |
| Tách chuyển khoản và khớp Excel | `app/s2e_reports.py:88`, `app/s2e_reports.py:256`, `app/manual_prices.py:172`, `app/ksk_billing.py:91` | Hai ca API đối chiếu trước thu, sau thu, sau hủy và ô Excel dạng văn bản. `test_ksk_billing_chromium` đối chiếu màn hình với tệp tải |
| Migration lên/xuống và từ chối mất dữ liệu | `app/ksk_billing_migration.py:8`, `scripts/manage.py:33` | `test_ksk_billing_migration_sqlite`, `test_ksk_billing_migration_postgres` và hai ca API có dữ liệu |

Hai ca API kiểm lễ tân và bác sĩ nhận mã 403 từ từng đường dẫn dưới đây. `{hđ}` là ID hợp đồng và `{phiếu}` là ID phiếu thuộc hợp đồng.

- `GET /api/ksk-billing/contracts/{hđ}`
- `GET /api/ksk-billing/contracts/{hđ}/export`
- `POST /api/ksk-billing/contracts/{hđ}/close`
- `POST /api/ksk-billing/contracts/{hđ}/reopen`
- `POST /api/ksk-billing/contracts/{hđ}/receipts`
- `POST /api/ksk-billing/contracts/{hđ}/receipts/{phiếu}/void`
- `GET /api/ksk/contracts/{hđ}`
- `GET /api/reports/revenue`
- `GET /api/reports/revenue/export`
- `GET /api/reports/cashier`
- `GET /api/reports/cashier/export`
- `GET /api/reports/manual-prices`

Ca trình duyệt lưu ảnh bảng kê và phiếu hủy ở 1366 px và 390 px trong artifact `ksk-billing-evidence`.
