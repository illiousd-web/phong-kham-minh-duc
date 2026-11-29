# K1 — Khám sức khỏe doanh nghiệp theo hợp đồng

## Dữ liệu

Migration 023 chạy sau 022. SQLite thử nghiệm áp khi mở ứng dụng. PostgreSQL áp qua bước nâng cấp CSDL của bộ cài. Cả hai dùng cùng ràng buộc để nối dữ liệu KSK với danh mục và lượt khám hiện có.

| Bảng | Nội dung |
|---|---|
| `ksk_companies` | Doanh nghiệp, mã số thuế duy nhất, địa chỉ và thông tin liên hệ |
| `ksk_contracts` | Số hợp đồng duy nhất, doanh nghiệp, hiệu lực, số người dự kiến, điều khoản thanh toán và trạng thái |
| `ksk_packages`, `ksk_package_services` | Gói và đơn giá VNĐ nguyên của hợp đồng. Mỗi dòng dịch vụ trỏ tới `service_catalog` và có thể giới hạn giới hoặc tuổi |
| `ksk_groups` | Đoàn thuộc hợp đồng, ngày và địa điểm khám, bác sĩ trưởng đoàn và ghi chú |
| `ksk_members` | Người trong đoàn, hồ sơ bệnh nhân, gói cùng hợp đồng, thông tin từ danh sách và các trường khác hồ sơ |
| `ksk_admissions` | Một lần tiếp nhận duy nhất trên mỗi người trong đoàn, trỏ tới lượt khám. Lưu ngày giờ, người tiếp nhận và đơn giá gói tại thời điểm đó |
| `ksk_orders` | Liên kết mỗi chỉ định thuộc gói với lần tiếp nhận |

Các bảng gốc giữ cấu trúc hiện có. Hợp đồng và gói chỉ sửa ở trạng thái **Nháp**. Đoàn có thể chuẩn bị danh sách khi hợp đồng còn nháp và chỉ tiếp nhận khi hợp đồng **Đang thực hiện**. Bác sĩ trưởng đoàn là bác sĩ được giao các lượt mới. Quyền xem bệnh án đi theo phân công hiện hành.

Tệp Excel được xử lý trong bộ nhớ. Bước xác nhận tính lại kết quả xem trước trong giao dịch ghi để phát hiện thay đổi ở dữ liệu liên quan. Một số định danh khớp nhiều hồ sơ được báo **LỖI** để tránh chọn nhầm. Khi khớp đúng một hồ sơ, hệ thống nối hồ sơ đó và giữ dữ liệu hành chính gốc. Đối chiếu trong danh sách hiển thị những trường khác nhau. Giới và tuổi xét gói lấy từ danh sách của đoàn, tuổi tính theo ngày khám. Người được phân công cần kiểm tra sai khác trước khi tiếp nhận.

Cơ sở dữ liệu bảo đảm mỗi người có tối đa một lượt trong đoàn. Một lần bấm xử lý toàn bộ lựa chọn trong một giao dịch, gồm lượt khám, chỉ định, đơn giá gói và nhật ký. Quyền và phiên được kiểm lại trong giao dịch ghi. Quyền **Khám sức khỏe đoàn** bao gồm các màn hình KSK. Lễ tân và các vai chỉ làm nghiệp vụ khám hoặc thu tiền dùng các màn hình theo quyền hiện có.

## Tiền và báo cáo

- **Công nợ hợp đồng** là tổng đơn giá chốt của những người đã tiếp nhận theo hợp đồng. Với nhiều gói, cộng số người của từng gói nhân đơn giá gói đó. K1 theo dõi số phát sinh đến thời điểm xem. Xác nhận chuyển khoản và quyết toán thuộc đợt sau.
- **Báo cáo quản lý → Doanh thu** và bản Excel có cột **Gói KSK doanh nghiệp** trong kỳ có tiếp nhận. Gói được tính vào tổng phát sinh, doanh thu và chênh lệch thu – phát sinh theo ngày Việt Nam của thời điểm tiếp nhận. Phần **Lượt khám còn thiếu tiền** vẫn tính công nợ cá nhân. Chuyển trạng thái hợp đồng hoặc xử lý chuyên môn của lượt về sau giữ nguyên số phát sinh đã chốt.
- Chỉ định gói đi theo luồng chuyên môn, với đơn giá cá nhân bằng 0 trong bản ghi duyệt chỉ định và không sinh khoản phí cá nhân. Dịch vụ phát sinh ngoài gói tạo phí, hiện trong hàng chờ thu ngân và áp dụng các điều kiện kết thúc tài chính hiện hành. Với lượt chỉ có gói, thu ngân vẫn có thể **Kết thúc tài chính** sau khi bác sĩ hoàn tất chuyên môn.
- **Sổ thu tiền** chỉ đọc các giao dịch thu thực tế. Tiếp nhận đoàn không tạo giao dịch thu và không tạo phiếu thu cá nhân.

## Quay lui

Dừng ứng dụng và kiểm bản sao lưu trước khi quay lui. Dùng tài khoản quản trị CSDL của bộ cài trên PostgreSQL. Trên SQLite thử nghiệm, chọn đúng tệp CSDL qua cấu hình hiện có. Lệnh `python -m scripts.manage rollback-ksk` chỉ gỡ các bảng và chỉ mục của migration 023 và mục phiên bản tương ứng.

Nếu có dữ liệu trong bất kỳ bảng KSK nào hoặc đã cấp vai **Khám sức khỏe đoàn**, lệnh trả lỗi trước khi gỡ. Giữ lại CSDL khi lệnh từ chối. Bản phần mềm dùng migration 023 cần áp lại migration trước khi khởi động. Sau khi quay lui, kiểm phiên bản 022 và dữ liệu cũ trước khi mở lại bản phần mềm tương ứng.
