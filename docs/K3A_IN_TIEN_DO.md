# K3a — In, theo dõi và trả kết quả khám sức khỏe đoàn

## In và quét

Mỗi lần tải tạo một PDF theo loại giấy và phạm vi đã chọn. Người tiếp theo bắt đầu trên trang mới, kể cả khi hồ sơ trước đó dài nhiều trang. Phần mềm tạo nội dung từng người với một bộ dàn trang dùng chung cho PDF đầu ra. Tệp tạm được đóng và xóa khi trả xong hoặc khi tạo lỗi.

QR của phiếu chỉ dẫn và Mẫu 03 ghi tay dùng bộ mã hóa ngoại tuyến có sẵn của ReportLab. Dữ liệu QR là mã mà ô **Mã người khám** nhận. Thông thường đó là mã người bệnh. Nếu danh sách cũ thiếu mã hoặc trùng với mã nhân viên của người khác, QR mang mã nội bộ chỉ đến đúng một người trong đoàn. Phần mềm kiểm tra quyền và đoàn kể cả khi quét mã.

Phiếu chỉ dẫn lấy dịch vụ của gói theo giới và tuổi ở ngày khám. Mẫu 03 ghi tay dùng hành chính đã lưu hoặc hành chính điền sẵn từ danh sách và hồ sơ bệnh nhân. Số giấy để trống cho tới khi người dùng mở hồ sơ Mẫu 03. Mẫu dành cho người từ đủ 18 tuổi. Cuối PDF liệt kê trường hợp chưa in. Bản kết quả chỉ in hồ sơ có chữ ký kết luận hợp lệ và đang khóa.

## Tiến độ và bàn giao

| Chỉ số | Cách đếm |
|---|---|
| Tổng, vắng, đã tiếp nhận | Danh sách đoàn, trạng thái vắng đang bật, lần tiếp nhận của từng người |
| Có kết quả xét nghiệm | Có ít nhất một chỉ định xét nghiệm đã duyệt kèm nội dung hoặc tệp kết quả |
| Đã nhập I, II, III | Có dữ liệu đã lưu ở phần I, ít nhất một mục phần II, phần III tương ứng với lý do khám |
| Đã ký kết luận | Chữ ký IV hợp lệ và hồ sơ đang khóa |
| Đã trả kết quả | Đã ghi nhận bàn giao |
| Chưa trả | Đã ký và khóa kết luận, đang chờ ghi nhận bàn giao |

Bảng đếm dùng truy vấn gộp theo đoàn. Danh sách mở từ từng số dùng cùng điều kiện. Nhân viên có quyền **Khám sức khỏe đoàn**, quản lý và quản trị dùng đầy đủ chức năng K3a. Bác sĩ xem tiến độ của đoàn được phân công khám hoặc kết luận trên Mẫu 03.

Tiếp nhận cả đoàn bỏ qua người vắng. Đánh dấu và bỏ vắng thực hiện trước khi tiếp nhận. Trả theo đoàn ghi cho hồ sơ đã ký, đã khóa và đang chờ trả. Khi chọn từng người, phần mềm báo lỗi nếu có hồ sơ chưa đủ điều kiện. Gửi lại thao tác trả cho người đã ghi nhận giữ nguyên dữ liệu bàn giao lần đầu. Những lần thay đổi trạng thái vắng và lần ghi nhận trả được lưu trong nhật ký.

## Báo cáo doanh nghiệp

Bảng **Biểu mẫu 2** dùng các cột ngày tháng năm, số khám sức khỏe định kỳ nam/nữ, tổng cộng và các loại I–V. Bảng **Theo giới** triển khai số phân loại I–V và số chưa phân loại cho từng giới. Hồ sơ đã tiếp nhận hoặc đã ký kết luận được tính vào số người khám. Chỉ kết luận hợp lệ đang khóa được tính vào phân loại. Nhóm giới **Khác** hiện riêng khi có số liệu. Báo cáo hợp đồng tổng hợp theo ngày khám. Nếu một người có mặt ở nhiều đoàn cùng ngày, hệ thống đếm một lần và ưu tiên kết luận đã ký gần nhất. [Biểu mẫu 2, Phụ lục 2, Thông tư 19/2016/TT-BYT](https://datafiles.chinhphu.vn/cpp/files/vbpq/2016/10/19-byt.signed.pdf)

Bảng chuyên khoa đếm số người có mức III, IV hoặc V tại từng mục khám trong hồ sơ đã ký. Tùy chọn **Kèm danh sách từng người (theo thỏa thuận hợp đồng)** mặc định tắt. Khi bật, phần chi tiết gồm ngày khám, họ tên, mã người bệnh, giới và loại sức khỏe.

## Nâng cấp và quay lui

Migration 025 chạy sau 024 trên SQLite và PostgreSQL. Bản SQLite áp khi khởi động. Bộ cài LAN áp bằng tài khoản chủ sở hữu CSDL. Hai bảng mới lưu trạng thái vắng và thông tin bàn giao.

Dừng ứng dụng và kiểm bản sao lưu trước khi dùng `python -m scripts.manage rollback-ksk-k3a`. Trên LAN chạy bằng tài khoản chủ sở hữu CSDL. Trên SQLite chọn đúng tệp CSDL thử nghiệm. Lệnh từ chối khi đã có dữ liệu K3a, kể cả trường hợp đã ghi nhật ký đánh dấu rồi bỏ vắng. Kiểm mốc 024 trước khi chạy lại phiên bản ứng dụng tương ứng.

## Kiểm thử

`tests/test_ksk_k3a.py` và `lan_tests/test_ksk_k3a.py` dùng hồ sơ giả lập. Trên Linux, cài `zbar-tools` để giải mã độc lập QR từ trang PDF. Ca trình duyệt chạy qua HTTPS ở 1366px và 390px. CI lưu PNG trong thư mục `k3a/` của artifact `chromium-109-evidence`. Số đo in đoàn 300 người và lệnh đo lại nằm trong [HIEU_NANG.md](HIEU_NANG.md).
