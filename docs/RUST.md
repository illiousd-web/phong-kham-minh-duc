# Chạy đối chiếu Rust

`app/rust_core.py` chọn chế độ riêng cho từng hàm khi nạp mô-đun. Định dạng ngày `show_day` chỉ hỗ trợ chạy đối chiếu. Mặc định hoặc khi đặt `MINHDUC_RUST_SHOW_DAY=0`, ứng dụng dùng Python. Giá trị `shadow` chạy thêm Rust và vẫn trả kết quả Python. Giá trị `1` được báo là cấu hình không hợp lệ và ứng dụng dùng Python. Công tắc BMI `MINHDUC_RUST_CORE` giữ hành vi đã có.

Khi chủ dự án duyệt chạy đối chiếu, thêm `MINHDUC_RUST_SHOW_DAY=shadow` vào cấu hình dịch vụ rồi khởi động lại. Mục `show_day` trong `logs/rust-doi-chieu.json` ghi số lần gọi, số lệch và số lỗi của hàm. Tệp số đếm và cảnh báo chỉ ghi tên hàm, loại lỗi và số đếm. Khi kết thúc thử nghiệm, xóa dòng công tắc và khởi động lại dịch vụ.

Python tiếp tục chuyển mốc giờ sang ngày Việt Nam và xử lý giá trị đầu vào trước khi đối chiếu. Rust chỉ đổi cách trình bày tiền tố ngày đã chuẩn hóa. Chữ số Unicode theo bảng của chính Python đang chạy. Văn bản không khớp được giữ nguyên, chuỗi rỗng hiển thị dấu gạch dài. Biên dịch extension bằng toolchain trong `rust/minhduc_core/rust-toolchain.toml` và cài wheel trước khi chạy `python -m pytest tests/test_r2a_show_day.py -q` để thực thi ca đối chiếu native.

Xem phạm vi kiểm kê và điều kiện đổi mặc định trong [kế hoạch Rust](KE_HOACH_RUST.md).

## Ngày và tuổi ở R2-B

| Hàm | Công tắc | Phần đối chiếu |
|---|---|---|
| Định dạng ngày `show_day` | `MINHDUC_RUST_SHOW_DAY` | Đổi thứ tự hiển thị ngày sau khi Python xử lý múi giờ |
| Chuẩn hóa ngày `parse_day` | `MINHDUC_RUST_PARSE_DAY` | Kiểm cú pháp, ngày hợp lệ theo lịch Gregory và chuyển sang ISO |
| Tuổi lấy mẫu M5 `age_at` | `MINHDUC_RUST_M5_AGE_AT` | Tuổi theo tháng tại ngày lấy mẫu theo giờ Việt Nam |
| Tuổi khám Mẫu 03 `age_at` | `MINHDUC_RUST_MAU03_AGE_AT` | Tuổi theo năm tại ngày khám |

Mỗi công tắc trên mặc định tắt và chỉ nhận `shadow` để đối chiếu. Kết quả Python được dùng ngay cả khi Rust trả khác hoặc báo lỗi. Hai hàm tuổi dùng hai phép tính riêng. Python chuẩn hóa ngày và dấu thời gian cho hai hàm tuổi, giữ nguyên lỗi khi đầu vào sai và mã 422 của M5 khi sinh sau lấy mẫu. Trong shadow, đầu vào Python từ chối trước khi có kết quả vẫn theo đường lỗi hiện có. Test so kiểu lỗi riêng cho các đầu vào đó.

KIEM_TRA có một dòng cho mỗi công tắc, kể cả BMI. Dòng ghi trạng thái, số lần gọi, số lệch và số lỗi Rust. Dòng shadow có nhãn **CẢNH BÁO** khi số lệch hoặc số lỗi khác 0. Cảnh báo này vẫn được tính vào các mục đạt cổng sức khỏe. Khi tắt, dòng vẫn nhắc nếu số đếm lịch sử có lệch hoặc lỗi. Nhật ký không chứa ngày sinh, ngày khám hay giá trị so sánh.

Job `windows-build-exe` dùng wheel vừa dựng để chạy test native bắt buộc cho bốn hàm ngày. Bước này in số đếm và báo lỗi nếu extension thiếu. Khi thử cục bộ với wheel đã cài, chạy `MINHDUC_REQUIRE_NATIVE_DATE_TESTS=1 python -m pytest tests/test_r2b_rust_dates.py -q -s` trên shell tương thích cú pháp này.

## Số xét nghiệm M5 ở R2-C

| Hàm | Công tắc shadow |
|---|---|
| `number` | `MINHDUC_RUST_M5_NUMBER` |
| `rounded_number` | `MINHDUC_RUST_M5_ROUNDED_NUMBER` |
| `display_number` | `MINHDUC_RUST_M5_DISPLAY_NUMBER` |
| `strict_upper` | `MINHDUC_RUST_M5_STRICT_UPPER` |

Bốn công tắc mặc định tắt. Giá trị `shadow` chạy đối chiếu và giữ đầu ra Python. Với kết quả Decimal, đối chiếu cả dấu, chữ số và số mũ để phát hiện lệch dấu 0 hoặc số chữ số hiển thị. KIEM_TRA ghi từng dòng với số đếm và nhãn CẢNH BÁO khi chỉ có lệch hoặc lỗi shadow.

Giới hạn trị tuyệt đối `1e15` dùng giá trị Decimal chính xác sau khi chủ đầu tư duyệt sửa R2-C. Python vẫn dùng `ROUND_HALF_UP`, làm tròn đúng nửa ra xa 0 và hiển thị dấu phẩy. Rust dùng bộ phân tích của Decimal để giữ ngữ pháp đầu vào Python, kiểm hệ số và số mũ chính xác, và làm tròn bằng số nguyên cho 0–8 chữ số của cấu hình M5 thông thường. Với scale hoặc ngữ cảnh Decimal khác, dùng bản sao ngữ cảnh Python để bảo toàn hành vi và tránh thay đổi cờ của lần gọi chính.

Bước Windows dựng wheel trước khi chạy `tests/test_r2c_m5_native.py` với `MINHDUC_REQUIRE_NATIVE_M5_TESTS=1`. Bộ kiểm in số ca và số đếm từng hàm. Thiếu extension làm test thất bại.

## Chuẩn hóa tên và hàm lượng thuốc ở R2-D

| Hàm | Công tắc |
|---|---|
| `m6.fold` | `MINHDUC_RUST_M6_FOLD` |
| `m6.norm_strength` | `MINHDUC_RUST_M6_NORM_STRENGTH` |

Hai công tắc mặc định tắt, chỉ nhận `shadow` để chạy đối chiếu. Trong shadow, ứng dụng luôn trả kết quả Python. KIEM_TRA ghi trạng thái và số đếm của từng hàm, báo **CẢNH BÁO** khi lệch hoặc lỗi. Nhật ký chỉ lưu số đếm và loại lỗi.

`fold` dùng chữ thường theo Unicode, đổi đ thành d, chuẩn hóa NFD và bỏ dấu có lớp tổ hợp khác 0. Sau quyết định R2-D, hàm cũng bỏ các ký tự định dạng Unicode `Cf`, Combining Grapheme Joiner và variation selector. Khoảng trắng, gồm NBSP, được gom thành dấu cách thường. `norm_strength` bỏ khoảng trắng và đổi dấu phẩy thành chấm, giữ nguyên cách viết đơn vị. Hai đường dùng chung bảng Unicode từ CPython đang chạy, kể cả quy tắc viết thường phụ thuộc ngữ cảnh. Rust tự lọc ký tự và ghép kết quả.

Job Windows chạy test native bắt buộc từ wheel vừa dựng và in số đếm cho từng hàm. Chạy tại chỗ bằng `MINHDUC_REQUIRE_NATIVE_M6_TESTS=1 python -m pytest tests/test_r2d_m6_native.py -q -s` sau khi cài wheel.

## Cờ xét nghiệm M5 ở R2-E

`MINHDUC_RUST_M5_EVALUATE` mặc định tắt. Khi đặt `shadow`, ứng dụng trả kết quả Python và đối chiếu cả dòng tham chiếu, chữ hiển thị và cờ. Rust dùng lại các hàm số R2-C trong bản sao context Decimal. KIEM_TRA báo CẢNH BÁO khi có lệch hoặc lỗi.

Cận thông thường bao gồm hai đầu sau làm tròn. Với biểu thức `< x`, giá trị đã làm tròn bằng hoặc lớn hơn x sẽ có cờ H. Dòng đúng giới ưu tiên hơn dòng chung trong số các dòng phù hợp tuổi. Khi thiếu tuổi chỉ dùng dòng không giới hạn tuổi.

Sau khi cài wheel vừa dựng, chạy `python -m pytest tests/test_r2e_native.py -q -s`. Bước Windows dùng cùng lệnh và in số đếm đối chiếu.

## Tuổi theo tháng ở R2-F

`administrative.months_old` giữ cách tính hiện hành. Ví dụ sinh 31/01, tính đến 28/02 vẫn là 0 tháng vì ngày trong tháng chưa đến 31. Python đọc đồng hồ một lần nếu thiếu mốc tính, lấy ngày ở Việt Nam và chuyển hai ngày đã chuẩn hóa cho cả hai phép tính. Rust chỉ nhận ngày sinh và ngày tính, không đọc đồng hồ.

Công tắc `MINHDUC_RUST_MONTHS_OLD` mặc định tắt. Chế độ `shadow` luôn trả tuổi Python. KIEM_TRA ghi số đếm và báo **CẢNH BÁO** khi có lệch/lỗi, không ghi ngày sinh hay ngày tính.

Job Windows dùng wheel vừa dựng để chạy kiểm thử native bắt buộc và in số đếm. Chạy tại chỗ bằng `MINHDUC_REQUIRE_NATIVE_MONTHS_OLD_TESTS=1 python -m pytest tests/test_r2f_months_old_native.py -q -s` sau khi cài wheel.

### Chuẩn hóa khóa danh mục thuốc đã lưu

`python -m scripts.manage normalize-drug-keys` chạy lại phép chuẩn hóa trong CSDL của môi trường quản trị. Gộp thuốc, đổi tên, hàm lượng hoặc trạng thái thực hiện chuẩn hóa trong cùng giao dịch. KIEM_TRA đếm nhóm trùng hoặc dòng lệch của thuốc đang dùng và hướng dẫn xử lý. Hậu tố theo ID dành cho thuốc inactive hoặc đã gộp khi cần tránh va chạm khóa duy nhất.

Đường lùi là quay lui toàn bộ bản cập nhật bằng CAP_NHAT, phục hồi CSDL và mã ứng dụng cũ cùng lúc. Nhật ký lưu bốn khóa trước và sau để đối chiếu.
