# THIẾT KẾ UI — chuẩn v2.1 (Phòng khám Minh Đức)

Bản thiết kế lại toàn bộ UI. Trưởng nhóm: Claude. Ngày 01/12/2026.
Đầu vào: AGENTS.md (chuẩn v2), hệ thiết kế UI UX Pro Max (Rin chạy, đã hiệu chỉnh), Impeccable audit baseline 11/20, ảnh mẫu KH_ThuNgan và KH_Kham, 5 khung phác thảo 390px.
Đã đối chiếu với main c7a6688: so với c1f0f25, phần UI chỉ khác 4 dòng (thêm ksk-billing.js và 3 rule CSS cho màn quyết toán); docs/ui-mau không đổi.

**Nguyên tắc gốc: đổi cách trình bày, không bớt thông tin.** Mọi trường, cột, trạng thái và nút đang có trên màn hiện tại đều phải còn sau khi sửa. Không thêm phụ thuộc mạng: không CDN, không phông, không script hay CSS tải từ ngoài. Phần mềm phải chạy được khi mất internet, chỉ cần mạng LAN.

## 0. Hướng chọn

**Trau chuốt v2, không thay phong cách.** Theo Impeccable thì đây là "refinement": giữ nhận diện, bố cục, luồng việc và chữ của mẫu; chỉ bỏ những gì lệch chuẩn và gây khó đọc.
Mode: **Operate**, tức người dùng vào để làm việc. Ưu tiên theo thứ tự: đọc nhanh, nhất quán, đúng tiền. Không trang trí.
UI UX Pro Max: lấy phong cách "Data-Dense Dashboard" (dày dữ liệu, ít trang trí, chuyển động tối thiểu) và thang khoảng cách. Loại bảng màu, phông và mẫu trang của tool vì trái chuẩn v2 và trái yêu cầu offline.

## 1. Quyết định đã chốt (đổi so với v2)

| # | Quyết định | Lý do |
|---|---|---|
| Q1 | **Bỏ toàn bộ hiệu ứng kính (backdrop-filter)** ở mọi màn, kể cả header/nav. Mọi mặt nền đặc. | Máy trạm Windows 7 + Chrome 109 vẽ blur nhiều lớp rất tốn. Kính làm chữ khó đọc. Nếu chỉ giữ ở header thì vẫn có 2 cách vẽ song song, khó kiểm. |
| Q2 | **Nền trang đặc #F3F9F6.** Bỏ mọi gradient pastel, radial-gradient, nền kem, hình trang trí (hình răng cưa trên thẻ người bệnh, thẻ tiền). | Audit P2/P3: 44 cảnh báo nền trang trí; tiền và chữ phụ trên gradient tụt dưới 4,5:1. |
| Q3 | **Nút có chữ luôn dùng màu đặc**, không dùng alpha. | Audit P1: nút trong suốt chỉ 4,27:1. |
| Q4 | **Chữ phụ chỉ dùng #1F3A31.** Bỏ #5F716A và các xám xanh khác. | Audit P1: 4,21:1. |
| Q5 | **Có `prefers-reduced-motion`**: tắt transition và animation. | Audit P1. |
| Q6 | **Màu chỉ lấy từ token `:root`.** Xóa màu ngoài v2 (#8EC2FF, #7FE0A8, #C3AEFF, #FFD8A8, #FFD9A0, #4A2800, #FFDAD4, #0A2A5E…). | Audit P2: khoảng 200 mã hex viết trực tiếp. |
| Q7 | **Đổ bóng một mức:** `0 1px 2px rgba(11,31,23,.06), 0 4px 12px rgba(11,31,23,.05)`. Bỏ bóng loang 26–50px. | Detector: 53 cảnh báo viền mảnh + bóng loang. |
| Q8 | **Mẫu docs/ui-mau sửa trước, app sửa theo mẫu sau.** | Mẫu là căn cứ bắt buộc; mẫu lệch thì app làm theo cũng lệch. |

Ghi chú: mã màu viết trong tài liệu này để người đọc dễ hiểu; **trong mã nguồn chỉ dùng token** `var(--…)`.
Dải "Bản thử nghiệm" giữ luôn hiện như AGENTS.md. Có tắt dải này khi chạy chính thức hay không là quyết định riêng của chủ dự án lúc đóng gói, ngoài phạm vi UI.

Giữ nguyên: bảng màu, Be Vietnam Pro tự đóng gói, bo góc 12/20/28/40, nút cao ≥44px (ở 390px rộng ≥88px), chữ nhỏ nhất 13px, quy tắc bảng, nút theo việc, dải "Bản thử nghiệm", phím tắt F2/Enter/Esc.

## 2. Token (styles.css `:root`)

```
--primary #008249  (trắng trên nó 4,9:1)    --primary-dark #006438 (7,29:1)
--primary-soft #E3F3EA                       --blue #0069C7 (5,46:1)
--ink #0B1F17                                --muted #1F3A31 (12,3:1 trên trắng)
--canvas #F3F9F6                             --card #FFFFFF
--line #D3E4DA                               --input-line #6F8F7E (viền, 3,56:1)
--error #B42318 (6,57:1)   --error-soft #FBE9E7
--warn #8A5A00 (5,93:1)    --warn-soft #FFF3D6
--info-soft #E1EEFB        --info-ink #0B3F73
--neutral-soft #EEF3F0     --neutral-ink #3F5A4D
--focus #0069C7  (viền 3px, lệch 2px)
--shadow-1 (Q7)
--r-12 12px; --r-20 20px; --r-28 28px; --r-40 40px
--s-1 4px; --s-2 8px; --s-3 12px; --s-4 16px; --s-5 24px; --s-6 32px
```
Viền focus chuyển sang xanh dương #0069C7, vì viền xanh lá trùng màu nút chính nên khó thấy khi focus vào nút xanh.

## 3. Mức nhấn (tối đa 3 trên một màn)

1. **Nút chính đặc** (xanh lá, hoặc xanh dương khi gửi duyệt). Mỗi **khu vực** có đúng một nút chính. Khu vực là một thanh nút, một thẻ hoặc một hộp xác nhận. Một màn có thể có nhiều khu vực, ví dụ thanh nút đáy và hộp xác nhận.
2. **Nút phụ:** nền trắng, viền --line, chữ --ink.
3. **Đang chọn:** nền đen #0B1F17, chữ trắng (tab, phương thức thu).
Nút Hủy/xóa dùng chữ đỏ trên nền trắng, viền đỏ nhạt.

## 4. Trạng thái (luôn kèm chữ)

Ba nhóm trạng thái **hiển thị tách riêng, mỗi nhóm một chip**, không gộp:
- **Chuyên môn:** Chờ / Đang khám / Chờ kết quả / Đã khám xong / Vắng / Đã hủy.
- **Thu tiền tại quầy:** Chưa thu / Thu một phần / Đã thu / Không thu tại quầy (lượt KSK).
- **Quyết toán đoàn** (chỉ lượt KSK, chỉ vai có quyền xem): Chưa chốt / Đã chốt.
Ánh xạ màu (nhãn chữ là phần bắt buộc):
| Nhóm màu | Trạng thái dùng màu đó |
|---|---|
| Chờ (vàng) | Chờ, Chờ tiếp nhận, Chưa thu, Chưa chốt, Chưa khai thác dị ứng |
| Đang làm (đen) | Đang khám, Đang làm |
| Thông tin (xanh dương nhạt) | Chờ kết quả, Chờ duyệt, Thu một phần, Đã tiếp nhận, Không thu tại quầy |
| Xong (xanh lá nhạt) | Đã khám xong, Đã ký kết luận, Đã trả kết quả, Đã thu, Đã chốt |
| Trung tính (xám) | Vắng, Đã hủy |
| Cảnh báo an toàn (đỏ) | Dị ứng, Đã hết hạn (kho) |
"Thu một phần" luôn ghi kèm số còn phải thu. "Không thu tại quầy" chỉ dùng cho lượt KSK.

| Trạng thái | Nền / chữ |
|---|---|
| Chờ | --warn-soft / --warn |
| Đang làm | #0B1F17 / trắng |
| Chờ duyệt, chờ kết quả | --info-soft / --info-ink |
| Xong (đã khám xong, đã thu, đã chốt) | --primary-soft / --primary-dark |
| Đã hủy, vắng | --neutral-soft / --neutral-ink |
| Cảnh báo an toàn (dị ứng) | --error-soft / --error, kèm biểu tượng SVG |

## 5. Mẫu từng loại màn

Kích thước chính 1366×768. Ở 390px các màn xếp thành một cột.

### 5.1 Khung chung
- Header đặc, cao 64px, gồm logo, nav viên thuốc theo vai và tên người dùng. Dải "Bản thử nghiệm" ở trên cùng.
- 390px chỉ để **xem nhanh**. Màn nhập dài (phiếu khám, thu tiền, quyết toán) ở 390px chỉ cho xem, kèm dòng "Mở trên máy tính để nhập". Màn chi tiết ẩn nav đáy và có nút "Quay lại danh sách"; nút Back của trình duyệt hoạt động như hiện có.
- Ở 390px nav xuống đáy, nền trắng đặc. Nội dung chừa `padding-bottom` bằng chiều cao nav cộng 16px (ý 5).
- Thanh dính dùng stickyOffset, không bị header che.

### 5.2 Hàng chờ (lễ tân, bác sĩ, điều dưỡng, kỹ thuật viên, nhà thuốc)
- 1366: danh sách thẻ ở cột trái (360px), chi tiết người đang chọn ở cột phải, giống bố cục KH_ThuNgan.
- Thẻ: số thứ tự trong ô 44px, tên 16px/700, dòng phụ 13px, trạng thái bằng chip chữ. Thẻ đang chọn có viền 2px #0B1F17.
- **Nút "Gọi vào khám" chỉ hiện ở người mà máy chủ cho phép gọi**, theo đúng điều kiện API hiện có. Giao diện **không tự đặt điều kiện**; người đã khám xong, đã hủy, vắng hoặc chưa tiếp nhận thì không có nút. Hai máy cùng gọi một người: máy sau nhận lỗi xung đột từ máy chủ và hiện "Người này vừa được gọi ở máy khác", hàng chờ tự tải lại. Nếu API hiện chưa chặn gọi trùng thì đó là việc của máy chủ, làm PR riêng; UI-1 phải kiểm và báo điều này.
- **Trong số người được phép gọi:** Chỉ thẻ đang được gợi ý (người kế tiếp đủ điều kiện, theo thứ tự phần mềm đang xếp) có kiểu nút chính; các thẻ khác có nút phụ, vẫn bấm được để bác sĩ ưu tiên người cấp thiết.
- **Dị ứng: 3 cách hiển thị.** Máy chủ hiện có (đã đối chiếu `doctor_workspace.py:14`, `:19-22`; `m6.py:18-19`, `:161-163`): cột `allergies` được bỏ khoảng trắng hai đầu khi ghi (rỗng thì thành NULL); cờ `has_allergy` = 1 khi chuỗi sau TRIM khác rỗng và khác đúng chuỗi "Không dị ứng" (phân biệt hoa thường). Việc đối chiếu thuốc với dị ứng ở `m6.py` đã chuẩn hóa chữ (thường hóa, bỏ dấu, đ→d, tách theo `+ ; , | xuống dòng`).
  - `has_allergy` = 1: chip đỏ, kèm biểu tượng SVG, ghi **nguyên văn** nội dung `allergies`.
  - `allergies` đúng bằng "Không dị ứng": chữ thường "Không dị ứng", không có chip.
  - `allergies` rỗng hoặc NULL: chip vàng "**Chưa khai thác dị ứng**". Tuyệt đối không hiện thành "Không dị ứng", vì chưa hỏi không có nghĩa là không dị ứng.
  - Giao diện chỉ phân biệt ba trường hợp trên, không tự diễn giải nội dung chữ.
  - **Việc máy chủ, làm PR riêng có test, không thuộc UI:** cờ `has_allergy` nên so "Không dị ứng" theo cách chuẩn hóa giống `fold()` của `m6.py`. Hiện chữ viết thường "không dị ứng" bị coi là có dị ứng: báo nhầm theo hướng an toàn, không bỏ sót, nên ưu tiên thấp.
- 390px: chỉ danh sách; bấm vào thì mở chi tiết toàn màn, có nút "Quay lại".

### 5.3 Phiếu khám bác sĩ (theo KH_Kham)
- Giữ bố cục mẫu: thẻ người bệnh bên trái, vùng khám bên phải gồm các tab Khám / Chỉ định / Kết quả / Đơn thuốc / Lịch sử.
- Thanh nút dính đáy chỉ có **một nút chính, đổi theo tab đang mở**: tab Khám thì "Lưu" là nút chính; tab Chỉ định thì "Gửi chỉ định" (xanh dương); tab Đơn thuốc thì "Lưu đơn" (xanh lá). Các việc khác là nút phụ nền trắng. Điều kiện bật hay khóa nút **giữ nguyên logic hiện có**; giao diện không tự thêm điều kiện mới.
- Thẻ người bệnh đổi nền xanh dương đặc thành nền trắng, viền --line. Tên 28px/900. Bỏ hình răng cưa. Chip dị ứng đỏ giữ nguyên.
- Thêm dải trạng thái chỉ đọc dưới tên (ý 4). Lượt KSK thì vùng phải là Mẫu 03 mục I–IV, không có tab Đơn thuốc, không có nút Kê đơn.
- Các ô dấu hiệu sinh tồn: nền trắng, nhãn 13px, số 24px/800 dùng tabular-nums.

### 5.4 Thu ngân (theo KH_ThuNgan)
- Giữ bố cục mẫu: hàng chờ thu bên trái, chi tiết bên phải. Khối "Cần thu" nền --primary-dark đặc, số 56px/900 màu trắng (7,29:1). Bỏ hình trang trí.
- Bảng khoản thu nền trắng, số căn phải.
- Tiền mặt: ô "Khách đưa" và ô "Trả lại" (tự tính). Chuyển khoản: thu ngân ghi nhận khi đã thấy tiền về; giao diện ghi rõ "Ghi nhận chuyển khoản", không ghi "Đã nhận".
- Hộp xác nhận thu ghi đủ: người bệnh, số tiền, hình thức. Sau khi thu hiện số phiếu, giờ thu và người thu. Ô "Trả lại" nền --warn-soft, chữ --ink.
- Lượt KSK: dòng gói hiện 0 ₫ màu chữ phụ, kèm ghi chú --info-soft "Tiền gói do doanh nghiệp chuyển khoản; Quản lý ghi nhận ở màn quyết toán". Không có khoản phát sinh thì không hiện nút "Xác nhận đã thu", thay bằng dòng chữ "Lượt này không có khoản thu tại quầy".
- Trạng thái lượt phải hiện bằng chữ, đúng như dữ liệu đang có: Chưa thu, Thu một phần, Đã thu, Đã hủy. Phải thu / Đã thu / Còn phải thu luôn hiện đủ ba dòng. Các lần thu trước của lượt liệt kê ngay dưới bảng khoản thu (giờ, số tiền, hình thức, người thu).
- Đang có đề nghị giảm phí, hoàn tiền hoặc điều chỉnh giá chờ duyệt thì hiện chip "Chờ duyệt" và khóa nút thu như logic hiện tại. Giao diện không tự quyết nghiệp vụ.
- Nút xác nhận thu dính đáy vùng chi tiết, luôn thấy mà không phải cuộn.
- Hình thức: chỉ có Tiền mặt / Chuyển khoản (`app/labels.py` METHOD; `PaymentInput.method` chỉ nhận `cash` hoặc `transfer`). Không vẽ nút "Thẻ".
- 390px: khối "Cần thu" 40px, nút xác nhận dính đáy ghi kèm số tiền.

### 5.5 Báo cáo, kho, quản lý
- Bảng theo quy tắc v2. Khung bảng có padding trong 12px.
- Tiền chỉ đặt trên nền trắng hoặc --primary-soft.
- **Kho:** giữ hiển thị theo **lô** như hiện có: mỗi lô một dòng gồm số lô, hạn dùng, tồn của lô, giá nhập. Mặt hàng có nhiều lô thì gom nhóm theo tên thuốc. Ba trạng thái tách riêng, mỗi trạng thái kèm chữ: "Đã hết hạn" (đỏ), "Sắp hết hạn" (cảnh báo vàng), "Sắp hết hàng" (thông tin xanh). Ngưỡng lấy theo phần mềm, giao diện không tự đặt. Một lô có nhiều tình trạng thì hiện **đủ các chip**, theo thứ tự Đã hết hạn → Sắp hết hạn → Sắp hết hàng.
- Hàng số tổng ở đầu trang: tối đa 4 ô, nền trắng, số 24px/800. Không dùng mẫu "một số to + nhãn nhỏ" làm trang trí.

### 5.6 Đoàn KSK
- Danh sách đoàn (đến 300 người): ô tìm theo tên, mã người khám hoặc mã nhân viên; lọc theo giai đoạn tiến độ (K3a); cột mã luôn hiện để phân biệt người trùng tên; bảng cuộn có tiêu đề dính; không tải hết ảnh hay QR lên màn hình.
- Mỗi dòng có trạng thái bằng chữ: Vắng / Chờ tiếp nhận / Đã tiếp nhận / Đã ký kết luận / Đã trả kết quả.
- Tiến độ đoàn: các ô đếm là nút bấm cao ≥56px; bấm vào ra danh sách tương ứng.
- Quyết toán: **giữ đủ thông tin màn K3b đang có**: từng gói (đơn giá, số đã tiếp nhận, số vắng, thành tiền); số người theo hợp đồng so với thực tế; danh sách phiếu chuyển khoản (kể cả phiếu đã hủy); người chốt và thời điểm chốt. Còn người chưa trả kết quả thì hiện cảnh báo nêu số người và khóa nút chốt, đúng logic hiện có.
- **Phiếu đã hủy:** chip "Đã hủy" màu xám; số tiền gạch ngang **và** có chữ "không tính"; lý do hủy ghi ngay dưới dòng; không cộng vào Đã thu.
- Ba dòng tổng Phải thu / Đã thu / Còn phải thu. Nút "Chốt quyết toán" chỉ hiện với Quản lý. Ở 390px dùng dạng hàng nhãn – giá trị (ý 5).

### 5.7 Đăng nhập
- Giữ U_DangNhap. Nền đặc. Lỗi hiện ngay dưới ô nhập. Dải thử nghiệm luôn hiện.

## 6. Chuyển động
- Chỉ đổi màu nền và viền, 150ms. Không animate kích thước. Không cuộn có hiệu ứng.
- Có `prefers-reduced-motion: reduce` thì tắt hết.

## 7a. Trạng thái thao tác và lỗi
- **Đang tải:** khung xương xám tĩnh, không nhấp nháy; quá 3 giây thì thêm dòng chữ "Đang tải…".
- **Rỗng:** câu nói rõ không có gì, kèm việc nên làm tiếp. Ví dụ "Chưa có ai trong hàng chờ" hoặc "Không tìm thấy người bệnh tên 'Nguyễn Văn A'. Kiểm tra lại dấu hoặc tìm theo mã".
- **Lỗi in, lỗi tạo QR:** thông báo ở vùng alert, có nút "Thử lại"; dữ liệu đã lưu không bị ảnh hưởng.
- **Đang xử lý:** nút bấm khóa lại và đổi chữ ("Đang lưu…"), không cho bấm lần hai.
- **Thành công:** thông báo ngắn ở vùng `role="status"`, ví dụ "Đã lưu lúc 08:42".
- **Thất bại:** thông báo ở vùng `role="alert"`, nằm sát chỗ thao tác. Thông báo nói việc gì không làm được và cần làm gì tiếp, ví dụ "Không lưu được vì máy chủ không phản hồi. Kiểm tra mạng LAN rồi bấm Lưu lại". **Không** hiện mã lỗi kỹ thuật (500, IntegrityError, Network Error) làm nội dung chính; mã lỗi chỉ nằm ở dòng nhỏ "Mã lỗi" cho người cài đặt.
- **Mất kết nối máy chủ:** dải vàng cố định ở đầu màn ghi "Mất kết nối máy chủ". Có kết nối lại thì dải đổi thành "Đã kết nối lại", sau 5 giây mới ẩn. Thao tác đang dở lúc mất kết nối **không tự thử lại**, nhất là việc liên quan tiền; nó giữ trạng thái "Chưa lưu" hoặc "Chưa rõ đã thu chưa — kiểm tra lại" để người dùng tự xem rồi tự bấm lại. Với thu tiền: tải lại lượt khám, xem có phiếu thu mới chưa trước khi bấm thu lần nữa (máy chủ đã chặn gửi trùng bằng request_key).
- **Dữ liệu đã đổi bởi người khác** (máy chủ trả xung đột): báo "Lượt này vừa được cập nhật ở máy khác", có nút "Tải lại". Không ghi đè.
- **Không đủ quyền (403):** "Tài khoản của bạn không có quyền làm việc này". Không hiện nút mà vai đó không được dùng (quyền vẫn kiểm ở API như AGENTS.md).

## 7b. Chống thao tác nhầm
- Thao tác có hậu quả về tiền hoặc dữ liệu (hủy phiếu thu, hủy lượt, mở lại quyết toán, hoàn tiền, điều chỉnh giá, chốt quyết toán) phải qua **hộp xác nhận**. Hộp ghi rõ đối tượng và số tiền, ví dụ "Hủy phiếu thu 275.000 ₫ của Trần Thị Bình?". Nút xác nhận ghi đúng tên việc ("Hủy phiếu"), không ghi "OK". Ô lý do bắt buộc khi API yêu cầu.
- **Vòng đời hộp xác nhận:** bấm xác nhận thì nút khóa lại, chữ đổi thành "Đang xử lý…", hộp vẫn mở. Thành công thì hộp đóng, hiện thông báo thành công và tải lại dữ liệu của màn. Thất bại thì hộp **vẫn mở**, lỗi hiện ngay trong hộp, nút mở khóa lại.
- **Thông báo:** thông báo thành công giữ ít nhất 6 giây. Thông báo lỗi **không tự ẩn**, người dùng tự đóng. Có nhiều lỗi cùng lúc thì lỗi mới nằm trên cùng.
- **Focus:** mở hộp thì focus vào ô đầu tiên, hoặc nút an toàn (Hủy/Ở lại) nếu hộp không có ô nhập. Đóng hộp thì focus trả về nút đã mở hộp. Có lỗi ở ô nhập thì focus vào ô lỗi đầu tiên.
- Nút hủy hoặc xóa đứng cách nút chính ít nhất 16px, không đứng liền kề. Không bao giờ đặt nút hủy ở vị trí của nút chính.
- Enter chỉ lưu, không bao giờ kích hoạt hủy, xóa hay thu tiền.

## 7b2. Dữ liệu chưa lưu
- Ô đang có thay đổi chưa lưu thì đầu vùng nhập hiện chip "Chưa lưu" màu --warn.
- **Rời màn trong phần mềm** (chuyển màn, chuyển người bệnh, đăng xuất) khi còn thay đổi chưa lưu: hộp của phần mềm với 3 nút **Lưu**, **Bỏ thay đổi**, **Ở lại**. Bấm Lưu mà lưu thất bại thì hộp đóng, **ở lại màn**, hiện lỗi theo 7a. Không bao giờ rời màn khi chưa lưu được.
- **Đóng tab, tải lại trang hoặc tắt trình duyệt:** chỉ dùng `beforeunload`, tức hộp **mặc định của trình duyệt** ("Rời khỏi trang?"), không tùy chỉnh được. Dữ liệu chưa lưu mà người dùng vẫn đóng thì **mất**: đây là giới hạn đã chấp nhận, vì không lưu dữ liệu người bệnh vào máy trạm. Chip "Chưa lưu" là cách nhắc người dùng lưu sớm.
- **Phiên hết hạn khi đang nhập:** nội dung chỉ nằm trên màn đang mở, trong bộ nhớ của trang, không ghi ra đâu cả. Hộp đăng nhập lại hiện **đè lên màn**, không chuyển trang. Đăng nhập xong thì hộp đóng, nội dung vẫn còn, người dùng bấm Lưu; lưu bị xung đột thì xử lý theo 7a. Nếu tải lại trang, đóng trình duyệt hay máy mất điện thì nội dung chưa lưu **mất**, cùng giới hạn như trên. Không lưu dữ liệu người bệnh vào localStorage hay sessionStorage.

## 7b3. Phím tắt
- **F2:** đưa con trỏ vào ô tìm người bệnh, giống nhau ở mọi màn.
- **Enter:** trong ô một dòng thì chỉ kích hoạt nút "Lưu" của khu vực đó; trong ô nhiều dòng thì xuống dòng. **Không bao giờ** xác nhận thu tiền, hủy, chốt hay hoàn tiền; các việc đó phải bấm chuột hoặc Tab tới rồi bấm Space.
- **Esc:** đóng hộp thoại hoặc menu; nếu còn thay đổi chưa lưu thì hiện hộp ở 7b2, không đóng ngay.
- Khi con trỏ đang ở trong ô nhập, các phím tắt khác (nếu có) không có tác dụng.

## 7c. Kích thước, phóng to, Chrome 109
- **Cỡ chữ:** chữ nội dung (tên, số liệu, ô nhập, dòng bảng) tối thiểu **14px**. 13px chỉ dùng cho nhãn phụ và chú thích. Tiền và số tối thiểu 15px.
- Kiểm thêm khi Windows đặt tỉ lệ hiển thị 125% và 150%, và khi cửa sổ trình duyệt không phóng to hết màn hình (ví dụ 1100×700).
- Phông Be Vietnam Pro không tải được thì rơi về `system-ui`; bố cục không vỡ khi phông dự phòng rộng hơn.
- Nút, tab, ô nhập, mục menu cao ≥44px; biểu tượng bấm được có vùng bấm ≥44×44px; hai nút cạnh nhau cách nhau ≥8px.
- Kiểm ở mức phóng to 100%, 125%, 150% trên màn 1366×768: không mất nút thao tác, cột tiền không xuống dòng, hộp xác nhận không vượt quá chiều cao màn (dài thì cuộn bên trong hộp).
- **Trình duyệt kiểm: Chromium 109** (job browser-chromium-109 của CI). Không dùng tính năng CSS/JS mà Chrome 109 không có: `:has()`, CSS nesting, container query, `color-mix()`, `@layer` chỉ dùng nếu Chrome 109 hỗ trợ.
- Trong mỗi đợt có liên quan phải kiểm thêm: bảng lớn (đoàn 300 người, báo cáo tháng), in phiếu và in hàng loạt (nền trắng, chữ đen), QR, hộp xác nhận, chữ tiếng Việt có dấu.

## 7c2. Dữ liệu dài và bảng lớn
- Tên người bệnh dài: tối đa 2 dòng, phần thừa dùng ellipsis kèm `title`. Địa chỉ và ghi chú trên thẻ: 1 dòng ellipsis, xem đủ ở chi tiết.
- Dị ứng, bệnh nền nhiều mục: hiện tối đa 3 chip rồi "+N"; bấm vào xem đủ. Riêng dị ứng luôn hiện đủ ở thẻ người bệnh trong phiếu khám.
- Đơn thuốc, chỉ định, kết quả nhiều dòng: bảng cuộn trong vùng, tiêu đề dính.
- Bảng ở màn làm việc tối đa 8 cột ở 1366px; cột phụ đưa vào chi tiết dòng.
- Bảng lớn (báo cáo, kho, danh sách): **giữ nguyên** phân trang, tìm kiếm, lọc, sắp xếp đang có; tiêu đề dính; có trạng thái rỗng và lỗi theo 7a.

## 7d. Nghiệm thu chức năng
- Bộ test hiện có phải qua mà **không nới hay xóa assertion**. Assertion về giao diện chỉ được đổi khi trái với mẫu mới trong docs/ui-mau, và phải nêu dòng mẫu làm căn cứ (AGENTS.md).
- Mỗi màn sửa phải có thêm test Chromium kiểm: số tiền hiển thị khớp API (thu ngân, quyết toán); dữ liệu đã nhập không mất khi chuyển tab (phiếu khám); lô và hạn dùng hiển thị đúng từng lô (kho); hai phiên cùng thao tác thì phiên sau nhận thông báo xung đột (hàng chờ); đoàn 300 người tải và lọc được (KSK).

## 7. Checklist giao màn (Codex tự kiểm, Rin và ChatGPT rà)
- [ ] Không còn `backdrop-filter`, gradient trang trí, hình trang trí, phông tải từ mạng
- [ ] Màu chỉ lấy từ token; đếm số mã hex còn viết trực tiếp, ghi số đó vào PR
- [ ] Chữ ≥4,5:1, viền ô nhập ≥3:1 trên nền trắng **và** nền canvas; biểu tượng, chip trạng thái, chữ nút phụ, viền focus trên từng loại nền ≥3:1; trạng thái hover giữ đạt chuẩn; nút khóa phân biệt được bằng chữ. Có số đo bằng script ghi trong PR
- [ ] Nút, tab ≥44px; ở 390px nút rộng ≥88px, không cuộn ngang, nav không che nội dung
- [ ] Trạng thái kèm chữ; một nút chính trên mỗi khu vực
- [ ] Focus thấy rõ; có `prefers-reduced-motion`
- [ ] Ảnh Chromium 109 ở 1366×768 và 390px cho từng màn đã sửa
- [ ] Không bớt trường, cột, trạng thái hay nút nào so với màn cũ
- [ ] Mục 7a–7d đạt; kiểm phóng to 125% và 150%
- [ ] Không đụng API, quyền, cách tính tiền, CSDL

## 7e. Định dạng tệp mẫu docs/ui-mau
- Mẫu gốc dùng định dạng `<x-dc>` / `sc-for` / `<script type="text/x-dc">`, cần `support.js`. **Tệp này không có trong repo**, nên mẫu mở ra không dựng được các mục lặp.
- Mẫu v2.1 viết bằng **HTML tĩnh thuần**: các dòng lặp viết ra đủ, không cần `support.js`, mở thẳng bằng trình duyệt là xem được. CSS dùng chung nằm ở `docs/ui-mau/mau-v21.css`. Chỉ một script nhỏ viết ngay trong tệp nếu mẫu cần bấm thử (đổi tab, mở hộp xác nhận).
- Phông trong mẫu: `font-family: "Be Vietnam Pro", system-ui, sans-serif`, không `@font-face` tải mạng. Máy đã cài phông thì hiện đúng, chưa cài thì dùng phông hệ thống.

## 7f. Đóng băng đặc tả
Đặc tả chung dừng ở bản này. Những chi tiết riêng của từng màn (cột cụ thể, chiều cao dòng, giá trị âm/0/chênh lệch trong báo cáo, khổ giấy và ngắt trang khi in, mốc thời gian phản hồi, thao tác cho phép ở 390px, F2/Enter khi màn có nhiều ô) **ghi trong lệnh của từng PR UI-n**, dựa trên màn thật và ảnh chụp. Từ đây phản biện làm **theo từng PR**, trên ảnh và mã thật, không phản biện tài liệu chung nữa.

## 8. Thứ tự làm (PR)
- **Điều kiện trước UI-1:** đã đối chiếu dị ứng (5.2) và đã có thành phần dùng chung 7a, 7b, 7b2, 7b3 (gộp vào UI-6, làm **trước** UI-1).
- **UI-0, mẫu và nền móng:** sửa 27 tệp docs/ui-mau theo Q1–Q8 và mục 5; styles.css: token, bỏ kính, bóng một mức, reduced-motion, khung 390 không che. Không đổi bố cục màn nào.
- **UI-0a** 3 mẫu chính (QuyChuan, KH_ThuNgan, KH_Kham) · **UI-0b** app/static/styles.css · **UI-0c** 24 mẫu còn lại.
- **UI-1** hàng chờ (mọi vai) · **UI-2** thu ngân · **UI-3** phiếu khám · **UI-4** báo cáo và kho · **UI-5** đoàn KSK · **UI-6** đăng nhập và các thành phần dùng chung (7a, 7b, 7b2, 7b3), **làm ngay sau UI-0**, trước UI-1.
- Màn thật vẽ bằng `app/static/app.js` cùng các tệp `ksk*.js`; không có template HTML phía máy chủ cho các màn này. Mỗi lệnh phải nêu đúng tệp JS và hàm vẽ màn đó.
