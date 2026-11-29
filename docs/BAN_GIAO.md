# Gói bàn giao — đưa phần mềm Minh Đức vào dùng thật

Tài liệu cho **người cài và bảo trì (anh Tuấn)**. In ra giấy, tích từng ô. Không cần mở cửa sổ dòng lệnh hay tự gõ câu lệnh; chỉ trả lời câu hỏi của bộ cài (gõ **C**/**K**, nhập tên và mật khẩu).
Bối cảnh máy móc và các quyết định đã chốt: [BOI_CANH_TRIEN_KHAI.md](BOI_CANH_TRIEN_KHAI.md).

Tài liệu này **không thay** các hướng dẫn chi tiết. Nó gom thứ tự việc và chỉ tới đúng hướng dẫn:
- Cài bằng `.exe`, cập nhật, gỡ, sau mất điện: [HUONG_DAN_CAI_DAT_WINDOWS.md](../HUONG_DAN_CAI_DAT_WINDOWS.md)
- Chuẩn bị máy, máy trạm Windows 7, xử lý lỗi, nghiệm thu sau cài: [CAI_DAT_TUNG_BUOC.md](CAI_DAT_TUNG_BUOC.md)
- Dùng phần mềm theo từng vai trò: [HUONG_DAN_SU_DUNG.md](HUONG_DAN_SU_DUNG.md)

---

## 1. Chỉ cài thật khi đủ cả 4 điều kiện

- [ ] Các đợt sửa còn lại (R2b) đã merge, CI xanh hết.
- [ ] Đã thử một buổi với người dùng thật trên bản demo: 1 bác sĩ, 1 lễ tân, 1 dược, 1 thu ngân, có máy Windows 7.
- [ ] Đã chuẩn bị đủ dữ liệu thật ở mục 2.
- [ ] Chọn được một ngày vắng khách (ví dụ chiều Chủ nhật), có ít nhất 3 tiếng.

Thiếu một điều kiện thì **dời ngày**, không cài thử trên máy chủ thật.

---

## 2. Chuẩn bị trước ngày cài (làm trên giấy hoặc Excel)

- [ ] **Giữ IP máy chủ** trên modem (DHCP Reservation). Cách làm: mục 1 của CAI_DAT_TUNG_BUOC.
- [ ] **USB riêng** để cất khóa sao lưu `backup.key` và khóa chứng chỉ `ca.key`. Cất USB tách khỏi máy chủ.
- [ ] **Thông tin phòng khám** in trên phiếu: tên, cơ quan chủ quản, địa chỉ, điện thoại, email.
- [ ] **Danh sách nhân viên**: họ tên, tên đăng nhập, vai trò (lễ tân, bác sĩ, kỹ thuật viên, điều dưỡng, dược, **chủ kho thuốc**, thu ngân, quản lý, quản trị). Người kiêm hai việc ghi cả hai vai. Người nhập kho có giá nhập phải có vai **Chủ kho thuốc** (chỉ vai Dược thì không nhập được giá).
- [ ] **Ảnh chữ ký** của từng người ký phiếu (bác sĩ, người ký kết quả xét nghiệm…): ảnh PNG hoặc JPG, nền trắng, dưới 300 KB.
- [ ] **Bảng giá dịch vụ** điền theo mẫu `BANG_GIA.xlsx` (lấy bằng nút **Tải tệp mẫu** ở **Quản lý → Nhập bảng giá**; cột Mã để trống thì phần mềm tự cấp): tên, nhóm (Khám, Xét nghiệm, Siêu âm, X-quang, Điện tim, Thủ thuật), giá. Dịch vụ do thu ngân tự nhập giá thì **để trống** ô giá, không ghi 0.
- [ ] **Danh mục thuốc**: tên, hàm lượng, đơn vị bán, đơn vị quy đổi (ví dụ vỉ = 10 viên), giá bán.
- [ ] **Tồn kho đầu** theo **từng lô**, đếm thực tế vào ngày cài: thuốc, số lô, hạn dùng, số lượng, giá nhập, VAT, nhà cung cấp, số và ngày hóa đơn.

---

## 3. Ngày cài — danh sách kiểm (in trang này)

| # | Việc | Ghi chú | Xong |
|---|---|---|---|
| 1 | Tải `.exe` mới nhất theo đường dẫn người hỗ trợ gửi | Giải nén ZIP | [ ] |
| 2 | Chạy `CaiDat_PhongKhamMinhDuc.exe` trên máy chủ | Cảnh báo xanh: **More info → Run anyway**. Hỏi quyền: **Yes**. Bấm **Tiếp** | [ ] |
| 3 | Trả lời câu hỏi, chờ đến khi cửa sổ báo **HOÀN TẤT** | 15–30 phút, không tắt cửa sổ. **HOÀN TẤT vẫn có thể kèm dòng KHÔNG ĐẠT**: đọc hết, chụp màn hình | [ ] |
| 4 | Ghi ra giấy: địa chỉ `https://IP:8443` và **8 ký tự vân tay** | | [ ] |
| 5 | Mở `C:\ProgramData\MinhDuc\quantri`, chép `backup.key` và `ca.key` sang USB, cất USB đi | Bắt buộc | [ ] |
| 6 | Bấm biểu tượng **Phòng khám Minh Đức** trên màn hình, đăng nhập quản trị | | [ ] |
| 7 | Bấm đúp `C:\MinhDuc\deploy\windows\KIEM_TRA.bat`, đọc tệp báo cáo trên Desktop | Máy mới cài: *Sao lưu* báo "mới có 1 bản" là bình thường | [ ] |
| 8 | Chép thư mục `C:\MinhDuc-ChiaSe` sang USB riêng; trên từng máy trạm bấm đúp `CAI_MAY_TRAM.bat`, so vân tay | Mục 4 và 4a của CAI_DAT_TUNG_BUOC | [ ] |
| 9 | Nhập dữ liệu thật **theo đúng thứ tự ở mục 4** | | [ ] |
| 10 | Mỗi vai đăng nhập thử bằng tài khoản của mình | Đổi mật khẩu bằng nút **Đổi mật khẩu** | [ ] |
| 11 | Quản trị mở **Cài đặt → Ảnh chữ ký**, xem lại ảnh từng người; mở thử một phiếu in mẫu nếu có | **Không tạo bệnh nhân, lượt khám, phiếu thu hay phiếu kho để thử** trên máy thật: những thứ này không xóa được. Việc in thử phiếu có chữ ký làm ở buổi thử với người dùng (mục 1) | [ ] |
| 12 | Tắt hẳn máy chủ rồi bật lại, **không** đăng nhập Windows; từ máy trạm vẫn mở được phần mềm | Thử luôn việc tự kiểm tra sau khi bật máy | [ ] |
| 13 | Để máy chủ bật qua **20:00** để sao lưu tự chạy | | [ ] |
| 14 | Sáng hôm sau chạy lại `KIEM_TRA.bat`, gửi tệp báo cáo cho người hỗ trợ | | [ ] |

Sau 3 đêm, làm tiếp danh sách nghiệm thu ở mục 9 của CAI_DAT_TUNG_BUOC.

---

## 4. Thứ tự nhập dữ liệu thật

Theo đúng thứ tự này, vì việc sau dùng kết quả của việc trước.

1. **Cài đặt → Thông tin phòng khám** (quản trị). Phiếu in lấy thông tin từ đây.
2. **Quản trị → Tài khoản**: tạo từng nhân viên, đánh dấu đúng vai. Không dùng chung tài khoản.
3. **Cài đặt → Ảnh chữ ký**: chọn đúng tài khoản rồi tải ảnh.
4. **Quản lý → Nhập bảng giá**: tải tệp Excel, bấm **Xem trước**, sửa hết dòng **LỖI**, rồi mới **Xác nhận**.
5. **Quản lý → Danh mục**: thêm thuốc, đơn vị quy đổi, giá bán.
6. **Nhà thuốc → Nhập lô** (tài khoản có vai Chủ kho thuốc): nhập **tồn đầu** từng lô, có giá nhập và hóa đơn. Lô đã hết hạn **không** nhập (phần mềm chặn). **Đối chiếu từng dòng với bảng đếm trước khi bấm Lưu**: phiếu nhập đã lưu không xóa được.
7. **Cài đặt → Chức năng phụ**: để mặc định, trừ khi phòng khám đã quyết khác (ứng trước tiền đang tắt, thuốc kiểm soát đang bật).

Xong bước 6, mở **Quản lý → Báo cáo**, xem tồn kho. Đối chiếu với bảng đếm thực tế ở mục 2 trước khi mở cửa đón bệnh nhân.

---

## 5. Tuần đầu: chạy song song với sổ giấy

- Giữ **sổ giấy và cách thu tiền cũ** song song trong **1 tuần**.
- Cuối mỗi ngày, quản lý mở **Báo cáo** và đối chiếu:
  - menu **Báo cáo quản lý → Sổ thu tiền** với tiền mặt thực thu;
  - **Quản lý → Báo cáo**, phần tồn kho của 5 thuốc bán chạy, với đếm thực tế.
- Ghi mọi số lệch vào sổ, kể cả lệch nhỏ, để thấy được lệch nhỏ có cộng dồn hay không.
- **Lệch nhỏ, không tính là lệch:** lệch tiền **dưới 10.000 đồng**; hoặc lệch kho **1 đơn vị** của một thuốc (1 viên hoặc 1 hộp, tùy đơn vị của thuốc đó).
- **Tính là lệch:** lệch tiền **từ 10.000 đồng trở lên**; hoặc lệch kho **từ 2 đơn vị trở lên**. Gửi người hỗ trợ ngay trong ngày, và **đếm lại số ngày từ 0**.
- **Bỏ sổ giấy** khi đủ **3 ngày làm việc liền** không có lệch nào được tính là lệch.

(Chủ dự án chốt tiêu chí này ngày 29/11/2026.)

---

## 6. Khi có sự cố nặng (đường lùi)

- **Không gỡ cài, không xóa thư mục, không cài lại** khi chưa hỏi người hỗ trợ. Gỡ cài vẫn giữ dữ liệu, nhưng không giải quyết được lỗi.
- Trong lúc chờ: quay về **sổ giấy** (tuần đầu vẫn đang chạy song song nên không gián đoạn việc khám).
- Chạy `KIEM_TRA.bat`, gửi tệp báo cáo và thư mục `C:\ProgramData\MinhDuc\nhatky` cho người hỗ trợ.
- Mất điện: bật máy lại, làm theo mục **Sau khi mất điện** của HUONG_DAN_CAI_DAT_WINDOWS.
- Cập nhật lỗi: bộ cập nhật thường **tự quay về bản cũ** và khôi phục dữ liệu như trước khi cập nhật (báo **ĐÃ QUAY VỀ BẢN CŨ**). Nếu báo **quay lui không thành công**: không thao tác gì thêm, gọi người hỗ trợ ngay.

---

## 7. Lưu ý về dung lượng máy chủ

- **Không chép ảnh DICOM, ảnh X-quang, thư mục ảnh của máy chụp lên máy chủ.** Ảnh vẫn lưu trên máy siêu âm và máy X-quang như hiện nay. Ổ SSD 256 GB của máy chủ dành cho cơ sở dữ liệu và **14 bản sao lưu**.
- Không cài thêm phần mềm khác lên máy chủ. Không tắt Defender hay tường lửa.
- **Không có bản sao lưu ngoài máy chủ** (quyết định của phòng khám): nếu máy chủ hỏng hoặc bị mất thì mất toàn bộ dữ liệu. Nếu muốn giảm rủi ro này, cách rẻ nhất là thêm một ổ USB sao lưu định kỳ; cần quyết định riêng.

---

## 8. Việc của nhóm sau khi nghiệm thu xong

Khi anh Tuấn chốt **nghiệm thu, dùng thật**, nhóm làm một PR nhỏ:
- bỏ các dòng cảnh báo bản thử nghiệm, chỉ nhập dữ liệu giả lập ở đầu HUONG_DAN_SU_DUNG.md và CAI_DAT_TUNG_BUOC.md;
- ghi ngày dùng thật, phiên bản đã cài vào BOI_CANH_TRIEN_KHAI.md.
