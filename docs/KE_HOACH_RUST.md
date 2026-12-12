# Kế hoạch chuyển lõi phòng khám sang Rust theo đường bọc dần

Lập ngày 10/12/2026 trên `main` tại `6e459e3`, theo yêu cầu của chủ dự án lúc 20:27 cùng ngày. Kế hoạch dựa trên mã hiện có và đợt thử R0 (PR #95). Mọi con số có ghi *ước tính* là dự đoán chưa đo; con số không ghi như vậy đều có nguồn đo hoặc lệnh đếm nêu kèm. Vị trí `tệp:dòng` tính theo mã sau PR này.

## Kết luận trước

1. **Làm được theo kiểu bọc dần, nhưng số đo hiện có không cho thấy cần Rust vì tốc độ.** Đợt C5 run 60 (`docs/HIEU_NANG.md`, runner Windows của CI giới hạn hai CPU logic, 8 GiB) đạt 12/12 thao tác: trung vị cao nhất 0,486 s, P95 cao nhất 0,522 s, in PDF trung vị 0,121 s. RAM dịch vụ đo ở run 55 là 112,001 MB. Các chỗ chậm ở run 55–59 do truy vấn lặp, tải và vẽ quá nhiều dòng, view quét bảng điều chỉnh rỗng; đã sửa bằng phân trang và đổi cách truy vấn. Tài liệu không ghi nguyên nhân nào do Python tính chậm. Lượt CI của PR này (run 48565655074, 10/12/2026) đo lại cùng 12 thao tác trên máy ảo CI: `main` và nhánh đều đạt 12/12; trung vị cao nhất 0,887 s ở `main`, 0,878 s ở nhánh; P95 cao nhất 1,078 s và 1,085 s. Vẫn dưới ngưỡng 1,5/3 s nhưng biên hẹp hơn run 60, nên phải theo dõi tiếp. Chưa đo trên máy i3 thật.
2. **Lợi ích thật nằm ở hàm tính thuần:** kiểu dữ liệu chặt, số học số nguyên, kiểm tương đương được bằng máy. **Rủi ro lớn nhất** là viết lại phần tiền và giao thức khóa ghi đang chạy đúng và đã có nhiều test.
3. **Đề xuất:** làm giai đoạn 1 theo từng hàm; giai đoạn 2 theo từng mẫu in. Giai đoạn 3–5 chỉ mở khi qua cổng quyết định ở mục 5. Dừng ở bất kỳ giai đoạn nào cũng là kết quả hợp lệ; mã Python không bị xóa nếu chưa đổi mặc định và chưa qua hai bản phát hành.
4. **Đã làm:** R1a (PR #105): chế độ chạy đối chiếu `MINHDUC_RUST_CORE=shadow` cho hàm BMI của R0. Hàm luôn trả kết quả Python, gọi thêm Rust để so, lệch thì chỉ ghi cảnh báo, không ghi số đo của bệnh nhân. R1b (PR #106): công tắc theo từng hàm, đếm số lần gọi và số lệch, `KIEM_TRA` hiện số đếm, `.pyd` dạng `abi3`, `cargo fmt/clippy/test` trong CI. Mặc định vẫn là Python. Xem mục 6.

## 1. Căn cứ

### Quy mô mã

`wc -l app/*.py` tại `6e459e3`: 14.375 dòng Python trong `app/`. Phân theo giai đoạn (đếm số dòng của tệp hoặc của hàm tại `6e459e3`):

| Giai đoạn | Tệp chính | Số dòng |
|---|---|---:|
| 1. Hàm tính thuần | 15 hàm liệt kê ở mục 3.1 | 99 |
| 2. Xuất PDF/Excel/Word/in | `print_forms`, `stock_exports`, `form_pagination`, `forms`, `forms_api`, `s2c_forms`, `imaging_forms`, `ksk_mau03_pdf`, `ksk_k3a_exports`, `m5_forms`, `m6_forms` | 2.558, chưa tính phần xuất trong `s2e_reports` |
| 3. Đọc báo cáo | `charge_queries`, `queue_counts`, `work_queues`, `s2e_reports`, `manager_visits` | 902, chưa tính phần đọc trong `stock` và `main` |
| 4. Ghi dữ liệu | `stock`, `workflows_v042`, `workflows_v050`, `m5`, `m6`, `imaging`, `administrative`, `patient_catalog`, `ksk`, `ksk_mau03`, `ksk_k3a`, `ksk_import`, `database` | 4.755, tính cả tệp |
| 5. Tiền và quyết toán | `domain`, `manual_prices`, `s2e_settlements`, `financial_state`, `self_review`, `ksk_billing` | 827, chưa tính phần thu/điều chỉnh trong `main` và `workflows_v050` |

### Đợt thử R0 (PR #95, hợp nhất 04/12/2026 theo giờ Việt Nam)

- Crate `rust/minhduc_core`, PyO3 `=0.25.1`, maturin 1.9.4, Rust 1.88.0 ghim trong `rust-toolchain.toml`, có `Cargo.lock`, build với `--locked`. Một hàm `bmi` dùng số nguyên, làm tròn nửa lên.
- Công tắc `MINHDUC_RUST_CORE=1`, đọc một lần lúc nạp mô-đun (`app/ksk_mau03_bmi.py`). Không nạp được mô-đun thì ghi một cảnh báo và dùng Python.
- Bộ cài thêm đúng một tệp `_minhduc_core.cp312-win_amd64.pyd` ở gốc gói, có SHA-256 trong manifest (`deploy/windows/installer/build_payload.py`). R1b đổi thành `_minhduc_core.pyd` dạng `abi3`.
- Tương đương: 10.000 cặp sinh có seed và 33 ca biên, đi qua `ksk_mau03_fields.clean_fields`, trùng 100%.
- Chi phí đo trên CI run 47159912172 của PR #95 (thời điểm bắt đầu/kết thúc của từng bước, lấy qua API GitHub): bước build Rust Linux 16 s; bước build và test Rust Windows 74 s; job `windows-build-exe` 1 phút 36 giây, so với mốc 29 giây ghi trong PR #95 (cùng cách đo từ lúc job bắt đầu tới lúc xong). Artifact ZIP bộ cài 5.050.266 byte so với 4.955.790 byte, tăng 94.476 byte (1,9%). Build wheel Linux release trên máy cục bộ 10,63 s (theo mô tả PR #95).

### Bài học rút từ mã R0

1. **Hợp đồng đầu vào của hàm Rust hẹp hơn Python.** `bmi` Rust chỉ nhận chuỗi đã chuẩn hóa, tối đa hai chữ số thập phân, 0,01–999,00 (`rust/minhduc_core/src/lib.rs:3–16`). `_bmi_python` nhận mọi chuỗi `Decimal` đọc được. Tương đương chỉ được chứng minh **qua đường gọi thật** `clean_fields`. Mỗi hàm sau phải ghi rõ miền đầu vào và kiểm qua đúng đường gọi, không chỉ gọi hàm trần.
2. **Một công tắc chung không hợp với bọc dần.** Khi có hàm thứ hai, `MINHDUC_RUST_CORE=1` sẽ bật mọi hàm cùng lúc. Cần công tắc theo từng hàm. *Đã làm ở R1b (`app/rust_core.py`).*
3. **Đổi công tắc phải khởi động lại dịch vụ.** Dịch vụ Windows chạy `scripts.with_env clinic.env scripts.run_lan` (`deploy/windows/MinhDuc.Install.psm1:406`), nên bật/tắt là sửa một dòng trong `clinic.env` rồi khởi động lại dịch vụ, không cần cài lại. Chạy lại CAI_DAT giữ các dòng đã có trong `clinic.env` (`scripts/install_env.py:113 merge`).
4. **Tệp `.pyd` gắn với CPython 3.12** (`cp312`), tên bị kiểm cứng ở `build_payload.py`. Nâng Python là phải build và sửa tên. Dùng `abi3` của PyO3 sẽ giảm ràng buộc này. *Đã làm ở R1b: `abi3-py312`, tên `_minhduc_core.pyd`. CPython trên Windows thử tên có thẻ `cp312` trước tên không thẻ, nên tệp R0 còn sót sẽ được nạp thay tệp mới; CAP_NHAT chép mã bằng `robocopy /MIR` nên xóa tệp cũ, `windows-install-e2e` kiểm việc này.*
5. **Tệp native bị khóa khi tiến trình đang chạy.** Repo đã phải xử lý `_rust.pyd` của cryptography khi thay môi trường Python (`MinhDuc.Install.psm1:1369`). Mỗi tệp `.pyd`/`.exe` mới là thêm một tệp có thể bị khóa lúc cập nhật.
6. **R0 chưa có cách thử trên máy thật mà vẫn an toàn.** R1a bổ sung chế độ đối chiếu.

## 2. Nguyên tắc chung cho mọi giai đoạn

- **Python là đường chuẩn** cho tới khi có PR đổi mặc định riêng, kèm bằng chứng.
- **Ba trạng thái cho từng hàm/đường:** tắt (Python) / đối chiếu (trả Python, so Rust, ghi lệch) / bật (Rust). Giá trị công tắc phải khớp đúng chữ; giá trị lạ coi như tắt (như R0 và R1a đang làm).
- **Nhật ký lệch không chứa dữ liệu bệnh nhân:** chỉ ghi tên hàm, loại lỗi, số lần.
- **Không đổi công thức tiền, không migration phá dữ liệu.** Rust không tự ghi CSDL trước giai đoạn 4. Các view tiền (`effective_charges`, `effective_adjustments`, `active_visit_settlements`) giữ trong PostgreSQL.
- **Mỗi PR một hàm hoặc một nhóm nhỏ**, đủ 5 job CI xanh, job Windows xác nhận nạp đúng tệp Rust dưới `C:\MinhDuc`.
- **Quay lui:** đặt công tắc về tắt trong `clinic.env`, khởi động lại dịch vụ, chạy `KIEM_TRA.bat`. Giữ mã Python ít nhất hai bản phát hành sau khi đổi mặc định; xóa Python phải có chủ dự án duyệt.

## 3. Các giai đoạn

### 3.1. Giai đoạn 1 — Hàm tính thuần, không phải tiền

**Phạm vi.** Đã có: `app/ksk_mau03_bmi.py` (R0, R1a). Ứng viên, xếp theo rủi ro lâm sàng tăng dần:

| Thứ tự | Hàm | Ghi chú |
|---:|---|---|
| 1 | `app/labels.py:35 parse_day`, `:58 local_day`, `:69 show_day` | Ngày dd/mm/yyyy, giờ Việt Nam |
| 2 | `app/m5.py:23 number`, `:30 rounded_number`, `:35 display_number`, `:39 strict_upper` | Số hiển thị trên phiếu xét nghiệm |
| 3 | `app/m5.py:165 age_at`, `app/ksk_mau03_fields.py:132 age_at`, `app/administrative.py:30 months_old` | Tuổi theo tháng; `m5.age_at` ném HTTP 422 khi ngày lấy mẫu trước ngày sinh |
| 4 | `app/m6.py:49 quantity` | Số lượng = liều × số lần × số ngày, định dạng `Decimal.normalize()` |
| 5 | `app/m5.py:173 evaluate` | Cờ H/L/Bất thường của xét nghiệm: ảnh hưởng trực tiếp đọc kết quả |
| 6 | `app/m6.py:18 fold`, `:22 norm_strength` | Chuẩn hóa Unicode: bảng Unicode của Python 3.12 và của crate Rust có thể khác phiên bản |

#### Kiểm kê R2-A trên `cedff1d`

Bảng bao quát 14 hàm còn lại trong danh sách giai đoạn 1. Các vị trí tính tại base. Cột tiền, CSDL và I/O xét trực tiếp trong hàm. “Gián tiếp” ghi rõ nơi kết quả được dùng. Test tích hợp được ghi khi chưa có assertion trực tiếp.

| Hàm tại base | Nhóm | Tiền | CSDL | I/O | Test Python hiện có |
|---|---|---|---|---|---|
| `app/labels.py:35 parse_day` | Kiểm và chuẩn hóa ngày | Không | Không | Không | `tests/test_v041_fixes.py::test_lab_rows_never_drop_lines`, `test_patient_requires_survey_fields_and_normalises_input` |
| `app/labels.py:58 local_day` | Ngày Việt Nam | Gián tiếp dùng lọc báo cáo thu/hoàn | Không | Không | `tests/test_v041_fixes.py::test_lab_rows_never_drop_lines` qua `show_day`, `tests/test_h1_reports.py::test_h1_refunds_waiver_and_timestamp_formats` |
| `app/labels.py:69 show_day` | Định dạng ngày | Không tính tiền | Không | Không | `tests/test_v041_fixes.py::test_lab_rows_never_drop_lines`, `tests/test_print_vn_time.py::test_printed_intake_form_uses_vietnam_time` |
| `app/m5.py:23 number` | Kiểm số xét nghiệm | Không | Không | Không | `tests/test_m5.py::test_m5_invalid_numbers_ranges_and_source_contract` |
| `app/m5.py:30 rounded_number` | Làm tròn số xét nghiệm | Không | Không | Không | `tests/test_m5.py::test_m5_closed_correction_rounding_snapshot_audit_and_print` qua phiếu |
| `app/m5.py:35 display_number` | Định dạng số xét nghiệm | Không | Không | Không | `tests/test_m5.py::test_m5_closed_correction_rounding_snapshot_audit_and_print` qua phiếu |
| `app/m5.py:39 strict_upper` | Đọc cận trên loại trừ | Không | Không | Không | Chưa thấy assertion trực tiếp. `tests/test_m5.py::test_m5_reference_boundaries_sex_no_reference_and_vietnam_sample_age` kiểm cận số thông thường |
| `app/m5.py:165 age_at` | Tuổi khi lấy mẫu | Không | Không | Không | `tests/test_m5.py::test_m5_reference_boundaries_sex_no_reference_and_vietnam_sample_age` |
| `app/ksk_mau03_fields.py:132 age_at` | Tuổi khi khám | Không | Không | Không | `tests/test_ksk_mau03.py::test_ksk_mau03_sqlite` qua biểu mẫu |
| `app/administrative.py:30 months_old` | Tuổi theo tháng | Không | Không | Đọc đồng hồ nếu thiếu `now` | `tests/test_administrative.py::test_child_prescribing_vietnam_boundary` |
| `app/m6.py:49 quantity` | Số lượng cấp thuốc | Gián tiếp đi vào luồng kê/cấp thuốc | Không | Không | `tests/test_m6.py::test_m6_quantity_and_legacy_address` |
| `app/m5.py:173 evaluate` | Cờ và khoảng tham chiếu xét nghiệm | Không | Không | Không | `tests/test_m5.py::test_m5_reference_boundaries_sex_no_reference_and_vietnam_sample_age` |
| `app/m6.py:18 fold` | Chuẩn hóa Unicode trong nghiệp vụ thuốc | Không | Không | Không | `tests/test_m6.py::test_allergy_matching_by_component_case_and_accents` qua đối chiếu thành phần |
| `app/m6.py:22 norm_strength` | Chuẩn hóa hàm lượng thuốc | Không | Không | Không | `tests/test_m6.py::test_m6_clinical_prescription_end_to_end` qua gộp thuốc |

R2-A chọn một hàm, `show_day`, vì đã có test định dạng và chỉ đổi cách trình bày. Python tiếp tục chuẩn hóa múi giờ qua `local_day`. Rust đối chiếu phần đổi thứ tự ngày, tháng, năm trên cùng chuỗi đầu vào. Các hàm liên quan đến kiểm ngày nhập, tuổi, xét nghiệm và thuốc giữ đường hiện tại. Xem [công tắc và cách kiểm](RUST.md).

Không đưa vào giai đoạn này: `app/document_signatures.py:96 content_hash` (phải trùng từng byte với `json.dumps(..., ensure_ascii=False, sort_keys=True, separators=(',', ':'))`, lệch là chữ ký cũ mất hiệu lực); `app/stock.py:53 amount` và `app/domain.py:34 invoice_balance` là tiền, để giai đoạn 5.

**Chạy song song và đối chiếu.** Công tắc riêng `MINHDUC_RUST_<TÊN>` nhận `shadow` hoặc `1`. Chế độ đối chiếu như R1a: Python trả kết quả, Rust chỉ để so. Lỗi của Python giữ nguyên; Rust lỗi không được làm hỏng thao tác.

**Test tương đương.**
- *Golden:* mọi fixture test hiện có, chạy qua đúng đường gọi thật (ví dụ `evaluate` qua API phiếu xét nghiệm, `quantity` qua lưu đơn thuốc).
- *Differential có seed:* tối thiểu 10.000 ca mỗi hàm như R0, cộng ca biên: chuỗi rỗng, dấu phẩy/chấm, số rất lớn, `NaN`/`Infinity`, chữ số toàn hình (`１６０`), 29/02, mốc 17:00 UTC (đổi ngày Việt Nam).
- *Lỗi tương đương:* cùng loại lỗi hoặc cùng mã HTTP và cùng câu tiếng Việt.

**Tiêu chí đổi mặc định.** Trùng 100% trên golden và differential ở cả Linux (`test`) và Windows (`windows-build-exe` đang chạy `tests/test_ksk_mau03_bmi.py`); chạy đối chiếu trên máy chủ thật **ít nhất 4 tuần, 0 lệch**, có ghi số lần gọi; 5 job CI xanh; chủ dự án duyệt.

**Dừng/quay lui.** Một lệch chưa giải thích được trong 1 tuần: tắt công tắc hàm đó. Hai hàm liên tiếp phải sửa hợp đồng đầu vào mới trùng: dừng giai đoạn, xem lại cách làm. Build Windows hỏng vì công cụ Rust quá 2 lần trong một tháng: dừng.

**Bộ cài, máy chủ, máy trạm, CI.** Vẫn một tệp `.pyd`; mỗi hàm thêm vài KB (*ước tính*, theo R0 cả crate kèm PyO3 là 94.476 byte nén). Tệp `.pyd` tự build chưa ký số; nếu Windows chặn nạp, mã bắt `ImportError`/`OSError` và dùng Python. Chưa kiểm trên máy bật Smart App Control [CẦN ĐỐI CHIẾU]. Không thêm tiến trình, RAM không đáng kể trên i3/8 GB. Máy trạm Windows 7 + Chrome 109 không đổi vì chỉ dùng trình duyệt. LAN/offline không đổi. CI: thêm `cargo test`, `cargo clippy -D warnings`, `cargo fmt --check` vào job `test` hiện có; đã làm ở R1b, bước này chạy 16 giây trên CI run 48592373831 của PR #106 (thời điểm bắt đầu/kết thúc của bước, lấy qua API GitHub).

**Ước tính.** 1–2 ngày công mỗi hàm sau khi xong khung R1b; 15 hàm, tổng 3–6 tuần một người (*ước tính*: R0 là một hàm 3 dòng Python cộng toàn bộ đóng gói và CI; các hàm sau dùng lại đóng gói nên phần chính là test).

### 3.2. Giai đoạn 2 — Xuất PDF, Excel, Word và in

**Phạm vi.** Các tệp ở bảng mục 1, dùng reportlab 4.5.1, openpyxl 3.1.5, python-docx 1.2.0 (`requirements.lock`). PDF lấy phông có sẵn của hệ điều hành: trên Windows là `C:/Windows/Fonts/arial.ttf` (`app/forms.py:377`, `app/print_forms.py:26`), trên Linux là DejaVu hoặc Liberation. Đầu ra là tệp, không ghi CSDL. Thứ tự đề xuất: Excel trước (so từng ô bằng openpyxl), rồi PDF bảng đơn giản (phiếu kho, `stock_exports`), rồi mẫu in có phân trang và chữ ký (`form_pagination`, `s2c_forms`), Word sau cùng.

**Chạy song song và đối chiếu.** Công tắc theo từng mẫu. **Không chạy đối chiếu PDF trên máy thật lúc đang khám:** số khe xuất mặc định là 1, tối đa 2 (`CLINIC_EXPORT_SLOTS`, `app/resources.py:49`), hết khe thì trả 503 (`app/resources.py:98`); chạy hai đường làm khe bận gấp đôi. Đối chiếu làm trong CI và bằng lệnh chạy ngoài giờ trên dữ liệu giả lập.

**Test tương đương.** Không so từng byte (PDF có thời điểm, nén, tập con phông). So: (a) chữ trích xuất theo đúng thứ tự dòng; (b) số trang và chỗ ngắt trang; (c) ảnh từng trang ở 150 dpi, khác biệt điểm ảnh dưới ngưỡng phải chốt với chủ dự án; (d) Excel: giá trị, kiểu số, định dạng, độ rộng cột từng ô; (e) mở được trong Chromium 109 (job `browser-chromium-109`) và in thử trên máy in của phòng khám; (f) hình thức đối chiếu bộ mẫu `docs/ui-mau/BoMau_33_ban_repo.pdf`. So riêng trên từng nền tảng vì phông khác nhau.

**Tiêu chí đổi mặc định.** (a)–(f) đạt cho mọi mẫu trong nhóm; chủ dự án duyệt bản in thật; thời gian không kém C5 (in PDF trung vị 0,121 s, P95 0,139 s).

**Dừng/quay lui.** Thư viện Rust thiếu tính năng (lặp tiêu đề bảng nhiều trang, ngắt dòng tiếng Việt, ảnh chữ ký) làm phải tự vẽ lại hơn 30% số mẫu: dừng sau phần Excel. Bộ cài tăng quá 20%: xem lại thư viện.

**Bộ cài, máy chủ, máy trạm, CI.** `.pyd` lớn thêm vài MB nếu kèm thư viện PDF (*ước tính, cần đo*). Máy trạm chỉ mở tệp tải về: phải giữ định dạng PDF mà trình xem của Chrome 109 mở được. CI thêm công cụ dựng ảnh trang PDF (ví dụ poppler) cho job `test`.

**Ước tính.** 6–10 tuần một người (*ước tính*: khoảng 2.600 dòng mã bố cục; phần lớn thời gian là chỉnh lệch hình ảnh, không phải viết mã).

### 3.3. Giai đoạn 3 — Đọc báo cáo

**Phạm vi.** `app/charge_queries.py` (`DUES_SQL`, `FINANCIAL_DUES_SQL`, `orders_sql`), `app/queue_counts.py`, `app/work_queues.py`, `app/s2e_reports.py`, `app/manager_visits.py`, `app/stock.py:141 stock_rows` và `:197 stock_report`, tổng quan `app/main.py:836`.

**Kiến trúc phải chọn.** (A) PyO3 trong cùng tiến trình: Python vẫn chạy SQL, Rust chỉ gom kết quả. Lợi ích nhỏ vì phần nặng là SQL. (B) Một tiến trình Rust riêng nghe `127.0.0.1`; Python giữ đăng nhập, CSRF, phân quyền rồi chuyển tiếp yêu cầu đọc đã xác thực. (B) mới là bọc dần đúng nghĩa nhưng thêm một dịch vụ Windows, nhật ký, cập nhật và quay về trong `MinhDuc.Install.psm1`. Nếu mở giai đoạn này, đề xuất (B) và **dùng chung đúng câu SQL** (một nguồn) để không sao chép công thức tiền nằm trong view.

**Giao dịch.** Giữ như `app/database.py`: `SET TRANSACTION READ ONLY`, `statement_timeout` 30 s, tài khoản `clinic_app` không phải superuser.

**Chạy song song và đối chiếu.** Python gọi cả hai, so JSON, trả kết quả Python. Gấp đôi truy vấn nên chỉ bật từng báo cáo.

**Test tương đương.** Chạy hai đường trên bộ dữ liệu C5 (20.000 bệnh nhân, 22.000 lượt, hơn 132.000 khoản phí) và mọi `lan_tests` có đọc; JSON trùng tuyệt đối. Ma trận vai trò × đường dẫn phải trả cùng mã và cùng trường (lễ tân không thấy công nợ).

**Tiêu chí đổi mặc định.** 0 lệch; đạt ngưỡng C5 (trung vị ≤ 1,5 s, P95 ≤ 3 s) và không chậm hơn Python; ít nhất 4 tuần đối chiếu; `windows-install-e2e` cài, cập nhật, quay về, gỡ có dịch vụ mới; `KIEM_TRA` kiểm dịch vụ mới.

**Dừng/quay lui.** Bất kỳ lệch quyền nào: tắt ngay. RAM dịch vụ vượt 500.000.000 byte (ngưỡng C5) hoặc cập nhật lỗi trong e2e: dừng.

**Bộ cài, máy chủ, máy trạm, CI.** Thêm một tệp `.exe` cỡ 5–10 MB chưa nén (*ước tính, cần đo*), một dịch vụ, RAM thêm 20–50 MB (*ước tính*). Chỉ nghe loopback, không mở cổng LAN. Tệp `.exe` chưa ký có thể bị Smart App Control hoặc phần mềm diệt virus chặn; quy định của dự án là không hướng dẫn tắt Smart App Control, nên phải quyết định ký mã (mục 5). Máy trạm không đổi.

**Ước tính.** 6–10 tuần một người, gồm phần cài đặt dịch vụ mới (*ước tính*).

### 3.4. Giai đoạn 4 — Ghi dữ liệu, chưa phải tiền

**Phạm vi.** Nhập/xuất kho (`app/stock.py`), luồng lâm sàng của `app/workflows_v042.py`, `app/workflows_v050.py`, `app/m5.py`, `app/m6.py`, `app/imaging.py`, `app/administrative.py`, `app/patient_catalog.py`, KSK. Rust phải làm đúng giao thức của `app/database.py:89–120`: khóa sao lưu dùng chung `764209432` (đang sao lưu thì 503), khóa ghi toàn cục `764209431` chờ tối đa 5 s, khóa danh mục `764209433`, kiểm dung lượng trống trước khi ghi (`app/storage.py:58`, trả 507), kiểm lại vai trò trong giao dịch (`app/self_review.py:37 require_current_roles`), mã thao tác chống ghi hai lần, nhật ký `audit_log`.

**Chạy song song và đối chiếu.** Không ghi thật hai lần. Cách so: (a) phát lại kịch bản một ngày khám C4 (`lan_tests/test_mot_ngay_kham.py`) trên hai CSDL mới, một bên Python, một bên Rust, so mọi bảng sau khi bỏ id và thời điểm; (b) chạy thử trong giao dịch rồi ROLLBACK để so thay đổi dự kiến; (c) bật từng đường ít rủi ro trước, ví dụ ghi dấu hiệu sinh tồn.

**Tiêu chí đổi mặc định.** Mọi `lan_tests` có ghi (đồng thời, gửi lại, mất kết nối, kiểm dữ liệu khi khởi động `scripts/check_startup_data.py`) đạt trên đường Rust; phát lại trùng; diễn tập khôi phục `lan_tests/test_s4b1_restore.py` (S-4b-1, PR #104) đạt.

**Dừng/quay lui.** Sai lệch dữ liệu, thiếu nhật ký hoặc vi phạm thứ tự khóa: tắt ngay. Không có người rà được mã Rust: dừng.

**Bộ cài, máy chủ, máy trạm, CI.** Như giai đoạn 3. CI phải chạy `lan_tests` cho cả hai đường: job `test` dài thêm gần bằng phần `lan_tests` hiện có (*cần đo*; mốc job `test` trong PR #95 là 46 phút 48 giây).

**Ước tính.** 3–5 tháng một người (*ước tính*: khoảng 4.750 dòng ở các tệp có ghi dữ liệu, giao thức khóa và kiểm thử đồng thời).

### 3.5. Giai đoạn 5 — Tiền và quyết toán, làm cuối cùng

**Phạm vi.** `app/domain.py` (`invoice`, `invoice_balance`, `invoice_review_reason`); thu tiền `app/main.py:799` với trần tạm thu `PROVISIONAL_CAP` 5.000.000 đồng và 3 lần phần đã có giá (`app/main.py:788–796`); đề nghị và duyệt điều chỉnh; `app/manual_prices.py`; sửa giá, hoàn tác giảm, trả thuốc với công thức ghi giảm làm tròn lũy kế (`app/workflows_v050.py`); `app/s2e_settlements.py`, `app/financial_state.py`, `app/self_review.py`, `app/ksk_billing.py`; `app/stock.py:53 amount` (VAT). View tiền giữ nguyên trong PostgreSQL.

**Nguyên tắc.** Không đổi công thức; tiền là số nguyên đồng; Rust chỉ thay phần Python.

**Chạy song song và đối chiếu.** Đối chiếu mọi lần tính hóa đơn/số dư (đọc) ít nhất một tháng; chỉ chuyển phần ghi tiền sau khi phần đọc trùng tuyệt đối.

**Test tương đương.** Phát lại C4 và các ca đã có trong `docs/RA_SOAT_2026-11-25.md`: ca tiền T1–T3, ca quyền lúc thu tiền Q1–Q2. Kiểm bất biến của `invoice_balance` (`app/domain.py:34`) bằng sinh ngẫu nhiên: `known_due` và `refund_due` không âm và không cùng dương; còn khoản chưa có giá thì `due` rỗng và `refund_due` bằng 0; mọi khoản đã có giá thì `known_due − refund_due = charged − paid`.

**Tiêu chí đổi mặc định.** Lệch 0 đồng; chủ dự án và người làm kế toán duyệt.

**Dừng/quay lui.** Lệch 1 đồng: tắt ngay, Python tiếp tục là đường chuẩn.

**Ước tính.** 2–3 tháng một người (*ước tính*: 827 dòng ở các tệp tiền cộng phần thu tiền trong `main` và `workflows_v050`; bộ test tiền hiện có lớn, phải chạy lại toàn bộ).

## 4. Tổng chi phí và ảnh hưởng

Làm cả 5 giai đoạn: khoảng 9–14 tháng công một người biết Rust và nghiệp vụ (*ước tính*, cộng từ các mục trên; chưa có số đo năng suất thực tế). Trong suốt thời gian đó phải bảo trì song song hai ngôn ngữ.

| Hạng mục | GĐ 1 | GĐ 2 | GĐ 3–5 |
|---|---|---|---|
| Kích thước bộ cài | +94.476 byte đã đo cho cả crate R0 | + vài MB (*ước tính*) | + 5–10 MB (*ước tính*) |
| Tiến trình trên máy chủ | không thêm | không thêm | + 1 dịch vụ |
| RAM máy chủ i3/8 GB | không đáng kể | có thể giảm khi xuất | + 20–50 MB (*ước tính*) |
| Máy trạm Win 7 + Chrome 109 | không đổi | chỉ mở tệp tải về | không đổi |
| LAN/offline | không đổi | không đổi | thêm cổng loopback |
| CI | khoảng + 1 phút (*ước tính*) | + dựng ảnh trang PDF | + chạy `lan_tests` hai đường |

## 5. Giả định ngầm và điểm chủ dự án cần quyết định

1. **Mục tiêu đổi sang Rust là gì?** Nếu là tốc độ: số đo C5 đã đạt ngưỡng với biên rộng. Nếu là "tiền đúng": thêm test và rà soát rẻ hơn viết lại; đợt rà soát này vẫn tìm thấy lỗi ở mã Python bằng test.
2. **Ai đọc và bảo trì mã Rust?** `AGENTS.md` giao việc rà PR cho Claude, chủ dự án là người bấm Merge. Chưa có quy định ai sửa mã Rust khi cần gấp mà không có công cụ AI; mỗi giai đoạn thêm Rust là thêm phần mã chỉ người biết Rust sửa được.
3. **Có ký mã cho tệp `.pyd`/`.exe` không?** Giai đoạn 1–2 có đường lui tự động về Python khi tệp bị chặn. Từ giai đoạn 3, dịch vụ Rust bị Smart App Control hoặc phần mềm diệt virus chặn là mất chức năng nếu không thiết kế đường lui tương tự; ký mã giảm rủi ro này nhưng tốn chi phí chứng thư.
4. **Có chấp nhận thêm dịch vụ Windows thứ hai không** (giai đoạn 3–5).
5. ~~**Giữ Python 3.12 hay chuyển `abi3`** cho tệp `.pyd`.~~ Chủ dự án chốt chuyển `abi3` ngày 10/12/2026; đã làm ở R1b.

**Cổng mở giai đoạn 3:** chỉ mở khi có ít nhất một trong hai: số đo trên máy chủ thật vượt ngưỡng C5, hoặc chủ dự án chốt mục tiêu khác ngoài tốc độ và có người bảo trì Rust. Không có thì dừng sau giai đoạn 2.

## 6. Bước tiếp theo

- **Đã làm (R1a, PR #105):** `MINHDUC_RUST_CORE=shadow` cho BMI; test ở `tests/test_ksk_mau03_bmi.py`.
- **Đã làm (R1b, PR #106), chưa thêm hàm Rust mới:**
  1. Công tắc theo hàm trong `app/rust_core.py` (`FUNCTIONS`): mỗi hàm một biến `MINHDUC_RUST_<TÊN>`, BMI giữ `MINHDUC_RUST_CORE`. Chỉ nhận đúng `shadow` hoặc `1`; giá trị khác là Python.
  2. Chạy đối chiếu đếm số lần gọi, số lệch, số lần Rust báo lỗi của từng hàm. Ở chế độ LAN, số đếm cộng dồn vào `C:\ProgramData\MinhDuc\logs\rust-doi-chieu.json`; 2 worker ghi chung qua khóa liên tiến trình; tệp không có tham số hay kết quả. `KIEM_TRA` có một dòng *"Công tắc Rust: …"* cho mỗi hàm: tắt, đối chiếu (số lần gọi, số lệch, đếm từ ngày nào) hoặc bật; có lệch hoặc lỗi Rust thì KHÔNG ĐẠT. Test: `tests/test_rust_switches.py`.
  3. `.pyd` dạng `abi3-py312`, tên `_minhduc_core.pyd`; `windows-install-e2e` kiểm cài mới nạp đúng tệp này và CAP_NHAT xóa tệp R0 `_minhduc_core.cp312-win_amd64.pyd`.
  4. `cargo fmt --check`, `cargo clippy -D warnings`, `cargo test` (4 bài) trong job `test`.
- **Chạy đối chiếu trên máy chủ thật, khi chủ dự án đồng ý:** mở `C:\ProgramData\MinhDuc\clinic.env` bằng quyền quản trị, thêm dòng `MINHDUC_RUST_CORE=shadow`, khởi động lại dịch vụ MinhDuc. Sau đó chạy `KIEM_TRA.bat` định kỳ, xem dòng *"Công tắc Rust: BMI Mẫu 03"*: số lần gọi phải tăng, số lệch và số lỗi Rust phải là 0. Tiêu chí đổi mặc định ở mục 3.1 (ít nhất 4 tuần, 0 lệch). Muốn dừng: xóa dòng đó, khởi động lại dịch vụ; tệp số đếm vẫn giữ để đối chiếu.
- **R2-A:** kiểm kê giai đoạn 1 và thử đối chiếu `labels.show_day` theo mục 3.1. `parse_day` và `local_day` vẫn dùng Python.
- **R2-B:** thêm đối chiếu `parse_day` và hai hàm `age_at` riêng của M5 và Mẫu 03. Job Windows chạy bốn hàm ngày trên wheel vừa dựng. KIEM_TRA hiển thị số đếm từng công tắc. Xem [cách kiểm và bật đối chiếu](RUST.md).
- **R2-C:** đối chiếu `number`, `rounded_number`, `display_number` và `strict_upper` của M5. Đã có đặc tả Python trực tiếp và sửa phép kiểm giới hạn tuyệt đối `1e15` theo phê duyệt của chủ đầu tư. Xem [hợp đồng Decimal và bước kiểm native](RUST.md#số-xét-nghiệm-m5-ở-r2-c).
- **R2-E:** đối chiếu `m5.evaluate` với các hàm số Rust R2-C. Kiểm cận thường và cận loại trừ, tuổi, giới, định tính, chữ số Unicode và cờ Decimal. Xem [hướng dẫn Rust](RUST.md).
- **R2-F:** đối chiếu `administrative.months_old`, giữ mốc đủ tháng theo số ngày sinh. Python chốt ngày Việt Nam trước khi chuyển hai ngày đã chuẩn hóa sang Rust. Xem [công tắc và bước kiểm native](RUST.md#tuổi-theo-tháng-ở-r2-f).

### R2-D

`app/m6.py` chạy đối chiếu riêng cho `fold` và `norm_strength`. Quy tắc đã duyệt bỏ ký tự định dạng vô hình để tên thuốc cùng cách viết vẫn khớp dị ứng. Bộ test khóa NFC/NFD, đ/Đ, NBSP, ký tự định dạng, ranh giới từ và đối chiếu ít nhất 10.000 mẫu cho mỗi hàm. Công tắc, cách chạy Windows native và số đếm nằm trong [hướng dẫn Rust](RUST.md).
