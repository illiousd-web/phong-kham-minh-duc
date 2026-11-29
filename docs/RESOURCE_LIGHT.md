# Profile tiết kiệm tài nguyên — Issue #3

Base `main`: `0058564` (LAN v0.4 đã merge). Mục tiêu cố định: i3-10105 4 nhân/8 luồng, RAM 8 GB, SSD 256 GB, Windows 11 Pro. Không đề xuất nâng cấp phần cứng. Chưa khẳng định đủ tài nguyên vì chưa có số đo dung lượng trống, SMART, ứng dụng nền và tải thực tế từ máy này.

## Tiến trình và bộ nhớ

| Tham số | v0.4 trước | Profile hiện tại |
|---|---:|---:|
| Worker Uvicorn | 2 | 1 |
| Pool mỗi worker | min1/max16 | min1/max4 |
| Tổng kết nối app tối đa | 32 | 4 |
| Luồng xử lý đồng bộ mỗi worker | mặc định AnyIO40 | 8 |
| Concurrent request giới hạn | 80/worker | 48/worker (v0.5) |
| Xuất biểu mẫu song song | Không có giới hạn riêng | 1/worker, trả 503/Retry-After khi bận |

Các biến trong `deploy/windows/clinic-8gb.env.example` được kiểm số nguyên/phạm vi và quan hệ: worker1–2, poolmax1–8, min<=max<=thread limit, tổng pool<=12. Mặc định dùng 1/4; chỉ người quản trị đổi sau đo lại. Pool trả bớt kết nối nhàn rỗi sau 60 giây và chỉ dùng một thread quản lý nền. Lifespan đóng pool khi tắt. Việc ghi nhật ký HTTP bổ sung chuyển khỏi event loop sang threadpool, không bỏ audit hoặc cơ chế transaction.

Với Windows 11/Defender và app khác, không dùng toàn bộ 8 GB cho PostgreSQL. Mục tiêu trước chạy có khoảng 2 GiB RAM khả dụng; đây là ngưỡng vận hành để kiểm tra, không phải bảo đảm mọi workload nằm trong 2 GiB. RSS cộng các worker đếm trùng trang shared; dùng thêm USS để đánh giá bộ nhớ private. Chưa đo Windows i3 thật.

## PostgreSQL 17

File `deploy/postgresql/minhduc-8gb.conf` cần admin áp dụng trong cửa sổ bảo trì, backup cấu hình và restart. Không có lệnh tự chỉnh máy phòng khám. Dùng quyền runtime hạn chế và HBA/SCRAM như v0.4.

- max_connections20, shared_buffers128 MiB, effective_cache_size2 GiB (chỉ là gợi ý planner, không cấp phát sẵn 2 GiB).
- work_mem4 MiB, hash_mem_multiplier1, maintenance_work_mem64 MiB; autovacuum2 worker, tối đa32 MiB/worker. work_mem cấp cho từng operation, không phải giới hạn toàn bộ query/process; không nhân đơn giản work_mem với connections để cam kết mức RAM tuyệt đối.
- Giảm song song query/maintenance; temp_file_limit256 MiB/backend. Query quá lớn có thể thất bại có kiểm soát, không tăng work_mem không giới hạn.
- min_wal_size80 MiB/max_wal_size512 MiB, wal_buffers8 MiB, checkpoint10 phút, completion_target0.9. `max_wal_size` là mục tiêu mềm, **không phải hard cap**; WAL vẫn có thể vượt khi checkpoint/replication/transaction dài. Không xóa WAL. max_slot_wal_keep_size512 MiB áp dụng cho slot nếu sau này có dùng; hệ thống này chưa triển khai replica/PITR.
- Giữ **fsync=on, synchronous_commit=on, full_page_writes=on, autovacuum=on**. Không giảm độ bền ghi để đổi lấy kết quả benchmark.
- Collector giữ 7 tên log theo thứ, ghi đè khi xoay thời gian sau một tuần. Mỗi file vẫn có thể tăng khi lỗi dồn dập; không gọi đó là giới hạn byte cứng. Báo động khi thư mục log PG vượt1 GiB; sửa nguyên nhân lỗi và xử lý log theo quy trình, không xóa audit DB. Không log SQL/parameters chứa nội dung khám hoặc mật khẩu. App operational log quay vòng khoảng40 MiB, khóa liên tiến trình khi rotate để không ghi nhầm file cũ nếu admin chọn2 worker. Không dùng log HTTP có query chứa thông tin tìm kiếm.

Admin xác minh sau restart qua psql/pgAdmin (không chép mật khẩu vào command line):

```sql
SHOW max_connections; SHOW shared_buffers; SHOW work_mem;
SHOW fsync; SHOW synchronous_commit; SHOW full_page_writes;
SHOW listen_addresses; SHOW logging_collector;
SELECT name,setting,unit,pending_restart FROM pg_settings
WHERE name IN ('max_connections','shared_buffers','work_mem','maintenance_work_mem','autovacuum_work_mem');
```

Runtime vẫn kiểm optimistic version, idempotency và advisory lock trước read-check-write; các thay đổi nghiệp vụ và audit cùng transaction. Phiên/CSRF/HTTPS/CIDR/phân quyền giữ nguyên. Không purge bệnh nhân hoặc audit để “tối ưu”.

## Dung lượng và backup

SSD 256 GB danh nghĩa thường hiện khoảng 238 GiB trước khi chia phân vùng và cài Windows. Dự trù chỗ cho Windows Update, chương trình, PostgreSQL, tệp đính kèm, 14 bản sao lưu tại máy chủ, chỗ tạo bản mới, chỗ khôi phục riêng và 10 GiB dự phòng.

- LAN từ chối giao dịch ghi khi volume dữ liệu dưới ngưỡng10 GiB. Đọc health và công cụ OS vẫn dùng để chẩn đoán. Ngưỡng test256 MiB chỉ dùng ở workspace giả lập nhỏ, không sao chép sang config phòng khám.
- Uploadmax5 MiB, tổngattachments2 GiB, body6 MiB; cho phép hạ giới hạn tệp, không tăng quá5 MiB. Không lưu DICOM/phim/ảnh gốc lớn. Khi thay attachment, chỉ bỏ tệp cũ không còn tham chiếu sau commit thành công, trong khóa đồng bộ với backup. Rollback giữ nguyên tệp cũ; chỉ dọn tệp mới sau khi xác minh DB không tham chiếu. Mất ACK COMMIT hoặc DB chưa sẵn sàng thì giữ tệp chờ đối chiếu, không xóa nhầm tệp đã commit. Không có dọn hàng loạt tệp bệnh nhân.
- Export giữ đủ nội dung, giới hạn1tác vụ/worker và10 MiB đầu ra; lượt có hơn200 chỉ định trả lỗi thay vì tải toàn bộ vào RAM hoặc cắt im lặng. Tài liệu xuất không lưu cache server; Downloads phía máy trạm vẫn cần chính sách riêng.
- Backup mới stream TAR vào AES-GCM, chỉ giữ dump DB tạm và output mã hóa. Tránh bản sao toàn bộattachments và TAR plaintext trên SSD; format/GCM/manifest cũ vẫn đọc được. Khóa ứng dụng được giữ trong lúc đọc snapshot/tệp, nên chạy ngoài giờ; không bỏ khóa để tăng tốc.
- Trước dump, bộ cài Windows kiểm dung lượng với 10 GiB dự phòng, khoảng hai lần dung lượng CSDL và tệp đính kèm, cộng 64 MiB. Ngân sách thư mục sao lưu là 20 GiB. Bộ cài giữ tối đa 14 bản đã kiểm trên máy chủ. Khi vượt ngân sách hoặc thiếu chỗ, chương trình chỉ dọn theo quy tắc giữ bản đã kiểm trong [hướng dẫn cài đặt](CAI_DAT_TUNG_BUOC.md).
- Restore vào đích DB/tệp rỗng như v0.4; cần đủ chỗ plaintext TAR/tệp/dump và đích riêng. Không restore đè hay gọi hai tài nguyên DB/filesystem là transaction nguyên tử. Diễn tập trên dữ liệu giả lập, không khẳng định RTO khi chưa đo ở máy thật.

`scripts.storage_status` chỉ báo tổng dung lượng, số kết nối và cảnh báo; không trả tên bệnh nhân, tên tệp hoặc mật khẩu. Có thể cấu hình CLINIC_PG_LOG_DIR để đọc tổng log PG nếu tài khoản đủ quyền. Không nâng quyền DB runtime chỉ để đọc log.

## Preflight Windows

`Preflight.ps1` chỉ gọi các API đọc Windows và `--version`; report chỉ gồm field được chọn: OS/CPU/RAM, C: size/free, trạng thái vật lý/SMART nếu có, IPv4 private, listener8443/5432, Python/PostgreSQL version, Defender/Firewall và nhómprocess theo tên ứng dụng phổ biến/Other. Không ghi host/user name, serial, MAC, ID phần cứng, command line, cửa sổ tài liệu, env credential hoặc tệp bệnh nhân.

Không tự đổi cấu hình/dịch vụ, không gọi tắt bảo vệ; chỉ ghi JSON khi operator yêu cầu `-OutputPath`, dùng CreateNew không ghi đè. Thiếu quyền/API/SMART phải hiện UNKNOWN/WARN. Script không kết nối PostgreSQL hay đọc mật khẩu. Test fixture không thay bằng chứng SMART hoặc Windows 11 thật. Không public report IP LAN.

## Đo và nghiệm thu

Có harness `scripts.benchmark_lan` tạo/xóa container PostgreSQL của riêng nó, không nhận URL database phòng khám. So mã v0.4 từ git archive main 0058564 với mã mới trên cùng workload1000 hồ sơ giả, ba phiênHTTPS, 210 request/round, PDF, quyền sai, ngắt socket trước đọc kết quả rồi retry cùng idempotency key. Giữ fsync/commit/full_page_writes on; đo appRSS/USS/CPU, snapshot RAM riêng các tiến trìnhPG, dung lượngDB/WAL và IO/đĩa tạm backup. Load generator không tính vào app memory. SốIO0 có thể do page cache, không phải khẳng định không ghi SSD.

Chạy hai lần riêng, không chạy pytest hoặc tải cài gói cùng lúc:

```sh
# Chỉ môi trường phát triển Linux có Docker local, PostgreSQL client17, dependencies-test.
python -m scripts.benchmark_lan --baseline-ref 0058564 --iterations 30 --output test_evidence/benchmark.json
```

Bằng chứng và giới hạn đo nằm trong [báo cáo Issue #3](ISSUE3_VALIDATION.md). Không dùng số Linux để suy ra máy Windows i3 đã đạt. Nghiệm thu ở phòng khám cần Preflight thực tế, ba máy hiện có, ca mô phỏng giờ cao điểm, Task Manager/Resource Monitor theo dõi commit/RAM/CPU/disk, thử mất mạng và restore riêng. Không tắt bảo mật khi đo.

## v0.5: sáu trình duyệt và kết nối nhàn rỗi

Giữ 1 worker, pool4 và 8 luồng, giới hạn Uvicorn hữu hạn 48 kết nối/yêu cầu, keep-alive nhàn rỗi 2 giây. Uvicorn tính cả kết nối nhàn rỗi và kết nối dự phòng của Chrome vào hạn mức: 24 gây 503 ngay khi tải JavaScript của sáu phiên, dù không có tác vụ nặng. Kiểm thử đã tái hiện lỗi, vì vậy nâng riêng hạn mức kết nối lên 48, giảm keep-alive từ 5 xuống 2 giây; không tăng pool/worker/luồng/xuất biểu mẫu, không tắt hạn mức hay bảo mật. Kiểm thử v0.5 yêu cầu mọi tài nguyên của sáu phiên HTTPS tải thành công. Xem số đo Linux giả lập trong `benchmarks/v050-linux-synthetic.json`; chưa phải số đo Windows phòng khám.

## R2b — 10 phiên và sao lưu trên runner Windows

Job `windows-install-e2e` chạy bản EXE với 1 worker, pool tối đa 4 và
PostgreSQL 17 nạp `deploy/postgresql/minhduc-8gb.conf`. Job kiểm ba thiết lập
`fsync`, `synchronous_commit` và `full_page_writes` đều bật. Mười phiên
Chromium độc lập đăng nhập lễ tân, cùng gửi yêu cầu tạo hồ sơ giả lập trước,
trong và sau lần sao lưu. Ca đo kiểm bản sao lưu đã xác minh và đếm được
yêu cầu thực sự gặp khóa sao lưu.

RAM là working set cộng theo cây tiến trình của từng dịch vụ, lấy mẫu mỗi
50 ms cộng thời gian đọc số đo. Tổng RAM có thể đếm lặp vùng chia sẻ của
PostgreSQL. CPU tính theo tổng thời gian CPU của các tiến trình trong mỗi mẫu
trên toàn bộ CPU logic của runner. Chromium, trình đo và tiến trình chạy
công cụ sao lưu nằm ngoài hai cây dịch vụ được đo. Dung lượng PostgreSQL
trên đĩa gồm thư mục dữ liệu cụm, trong đó có CSDL, WAL và nhật ký.

### Kết quả ngày 29/11/2026

Runner GitHub dùng Windows Server 2025, CPU AMD EPYC 9V74 với 4 CPU logic,
RAM 15,99 GiB và ổ C 149,89 GiB, còn trống 24,13 GiB sau ca đo với Chromium 156.
Máy phòng khám dùng Windows 11, i3-10105, RAM 8 GB và SSD 256 GB.
Chưa đo tải này trên máy phòng khám.

| Tiến trình | RAM trung bình | RAM đỉnh | CPU trung bình | CPU đỉnh |
|---|---:|---:|---:|---:|
| Minh Đức | 147,94 MiB | 166,91 MiB | 12,47% | 31,56% |
| PostgreSQL | 240,17 MiB | 288,83 MiB | 7,03% | 42,99% |
| Hai dịch vụ, cộng theo từng mẫu | 388,11 MiB | 435,32 MiB | 19,50% | 55,28% |

- 43 mẫu trong 2,724 giây. 74 lượt ghi thành công. 166 yêu cầu ghi nhận
  HTTP 503 với thông báo đang sao lưu. Một bản sao lưu mã hóa 3,85 MiB
  được tạo và xác minh trong 2,400 giây.
- Sau ca đo, mã và môi trường Python của Minh Đức chiếm 321,11 MiB,
  thư mục dữ liệu Minh Đức chiếm 402,39 MiB. Cụm dữ liệu PostgreSQL
  chiếm 163,36 MiB, trong đó CSDL Minh Đức chiếm 59,89 MiB.
  Dữ liệu giả lập ở ca này chưa có tệp đính kèm.

[Nhật ký và số đo JSON trên runner Windows](https://github.com/illiousd-web/phong-kham-minh-duc/actions/runs/46231839733)

### Anh Tuấn kiểm tra ổ C

1. Trên máy chủ, mở thư mục `C:\MinhDuc\deploy\windows`. Bấm đúp
   **KIEM_TRA.bat** rồi bấm **Có** nếu Windows hỏi.
2. Trong báo cáo, tìm dòng **Ổ dữ liệu còn trống từ 20 GB** và đọc số
   **Còn trống**. Mức 20 GB là ngưỡng báo của công cụ. Mức khuyến nghị
   trước khi cài hoặc nhập dữ liệu là ít nhất **40 GiB trống trên ổ C**,
   hoặc hơn nếu phép tính bên dưới cho kết quả cao hơn.
3. Nếu còn ít hơn mức khuyến nghị, gửi báo cáo cho người hỗ trợ trước khi
   nhập dữ liệu. Giữ nguyên thư mục sao lưu và dữ liệu PostgreSQL.

Với CSDL đo được 59,89 MiB, dành **838,44 MiB** cho 14 bản sao lưu.
Tính thêm hai lần dung lượng CSDL cho bản mới và dump tạm, hai lần cho
khôi phục riêng, dung lượng chương trình và cụm PostgreSQL, 10 GiB dự phòng
và 64 MiB chi phí tạo bản. Khoản này làm tròn lên **12 GiB** với dữ liệu giả lập.
Giữ mức khuyến nghị **40 GiB trống trước khi cài hoặc nhập dữ liệu** để có
chỗ cho Windows Update, nhật ký và dữ liệu tăng thêm.

Khi dữ liệu tăng, tính mỗi bản sao lưu bằng dung lượng CSDL cộng tệp
đính kèm hoặc kích thước bản sao lưu đã kiểm nếu bản đó lớn hơn. Dùng mức
cao hơn giữa phép tính đã cập nhật và 40 GiB.
