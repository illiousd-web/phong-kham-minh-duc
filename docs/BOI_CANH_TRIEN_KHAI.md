# Bối cảnh triển khai thật — phòng khám Minh Đức

Chủ dự án (anh Tuấn) trả lời ngày 28/11/2026. Mọi thiết kế, bộ cài, kiểm thử phải bám các điều này.

## Phần cứng và mạng
- Máy chủ: 1 máy i3, RAM 8 GB, Windows 11.
- Máy trạm: Windows 7, Chrome 109, tối đa 10 máy dùng cùng lúc.
- Chạy trong mạng LAN, không cần Internet khi vận hành.
- Người dùng thường xuyên: 2–3 người.

## Ai cài, ai bảo trì
- Chủ dự án tự cài và bảo trì, **không rành máy tính**.
- Bộ cài phải tự chạy, lỗi báo bằng tiếng Việt dễ hiểu, **không bắt gõ lệnh**.

## Điện và mạng
- Mất mạng, mất điện: không thường xuyên.
- Mất mạng ngoài: không ảnh hưởng (phần mềm chạy LAN).
- Mất điện: có máy phát, 10–30 phút có điện lại. Máy chủ bị tắt đột ngột,
  nên khi khởi động lại phần mềm phải tự kiểm tra toàn vẹn dữ liệu.

## Thứ tự ưu tiên khi phải đánh đổi
1. Đúng tiền
2. Dễ dùng
3. Nhanh

## Ngày chạy thật
Chưa ấn định. Chỉ cài khi phần mềm làm xong, chạy ổn trên máy ảo, không còn lỗi.

## Quyết định đã chốt
- Chỉ mục CSDL cho H3 (`visits(created_at)`, phục vụ phần lọc lượt khám theo ngày còn quét toàn bảng sau PR #70) và H4 (`payments(visit_id)`): **đồng ý**, với điều kiện
  làm bằng migration riêng, chạy thử trên máy test trước (máy test = máy ảo GitHub CI, anh Tuấn xác nhận 28/11/2026), không đụng dữ liệu cũ.
