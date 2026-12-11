# Chạy đối chiếu Rust

`app/rust_core.py` chọn chế độ riêng cho từng hàm khi nạp mô-đun. Định dạng ngày `show_day` chỉ hỗ trợ chạy đối chiếu. Mặc định hoặc khi đặt `MINHDUC_RUST_SHOW_DAY=0`, ứng dụng dùng Python. Giá trị `shadow` chạy thêm Rust và vẫn trả kết quả Python. Giá trị `1` được báo là cấu hình không hợp lệ và ứng dụng dùng Python. Công tắc BMI `MINHDUC_RUST_CORE` giữ hành vi đã có.

Khi chủ dự án duyệt chạy đối chiếu, thêm `MINHDUC_RUST_SHOW_DAY=shadow` vào cấu hình dịch vụ rồi khởi động lại. Mục `show_day` trong `logs/rust-doi-chieu.json` ghi số lần gọi, số lệch và số lỗi của hàm. Tệp số đếm và cảnh báo chỉ ghi tên hàm, loại lỗi và số đếm. Khi kết thúc thử nghiệm, xóa dòng công tắc và khởi động lại dịch vụ.

Python tiếp tục chuyển mốc giờ sang ngày Việt Nam và xử lý giá trị đầu vào trước khi đối chiếu. Rust chỉ đổi cách trình bày tiền tố ngày đã chuẩn hóa. Chữ số Unicode theo bảng của chính Python đang chạy. Văn bản không khớp được giữ nguyên, chuỗi rỗng hiển thị dấu gạch dài. Biên dịch extension bằng toolchain trong `rust/minhduc_core/rust-toolchain.toml` và cài wheel trước khi chạy `python -m pytest tests/test_r2a_show_day.py -q` để thực thi ca đối chiếu native.

Xem phạm vi kiểm kê và điều kiện đổi mặc định trong [kế hoạch Rust](KE_HOACH_RUST.md).
