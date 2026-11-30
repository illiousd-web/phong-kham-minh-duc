# K2 — Mẫu số 03 cho người từ đủ 18 tuổi

Mẫu số 03 thuộc Phụ lục XXIV ban hành kèm Thông tư 25/2026/TT-BYT. Tuổi tính theo ngày khám của đoàn. Phần IV dùng các mức I–V theo Quyết định 1613/BYT-QĐ. Ghi chú rà soát đến 29/11/2026: “chưa có bản ghi hiệu lực độc lập; không tìm được văn bản bãi bỏ đến 29/11/2026”. [Phụ lục XXIV trên Cổng Thông tin điện tử Chính phủ](https://datafiles.chinhphu.vn/cpp/files/vbpq/2026/7/25-byt-kem.pdf#page=9)

## Ánh xạ các ô

Dữ liệu các phần nằm trong `ksk_m03_sections.data`, theo mã phần và trường trong bảng dưới. Mỗi dòng phần có `entered_by`, `entered_at`. Bản ký của từng mục có `signed_by`, `signed_at`, họ tên in, ảnh chữ ký và mã băm nội dung trong `ksk_m03_signatures`.

### Đầu mẫu và hành chính

| Ô trên mẫu | Trường | Nguồn điền sẵn |
|---|---|---|
| Số …/GKSK-… | `ksk_m03_records.number`, `symbol` | Cấp số lần đầu mở hồ sơ, lưu ký hiệu đang dùng tại thời điểm cấp |
| Cơ quan chủ quản, cơ sở khám | `governing_body`, `facility_name` | Thông tin phòng khám tại thời điểm cấp số |
| 1. Họ và tên | `admin.name` | Danh sách đoàn, chuyển in hoa khi in |
| 2. Giới tính | `admin.sex` | Danh sách đoàn |
| 3. Ngày tháng năm sinh, tuổi | `admin.birth`, `age` | Ngày sinh từ đoàn, tuổi tính theo ngày khám đã lưu |
| 4. Số CCCD/hộ chiếu/mã định danh | `admin.document` | Số giấy tờ trong danh sách đoàn |
| 5. Cấp ngày, nơi cấp | `admin.issue_date`, `issue_place` | Nhập từ giấy |
| 6. Dân tộc | `admin.ethnicity` | Hồ sơ bệnh nhân |
| 7. Đối tượng | `admin.subject` | Nhập từ giấy |
| 8. Nguồn chi trả | `admin.payer` | Hợp đồng doanh nghiệp |
| 9. Nhóm máu (nếu có) | `admin.blood_group` | Nhập từ giấy nếu có |
| 10. Tỉnh/thành, phường/xã, số nhà/thôn/xóm | `admin.province`, `commune`, `address` | Hồ sơ bệnh nhân, dùng địa chỉ cũ nếu thiếu địa chỉ chi tiết |
| 11. Nghề nghiệp | `admin.occupation` | Hồ sơ bệnh nhân |
| 12. Nơi làm việc, học tập | `admin.workplace` | Tên doanh nghiệp trong hợp đồng |
| 13. Lý do khám sức khỏe | `admin.reason` | Mặc định Khám sức khỏe định kỳ, có thể đổi sang khám phân loại để đi học hoặc đi làm |

### Tiền sử bệnh của đối tượng khám sức khỏe

| Ô trên mẫu | Trường trong phần `history` |
|---|---|
| Tiền sử gia đình, tên bệnh nếu có | `family`, `family_detail` |
| 1. Bệnh hay bị thương trong 5 năm qua | `disease_1` |
| 2. Bệnh thần kinh hay bị thương ở đầu | `disease_2` |
| 3. Bệnh mắt hoặc giảm thị lực | `disease_3` |
| 4. Bệnh ở tai, giảm sức nghe hoặc thăng bằng | `disease_4` |
| 5. Bệnh ở tim, nhồi máu cơ tim hoặc bệnh tim mạch khác | `disease_5` |
| 6. Phẫu thuật can thiệp tim - mạch | `disease_6` |
| 7. Tăng huyết áp | `disease_7` |
| 8. Khó thở | `disease_8` |
| 9. Bệnh phổi, hen, khí phế thũng, viêm phế quản mạn tính | `disease_9` |
| 10. Bệnh thận, lọc máu | `disease_10` |
| 11. Nghiện rượu, bia | `disease_11` |
| 12. Đái tháo đường hoặc kiểm soát tăng đường huyết | `disease_12` |
| 13. Bệnh tâm thần | `disease_13` |
| 14. Mất ý thức, rối loạn ý thức | `disease_14` |
| 15. Ngất, chóng mặt | `disease_15` |
| 16. Bệnh tiêu hóa | `disease_16` |
| 17. Rối loạn giấc ngủ, ngừng thở khi ngủ, ngủ rũ ban ngày, ngáy to | `disease_17` |
| 18. Tai biến mạch máu não hoặc liệt | `disease_18` |
| 19. Bệnh hoặc tổn thương cột sống | `disease_19` |
| 20. Sử dụng rượu thường xuyên, liên tục | `disease_20` |
| 21. Sử dụng ma túy và chất gây nghiện | `disease_21` |
| 22. Bệnh khác (ghi rõ) | `disease_22`, `other_disease` |
| a) Đang điều trị, bệnh, thuốc và liều lượng | `treatment`, `treatment_detail` |
| b) Tiền sử thai sản, bệnh, thuốc và liều lượng | `pregnancy`, `pregnancy_detail`, hiện khi giới tính là Nữ |
| Xác nhận người khám đã ký cam đoan trên giấy | `pledge` |

Các câu Có/Không để trống cho đến khi nhập từ giấy. Tên bệnh và chi tiết đi kèm được in khi chọn Có.

### I. Khám thể lực

| Ô trên mẫu | Trường trong phần `physical` |
|---|---|
| Chiều cao (cm), cân nặng (kg) | `height`, `weight` |
| Chỉ số BMI | `bmi` do máy chủ tính theo kg/m², làm tròn một chữ số thập phân |
| Mạch (lần/phút) | `pulse` |
| Huyết áp tâm thu/tâm trương (mmHg) | `systolic`, `diastolic` |
| Phân loại thể lực | `grade` |

### II. Khám lâm sàng

| Mục trên mẫu | Mã phần | Các trường theo thứ tự |
|---|---|---|
| 1.a) Tuần hoàn | `circulation` | `findings`, `grade` |
| 1.b) Hô hấp | `respiratory` | `findings`, `grade` |
| 1.c) Tiêu hóa | `digestion` | `findings`, `grade` |
| 1.d) Thận-Tiết niệu-Sinh dục | `renal` | `findings`, `grade` |
| 1.đ) Nội tiết | `endocrine` | `findings`, `grade` |
| 1.e) Cơ-xương-khớp | `musculoskeletal` | `findings`, `grade` |
| 1.g) Thần kinh | `neurology` | `findings`, `grade` |
| 1.h) Tâm thần | `mental` | `findings`, `grade` |
| 2. Ngoại khoa | `surgery` | `findings`, `grade` |
| 3. Da liễu | `skin` | `findings`, `grade` |
| 4. Sản phụ khoa | `obstetrics` | `findings`, `grade`, hiện khi giới tính là Nữ |
| 5. Mắt | `eyes` | Không kính MP/MT `bare_right`, `bare_left`. Có kính MP/MT `corrected_right`, `corrected_left`. Bệnh `findings`, phân loại `grade` |
| 6. Tai-Mũi-Họng | `ent` | Tai trái nói thường/nói thầm `left_normal`, `left_whisper`. Tai phải nói thường/nói thầm `right_normal`, `right_whisper`. Bệnh `findings`, phân loại `grade` |
| 7. Răng-Hàm-Mặt | `dental` | Hàm trên/dưới `upper`, `lower`. Bệnh `findings`, phân loại `grade` |

### III. Khám cận lâm sàng và IV. Kết luận

| Ô trên mẫu | Trường |
|---|---|
| III.1.a) Huyết học, sinh hóa đường máu/urê/creatinin/ASAT/ALAT | `classification.hematology`, `glucose`, `urea`, `creatinine`, `asat`, `alat` |
| III.1.b) Tổng phân tích nước tiểu và xét nghiệm nước tiểu khác nếu có | `classification.urinalysis`, `urine_other` |
| III.1.c) Chẩn đoán hình ảnh, XQ tim phổi thẳng | `classification.xray` |
| III.1.d) Cận lâm sàng khác và kết quả chi tiết | `classification.other`, `other_detail` |
| III.2) Kết quả theo chỉ định của lượt khám | `periodic.results`, lấy tên chỉ định và kết quả đã duyệt khi bác sĩ lưu mục III |
| IV.1) Tình trạng sức khỏe, bệnh tật | `conclusion.health` |
| IV.2) Phân loại sức khỏe I–V | `conclusion.grade` |
| Ngày ký, người kết luận, chữ ký | `signed_at`, `signer_name`, `image` của `conclusion` |
| Chỗ đóng dấu | Vị trí để đóng dấu trên bản giấy |

## Phân công, ký và sửa hồ sơ

| Thao tác | Quyền |
|---|---|
| Đặt ký hiệu GKSK | Quản trị |
| Phân công bác sĩ khám và một bác sĩ kết luận, ghi số và ngày văn bản | Khám sức khỏe đoàn, quản lý, quản trị |
| Mở hồ sơ, sửa hành chính, tiền sử và phần I, in | Người có quyền khám sức khỏe đoàn, quản lý, quản trị hoặc bác sĩ được phân công trong đoàn |
| Nhập và ký từng mục II, III | Bác sĩ được phân công khám trong đoàn |
| Nhập, ký IV và mở khóa | Bác sĩ được phân công kết luận |

Bác sĩ có thể được phân công cả khám và kết luận. Khi ký, bác sĩ xác nhận mật khẩu và hệ thống lưu bản sao ảnh chữ ký đã tải trong **Cài đặt**. Quyền và phiên được kiểm lại trong giao dịch ghi. Phần I có người nhập và thời điểm lưu. Phần II, III và IV có thêm người ký và thời điểm ký.

Ký IV khóa các phần của hồ sơ. Khi mở khóa, hệ thống ghi lý do và người thực hiện. Chữ ký một mục II hoặc III gắn với nội dung in tại mục đó và thông tin nhận diện của phiếu. Chữ ký IV gắn với toàn bộ nội dung in và trạng thái chữ ký của các mục trước. Nội dung đổi thì hệ thống ẩn chữ ký tương ứng và hiện **cần ký lại**. Nếu khôi phục đúng nội dung lúc ký, chữ ký hiện lại. Bác sĩ kết luận ký để khóa lại hồ sơ. Nhật ký ghi việc cấp số, phân công, sửa mục, ký và mở khóa.

Mục III hiện một trong hai nhánh theo lý do khám. Với khám định kỳ, nút **Lưu kết quả mục III** chép kết quả đã duyệt từ lượt khám vào Mẫu 03. Nếu phần mềm có kết quả mới trước lúc ký mục III, bác sĩ lưu lại và kiểm tra kết quả rồi ký. Kết quả đã lưu giữ nguyên trên hồ sơ khóa.

Tiến độ đoàn đếm số người đã có hồ sơ, có phần I, có ít nhất một mục II, có phần III theo lý do khám hiện tại, có IV và có chữ ký kết luận hợp lệ. Một người có một số GKSK. Mở lại theo mã người bệnh hoặc mã nhân viên dùng số đã cấp. Ký hiệu mới chỉ áp dụng với số cấp sau lần đổi.

## Nâng cấp và quay lui

Migration 024 chạy sau 023, được áp tự động khi mở bản SQLite. Bộ cài LAN áp migration bằng tài khoản chủ sở hữu CSDL rồi cấp lại quyền cho tài khoản vận hành. Giữ bản sao lưu đã kiểm tra trước khi nâng cấp.

Dừng ứng dụng trước khi dùng `python -m scripts.manage rollback-ksk-mau03`. Trên PostgreSQL chạy với tài khoản chủ sở hữu. Trên SQLite chọn đúng tệp thử nghiệm. Lệnh gỡ các bảng thuộc 024 cùng cấu hình và phân công trong các bảng này khi chưa có hồ sơ. Nếu đã có hồ sơ, lệnh từ chối trước khi gỡ. Kiểm phiên bản 023 và bản sao lưu trước khi chạy lại phiên bản phần mềm tương ứng.
