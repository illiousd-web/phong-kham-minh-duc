# Tiêu chí rà giao diện (RA_SOAT_UI)

Áp dụng cho mọi PR có sửa giao diện (UI-0b, UI-1…). Căn cứ: `docs/THIET_KE_UI.md` (chuẩn v2.1) và 27 mẫu trong `docs/ui-mau`.
Người làm PR tự kiểm trước khi nộp và ghi kết quả vào mô tả PR. Người rà kiểm lại bằng đúng danh sách này.

## Cách ghi
- Mỗi tiêu chí ghi **ĐẠT** hoặc **KHÔNG ĐẠT**, kèm số đo. Không có "đạt một phần". Chưa đo thì ghi "chưa đo" và nêu lý do.
- Số đo phải lấy bằng script hoặc trên ảnh Chromium 109. Không lấy số tự ước lượng.

## Tiêu chí
1. **Tương phản chữ ≥ 4,5:1** (chữ ≥ 24px, hoặc ≥ 18,6px đậm: ≥ 3:1). Đo mọi cặp chữ/nền thực tế trên trang, trên cả nền trắng và nền canvas.
2. **Viền ô nhập, chip trạng thái, biểu tượng mang nghĩa, chữ nút phụ, viền focus ≥ 3:1** trên từng loại nền.
3. **Cỡ chữ:** chữ nội dung ≥ 14px; 13px chỉ dùng cho nhãn phụ và chú thích; tiền và số ≥ 15px; không có chữ nào < 13px.
4. **Vùng bấm:** nút, tab, ô nhập, mục menu cao ≥ 44px; ở 390px nút rộng ≥ 88px, nhãn không quá 2 dòng; hai nút cạnh nhau cách nhau ≥ 8px. Liên kết nằm giữa câu chữ được miễn.
5. **Không cuộn ngang** ở 1366×768 và 390×844 (`scrollWidth` = `innerWidth`). Ở 390px, thanh điều hướng và thanh nút dính không che nội dung; cuộn đến cuối vẫn đọc trọn.
6. **Trạng thái luôn kèm chữ**, màu theo bảng ánh xạ mục 4 của THIET_KE_UI. Mỗi khu vực chỉ một nút chính; tối đa 3 mức nhấn.
7. **Không còn** `backdrop-filter`, gradient trang trí, hình trang trí, phông hay CSS/JS tải từ mạng. Kết quả grep phải bằng 0; chữ "gradient" chỉ được nằm trong dòng chú thích.
8. **Màu lấy từ token** `var(--…)`. Ghi vào PR số mã hex còn viết trực tiếp, trước và sau khi sửa.
9. **Có** `@media (prefers-reduced-motion: reduce)` tắt transition và animation.
10. **Không dùng** tính năng CSS/JS mà Chrome 109 chưa có, ví dụ CSS nesting, `color-mix()`.
11. **Focus thấy rõ** (viền xanh dương 3px). Phím: F2 vào ô tìm người bệnh; Enter **không bao giờ** xác nhận thu tiền, hủy, chốt hay hoàn tiền; Esc không đóng màn khi còn dữ liệu chưa lưu.
12. **Không bớt** trường, cột, trạng thái hay nút nào so với màn cũ. Liệt kê màn đã sửa và xác nhận từng màn.
13. Không yêu cầu ảnh bằng chứng; kiểm bằng test Chromium 109 (job browser-chromium-109). Ảnh chỉ dùng khi nghiệm thu giao diện theo yêu cầu chủ dự án.
14. **Bản in:** nền trắng, chữ đen, không bóng, không viền trang trí.
15. **PR giao diện không đụng** API, quyền, cách tính tiền, CSDL. Liệt kê tệp đã sửa để chứng minh.

## Số đo tham chiếu (token v2.1, đã đo)
Chữ chính/trắng 17,18:1 · chữ phụ/trắng 12,30:1 · trắng/nút chính 4,90:1 · xanh dương/trắng 5,46:1 · đỏ/trắng 6,57:1 · vàng trên nền vàng nhạt 5,37:1 · chữ thông tin trên nền thông tin 9,04:1 · viền ô nhập/trắng 3,56:1, trên canvas 3,33:1.

## Kết quả UI-6

Đối chiếu với `main` tại merge #89 (`6f307b4`).

| Tiêu chí | Kết quả |
|---|---|
| 1, 3 | **ĐẠT với mẫu đo UI-6.** Chromium 109 kiểm từng tiêu đề, mô tả và nút trong hộp xác nhận thay đổi chưa lưu ở 390 × 844. Cỡ chữ ≥14px và tương phản ≥4,5:1. Các cặp còn lại trên toàn bộ màn cũ chưa đo lại. |
| 2, 4 | Chưa đo đầy đủ mọi trạng thái. Các nút mới của hộp xác nhận và thông báo có kích thước tối thiểu 88 × 44px. Hàng nút xác nhận cách nhau 16px theo CSS. |
| 5 | **ĐẠT với mẫu đo UI-6.** Không tràn ngang ở 390 × 844 khi mở xác nhận từ hộp sửa dị ứng. Chưa đo đồng loạt các trang ở 1366 × 768. |
| 6 | **ĐẠT trên luồng tạo bệnh nhân.** Test giữ một POST khi gửi lặp, đọc được chữ “Đang lưu…” và lỗi HTTP 500, giữ giá trị đã gõ và thử lại khi kết nối phục hồi. Test phiên hết hạn giữ nội dung chẩn đoán sau khi đăng nhập lại và chỉ gửi khi bấm lưu lần nữa. Chưa rà hết nút của các mô-đun tự gửi yêu cầu. |
| 7, 9, 14 | Chưa rà lại toàn bộ chuyển động, tài nguyên và bản in. Thành phần UI-6 ẩn khi in và dùng tài nguyên đóng gói sẵn. |
| 8 | **ĐẠT với phần thay đổi.** Số mã hex trực tiếp trong ba tệp giao diện trước và sau đều là 23 (CSS 21, JS 2, HTML 0). |
| 10, 11, 13 | **ĐẠT với các luồng đã chạy trên Chromium 109.** Kiểm F2, Escape, Space, Enter tại nút xác nhận, trả focus, cảnh báo trước khi rời trang và cuộn hết nội dung dị ứng bằng End trên DOM do ứng dụng tạo. |
| 12 | Chưa rà hết 27 màn. Kiểm các luồng tiếp đón, phiếu khám và kết thúc tài chính trên ứng dụng. |
| 15 | **ĐẠT.** Thay đổi giới hạn ở `app/static/app.js`, `app/static/styles.css`, `app/static/index.html`, tài liệu rà này và kiểm thử trình duyệt. |
