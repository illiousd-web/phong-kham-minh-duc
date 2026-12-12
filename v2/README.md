# V2-0A · Khung máy chủ thử nghiệm

**Chưa thay thế bản cũ.** Workspace này độc lập. Không kết nối vào CSDL đang vận hành. Chưa có TLS, nghiệp vụ hoặc ứng dụng máy trạm.

Dùng Rust stable từ 1.88 với rustfmt và clippy, PostgreSQL trên cùng máy. Tạo CSDL rỗng riêng tên `minhduc_v2` và tài khoản chỉ có quyền trong CSDL này. Cấp URL kết nối cục bộ qua biến môi trường `V2_DATABASE_URL`, không ghi vào Git hay nhật ký. Từ thư mục `v2/` chạy lần lượt

```sh
cargo run --locked -p api -- migrate
cargo run --locked -p api
```

Mở `http://127.0.0.1:8082/api/v2/health`. Chỉ thử với dữ liệu giả. Xem [quy ước và kiểm thử](docs/KHUNG.md) cùng [kiểm kê bản cũ](../docs/KIEN_TRUC_RUST_WINUI.md).
