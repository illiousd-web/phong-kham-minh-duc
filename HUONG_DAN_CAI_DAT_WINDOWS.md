# Cài Phòng khám Minh Đức trên Windows

Bộ cài `CaiDat_PhongKhamMinhDuc.exe` dùng trên máy chủ Windows 11 64-bit của phòng khám. Chuẩn bị tài khoản Windows có quyền quản trị, Chrome hoặc Edge, kết nối Internet để bộ cài tải các thành phần cần thiết và IP nội bộ cố định theo [hướng dẫn chuẩn bị máy chủ](docs/CAI_DAT_TUNG_BUOC.md).

## Cài đặt lần đầu

1. Mở đường dẫn GitHub Actions do người phụ trách gửi. Ở cuối trang, tại **Artifacts**, tải **CaiDat_PhongKhamMinhDuc**. Nếu GitHub yêu cầu, đăng nhập bằng tài khoản có quyền vào kho mã.
2. Nhấp chuột phải vào tệp ZIP vừa tải, chọn **Extract All…** (Giải nén tất cả). Trong thư mục vừa giải nén, nhấp đúp **CaiDat_PhongKhamMinhDuc.exe**.
3. Bộ cài chưa ký số. Nếu hiện cảnh báo SmartScreen **Windows protected your PC**, kiểm tra lại tệp đã tải từ đúng đường dẫn được cung cấp rồi chọn **More info → Run anyway** (Thông tin thêm → Vẫn chạy). Nếu Windows không có nút **Run anyway**, dừng cài và báo người hỗ trợ.
4. Khi Windows hỏi quyền quản trị, chọn **Yes** (Có). Bấm **Tiếp** trong bộ cài. Đọc và trả lời các câu hỏi trong cửa sổ PowerShell. Giữ cửa sổ mở cho đến khi bộ cài báo kết quả.
5. Khi cài xong, mở **Phòng khám Minh Đức** trên Desktop hoặc tìm tên đó trong menu **Start**. Đăng nhập bằng tài khoản quản trị đã tạo khi cài.

Nếu bộ cài báo còn mục cần kiểm tra hoặc báo lỗi, xem thông báo và gửi nhật ký trong `C:\ProgramData\MinhDuc\nhatky` cho người hỗ trợ. Mở thư mục này bằng cách dán đường dẫn vào thanh địa chỉ File Explorer rồi nhấn Enter. Nếu lỗi xảy ra trước khi có nhật ký ở đó, tìm tệp `Setup Log*.txt` trong `%TEMP%`. Xem [hướng dẫn xử lý lỗi và cài máy trạm](docs/CAI_DAT_TUNG_BUOC.md).

## Cập nhật hoặc gỡ cài đặt

- **Cập nhật.** Chạy tệp `CaiDat_PhongKhamMinhDuc.exe` mới trên chính máy chủ đang cài. Bộ cài nhận diện bản cũ, chạy luồng cập nhật có sao lưu và giữ dữ liệu. Chọn thời điểm ít người dùng vì máy trạm sẽ tạm mất kết nối.
- **Gỡ cài đặt.** Mở **Settings → Apps → Installed apps** (Cài đặt → Ứng dụng → Ứng dụng đã cài đặt). Tìm **Phòng khám Minh Đức**, bấm dấu ba chấm rồi chọn **Uninstall** (Gỡ cài đặt). Bước này gỡ chương trình và hai lối tắt. Dữ liệu phòng khám, các bản sao lưu và cơ sở dữ liệu PostgreSQL được giữ lại.

## Sau khi mất điện

Khi có điện lại, bật máy chủ của phòng khám. Phần mềm tự kiểm tra dữ liệu sau khi máy khởi động. Bạn có thể mở phần mềm khi trang đăng nhập đã hiện.

- Nếu mọi thứ bình thường, phần mềm ghi kết quả vào nhật ký và không hiện thông báo.
- Nếu cần kiểm tra thêm, tài khoản **Quản trị** thấy cảnh báo khi đăng nhập. Trên màn hình chính của máy chủ cũng có tệp **CANH BAO DU LIEU - Phong kham Minh Duc.txt**. Bấm đúp để đọc.
- Gọi người hỗ trợ và gửi nội dung cảnh báo. Nếu cảnh báo ghi tên bản sao lưu đọc được, gửi cả tên đó để người hỗ trợ xem xét. Giữ nguyên dữ liệu và các bản sao lưu. Bạn không cần mở cửa sổ dòng lệnh.

Người hỗ trợ có thể xem chi tiết trong `C:\ProgramData\MinhDuc\nhatky\kiem-tra-sau-mat-dien.log`.

## Bản demo v0.3 chạy cục bộ bằng tệp BAT

Các bước dưới đây áp dụng cho bản demo v0.3 dùng dữ liệu giả lập trên một máy.

> Đây là phần mềm thử nghiệm trên **máy tính Windows**, chỉ sử dụng dữ liệu giả lập. Không phải phần mềm đã nghiệm thu sử dụng bệnh nhân thật. File `.bat` không chạy trên điện thoại Android.

### Bước 1. Chuẩn bị máy tính
- Windows 10/11 64-bit, có Chrome hoặc Edge.
- Python **3.12 64-bit** là lựa chọn dễ tương thích. Nếu đã có Python 3.11 hoặc 3.13 thì không cần cài lại.
- Cài Python từ <https://www.python.org/downloads/windows/>. Nếu trình cài đặt có lựa chọn **Add python.exe to PATH**, hãy chọn; nếu có **Python Launcher**, hãy cài.
- Mở **Command Prompt** (Win+R → `cmd`) và chạy `py --version`. Nếu báo không có `py`, thử `python --version`. Một trong hai lệnh phải nhận Python 3.11–3.13.

### Bước 2. Giải nén đúng chỗ
- Tải ZIP về máy, nhấp phải → **Extract All…** (Giải nén tất cả).
- Dùng thư mục gốc của repository sau khi clone hoặc giải nén bản tải từ GitHub; nơi này phải có quyền ghi.
- Mở thư mục này và **phải thấy cùng cấp** `START_WINDOWS.bat`, `requirements.txt`, `app` và `data`. Không nhấp chạy tệp `.bat` bên trong cửa sổ ZIP.

### Bước 3. Khởi động
- Nhấp đúp `START_WINDOWS.bat`. Lần đầu cần kết nối Internet để cài các thư viện vào `.venv` (máy có thể mất vài phút, phụ thuộc Internet).
- Cửa sổ dòng lệnh sẽ dừng ở `Uvicorn running on http://127.0.0.1:8000` khi máy chủ hoạt động; **giữ nguyên cửa sổ**.
- Mở Chrome/Edge trên **cùng máy** và gõ `http://127.0.0.1:8000` (đúng `http`, không phải `https`).
- Tài khoản `letan`, mật khẩu bạn nhập khi khởi động. Các tài khoản khác trong `README.md`.

### Bước 4. Thử chức năng
- Đăng nhập lễ tân → thêm bệnh nhân **giả lập** → tạo lượt khám và phân `bs_noi`.
- Đăng xuất → `bs_noi` → khám bệnh, tạo chỉ định, nhập đơn nháp, xuất phiếu khám/đơn nháp.
- Các PDF/Word có dấu thử nghiệm, không dùng kê đơn chính thức.

### Bước 5. Tắt và chạy lại
- Muốn tắt: chuyển về cửa sổ đen và nhấn `Ctrl+C` (chọn Y nếu được hỏi).
- Lần sau chỉ cần chạy `START_WINDOWS.bat`. Dữ liệu demo trong `data/minh_duc_demo.sqlite3` vẫn còn.

### Lỗi thường gặp

**Nhấp BAT không mở được hoặc cửa sổ đóng ngay:** mở thư mục phần mềm, gõ `cmd` vào thanh địa chỉ File Explorer và Enter; sau đó nhập `START_WINDOWS.bat`. Giữ cửa sổ để đọc lỗi.

**`py is not recognized` / `python was not found`:** cài Python 3.12; đóng mở lại CMD; chạy `py --version` hoặc `python --version`. Bộ khởi động mới nhận **cả `py` và `python`**.

**`No module named ...` / `pip install` lỗi:** bảo đảm Internet; mở CMD trong thư mục và nhập `.venv\Scripts\python.exe -m pip install -r requirements.txt`. Nếu mạng bị chặn bởi proxy, thử mạng khác.

**`Address already in use` / `WinError 10048`:** cổng 8000 đang có ứng dụng khác. Khi chạy uvicorn trực tiếp, cần đặt DEMO_PASSWORD trong môi trường trước. Đóng cửa sổ chạy cũ hoặc trong CMD chạy `.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001`; sau đó vào `http://127.0.0.1:8001`.

**Trình duyệt báo không kết nối được:** kiểm tra cửa sổ đen vẫn đang mở, dòng `Uvicorn running ...`; mở đúng địa chỉ `http://127.0.0.1:8000` trên máy đang chạy. Trên điện thoại `127.0.0.1` là điện thoại, **không phải máy tính**.

**Không giải nén được ZIP:** xác minh tải đủ và dùng Extract All/7-Zip; giải nén vào đường dẫn ngắn như `C:\MinhDucDemo`. Không chạy từ thư mục ZIP hoặc OneDrive đồng bộ bị khóa quyền ghi.

**Sai mật khẩu / không đăng nhập được:** dùng đúng tài khoản `letan`, mật khẩu bạn nhập khi khởi động (phân biệt chữ hoa/thường); không dùng bệnh nhân thật.

### Cách khởi động thủ công (nếu BAT vẫn lỗi)
Mở CMD trong thư mục `MinhDuc_Clinic_v0.3`:

```bat
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe scripts\run_demo.py
```

Nếu `python` không nhận nhưng `py` nhận, thay dòng đầu bằng `py -3.12 -m venv .venv` (hoặc đúng phiên bản đã cài).

### Ranh giới bảo mật
Phần mềm chỉ dùng cục bộ, dữ liệu giả lập. Không đổi `--host` sang `0.0.0.0`, không mở cổng ra mạng hay Internet và không nhập dữ liệu sức khỏe hoặc thông tin bệnh nhân thật. Để vận hành thật cần nghiệm thu nghiệp vụ y tế, an toàn thông tin, dữ liệu và pháp lý.
