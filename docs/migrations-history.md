# Lịch sử migration

Hai lần nén chuỗi migration thành bản gốc. Mỗi lần: DB nào cũng DỰNG LẠI từ bản gốc (không chuyển dữ liệu), luật "migration chỉ thêm" áp dụng lại từ đó.

| Lần | Ngày | Quyết định | Nén gì | Xem nguyên văn chuỗi cũ |
|---|---|---|---|---|
| 2 | 29/11/2026 | ADR 0269 mục C | toàn bộ chuỗi theo gói (236 file của 16 gói trong repo này + chuỗi của các gói ngoài repo) ⇒ MỖI gói một `migrations/<gói>/000_baseline/` | `git show f55c7f85:backend/src/barista/migrations/<gói>/<tên file>` |
| 1 | 05/11/2026 | ADR 0085 | dãy số chung 001–186 ⇒ một bản gốc (rồi chia theo gói — ADR 0130, 08/11/2026) | `git show 988c216:backend/src/barista/migrations/<tên file>` (repo đời trước, không còn công khai — bảng mục lục ở cuối file này) |

## Bản gốc 29/11/2026 (ADR 0269 mục C)

**Vì sao.** Sau các đợt gộp bảng của ADR 0269 chưa bản cài nào có dữ liệu thật; nén lúc này không tốn chuyển dữ liệu, và người đọc schema chỉ còn một nơi cho mỗi
module thay vì lần theo hàng trăm file `ALTER`.

**Cách làm (lặp lại được cho lần sau).**

1. Dựng DB từ chuỗi cũ, dừng sau từng gói theo đúng thứ tự nạp (`migrate(until=…)`), chụp `pg_dump --schema-only` + `--data-only --column-inserts` sau mỗi gói.
   Phần một gói thêm vào so với bước trước = bản gốc của gói đó (bảng của gói nào nằm ở bản gốc của gói đó).
2. Chia theo module (schema), mỗi file `NN_<module>.sql` dòng đầu `-- module: <khoá>`; trong file: schema → hàm → từng bảng (cột, chú thích, sequence, ràng
   buộc, chỉ mục, RLS + chính sách, trigger, khoá ngoại, quyền) theo thứ tự bảng cha trước bảng con → dòng hệ thống. Thân hàm không kiểm lúc tạo
   (`SET LOCAL check_function_bodies = off`) nên hàm đứng trước bảng.
3. Thứ KHÔNG lấy từ dump, chép tay từ chuỗi cũ: kiểu cột `kb.chunks.embedding` chọn theo DB có pgvector hay không (ADR 0141); `REVOKE TEMP ON DATABASE` (tên DB
   lúc chạy); khoá ký claims phiên `core.session_key` (ngẫu nhiên từng DB); ba ràng buộc `CHECK` viết `BETWEEN` (chữ pg_dump in ra đọc lại thành cây biểu thức
   khác). Hàm `core.subject_visible` do trigger biên dịch lại mỗi lần gói ghi `core.subject_kinds` — bản gốc của gói chỉ thêm dòng vào sổ đó.
4. Thay đổi một gói làm trên đối tượng của gói KHÁC trong chuỗi cũ: bảng bị gói sau xoá (`papers.settings`, `core.team_terms_migration_notes`) không tạo nữa; chính
   sách `papers.entries.p_scope` (gói Gọi video gọi lại `core.kinds_off_policies()`) ghi thẳng bản cuối vào bản gốc của gói nền; trigger gói Danh mục đặt trên
   `core.memberships` và hàm gói Khách hàng đặt ở schema `parties` nằm ở bản gốc của gói đặt chúng (khai ở dòng đầu file khi chạm hai schema).
5. Migration chèn / sửa dữ liệu THEO TỪNG CÔNG TY đã có (backfill) không vào bản gốc: DB dựng lại không có công ty nào; công ty mới nhận mặc định qua
   `admin.install_defaults` như trước.
6. Kiểm: `backend/scripts/schema_compare.py` so DB dựng từ chuỗi cũ với DB dựng từ bản gốc mới trên từng tổ hợp cài (chỉ lõi; lõi + mọi gói; lõi + từng gói ngoài
   một mình; có / không pgvector) — bảng, cột theo thứ tự, ràng buộc, chỉ mục, sequence, hàm, trigger, chính sách RLS, chú thích, quyền, cài đặt mức DB, từng dòng
   dữ liệu migration chèn — cộng `pg_dump --schema-only` hai bên giống nhau từng byte.

**DB dựng từ chuỗi cũ** gặp mã mới: runner và kế hoạch phát hành dừng với lời "DB dựng trước bản gốc mới (ADR 0269) — dựng lại DB từ bản gốc, không chạy chồng"
(`kernel/migrate.py`, `tests/test_upgrade.py`). Ở máy dev: `python -m barista.seed --reset`.

**Mục lục chuỗi vừa nén** (theo thứ tự nạp gói; nguyên văn: `git show f55c7f85:backend/src/barista/migrations/<gói>/<file>`; file bản gốc cũ trong bảng là bản gốc
của lần nén 1). Chuỗi của các gói ngoài repo: mục lục ở README của repo gói.

### Gói `base` — 105 file

| File | Mô tả (dòng đầu) |
|---|---|
| `000_baseline/00_core.sql` | BẢN GỐC (baseline 05/11/2026, quyết định 0085) — schema cuối của chuỗi migration 001–186 cho module này (lõi). |
| `000_baseline/01_ledger.sql` | BẢN GỐC (baseline 05/11/2026, quyết định 0085) — schema cuối của chuỗi migration 001–186 cho module này (lõi — sổ cái). |
| `000_baseline/02_flow.sql` | BẢN GỐC (baseline 05/11/2026, quyết định 0085) — schema cuối của chuỗi migration 001–186 cho module này (nền). |
| `000_baseline/03_work.sql` | BẢN GỐC (baseline 05/11/2026, quyết định 0085) — schema cuối của chuỗi migration 001–186 cho module này (nền). |
| `000_baseline/04_kb.sql` | BẢN GỐC (baseline 05/11/2026, quyết định 0085) — schema cuối của chuỗi migration 001–186 cho module này (nền). |
| `000_baseline/05_papers.sql` | BẢN GỐC (baseline 05/11/2026, quyết định 0085) — schema cuối của chuỗi migration 001–186 cho module này (nền). |
| `000_baseline/06_asks.sql` | BẢN GỐC (baseline 05/11/2026, quyết định 0085) — schema cuối của chuỗi migration 001–186 cho module này (nền). |
| `001_audit_trace.sql` | 001: MÃ VẾT của nhật ký thao tác — nối lệnh trợ lý chạy / soạn với nơi sinh ra nó (lượt trò chuyện, đề xuất buổi sáng, việc theo dõi) và với |
| `002_flow_automations.sql` | 002 (0090): TỰ ĐỘNG HOÁ "Nếu… thì…" do quản trị đặt — luật là DỮ LIỆU: khi một CÒ module khai (sự kiện, ``Module.trigger``) xảy ra và điều |
| `003_memory.sql` | 003 (0091): TRÍ NHỚ DOANH NGHIỆP — mục nhớ là DỮ LIỆU có nguồn, không phải model "tự nhớ": phạm vi (của một người · gắn một đối tượng nghiệp vụ · |
| `004_audit_dismissed.sql` | 004 (0091): nhật ký thao tác ghi cả lần NGƯỜI BỎ một đề xuất của trợ lý (cùng vết với lượt / thẻ đã soạn — 0086) — tín hiệu cho trí nhớ doanh |
| `005_ai_budget.sql` | 005 (0092): HẠN MỨC CHI PHÍ AI THEO CÔNG TY — trần USD / tháng do NHÀ CUNG CẤP đặt (entitle.py --ai-budget; bên trả tiền model), cảnh báo ở |
| `006_automation_trial.sql` | 006 (0090 bổ sung): luật tự động hoá mới đặt chạy ở chế độ CHẠY THỬ — khớp sự kiện thì chỉ GHI "sẽ báo ai / sẽ tạo việc gì", không gửi, không |
| `007_mcp_oauth.sql` | 007 (0093): MCP CHỈ ĐỌC qua OAuth — Barista tự làm máy chủ OAuth tối giản (thư viện mcp 2.x lo PKCE / metadata / token endpoint): ứng dụng AI |
| `008_user_pins.sql` | 008 (0098): GHIM THEO NGƯỜI — mỗi người tự ghim màn lên đầu sidebar (màn của module hoặc app tự ghép). Trước đó chỉ có ghim theo VAI |
| `009_apps.sql` | 009 (0098): APP TỰ GHÉP — người dùng nói, trợ lý ghép một màn từ truy vấn + lệnh ĐÃ CÓ; app là DỮ LIỆU (định nghĩa khối), không phải code: |
| `012_legal_entities.sql` | pháp nhân là bảng lõi; mọi bút toán (sổ cái của lõi) phải mang pháp nhân ngay khi bảng ra đời |
| `015_chat_mode.sql` | 015 (0098): CHẾ ĐỘ của cuộc trò chuyện — "assistant" (trợ lý cá nhân, như cũ) hoặc "builder" (TRÌNH TẠO APP: lời dặn + bộ công cụ riêng, |
| `020_finance_directory_defaults.sql` | 0104/0105: running installs get what the finance + directory packs now declare; deploy only runs migrations, so `install_defaults` |
| `025_team_home.sql` | 0062 bước sau, 0109: một người làm ở nhiều đội / cơ sở (giáo viên dạy hai cơ sở). Mỗi người tối đa một đội CHÍNH; các đội khác là tham gia. |
| `033_flow_work_done_when.sql` | đăng ký loại đối tượng mới vào core.subject_kinds (bảng tham chiếu của lõi, như bản gốc của flow) |
| `036_flow_task_source.sql` | Việc nhớ NƠI NÓ SINH RA (kiểu source / source_ref, không khoá ngoại chéo module): tin nhắn trong trao đổi ("Tạo việc" trên một tin — ADR 0115, |
| `037_vocabulary_and_shared_capabilities.sql` | từ vựng theo công ty (0124, bảng core.vocabulary); công ty đang bật Bán hàng BĐS giữ chữ "Dự án" như trước khi lõi nói chữ trung tính (0110); KPI và Marketing thành năng lực chung (0124 §3). |
| `039_member_scope.sql` | phạm vi "unit" = các đội người đó THAM GIA (0125 §A), khác "team" = đội làm trưởng + cây con (0062). |
| `040_company_settings.sql` | 0128 — cài đặt công ty là dữ liệu (bảng chung core.settings, như core.vocabulary của 0124). Tách từ base/040_chat_files_team_spaces.sql (0130, ghi chú 08/11: bảng của gói về thư mục gói; phần Trao đổi ở talk/040_links_te… |
| `041_file_store.sql` | sổ tệp của lõi (0122) + cột file_id ở kb.files (bảng đang giữ thân tệp), trỏ vào sổ (khoá ngoại là cách kernel biết bảng nào dùng tệp); deployment: maintenance |
| `042_kb_files_required.sql` | bước 2/2 của 0122 cho kb.files — bỏ bytea, file_id bắt buộc; deployment: maintenance |
| `043_account_owner.sql` | 0029 bước 1 — "chủ tài khoản" là TRÁCH NHIỆM của một thành viên (duyệt thay đổi quyền / vai / luật duyệt), kiêm cùng vai |
| `044_papers_templates.sql` | 0118 lát 1 — mẫu văn bản có phiên bản + bản soạn điền từ hồ sơ (nguồn từng ô) + tệp đã ban hành ở kho tệp (0122) |
| `045_ledger_posted_on_period_locks.sql` | 0119: NGÀY HẠCH TOÁN trên bút toán + KHOÁ KỲ theo pháp nhân. Cần BẢO TRÌ (deployment.json): bản cũ ghi bút toán không có ngày hạch toán và |
| `047_remote_apps.sql` | 0140 (0130 lát 5) — APP TỪ XA: một app = một client OAuth của MỘT công ty (client credentials), quản trị cài, chủ tài khoản |
| `048_app_actor_kind.sql` | 0140 (review an ninh 08/11) — bảng ghi LOẠI người làm (via) nhận thêm 'app' (app từ xa), để thứ app ghi không bị |
| `050_flow_template_follow.sql` | 0142: mẫu quy trình quyết hồ sơ nào TRỢ LÝ CẦM nhiều ngày (mở hồ sơ theo mẫu có cờ này ⇒ một việc theo dõi loại "case" cho người phụ trách). |
| `051_agent_trust.sql` | 0143 THANG TIN CẬY của trợ lý. Mức tự chủ theo lệnh là chính sách công ty (core.agent_policies đã có — tới nay chỉ siết); |
| `052_kb_vectors.sql` | 0141 — tìm theo NGHĨA cho kho tài liệu: vector của từng đoạn (+ model + số chiều), gộp với tìm từ khoá bằng RRF. |
| `053_approvals_separation_of_duties.sql` | 0144 mục 4 — TÁCH BẠCH NHIỆM VỤ ép ở DB. "Người xin không tự duyệt; một người không duyệt hai bước của cùng phiếu" (0029) |
| `054_rls_initplan_core.sql` | N11 (flow: đường tắt F3 cho chính sách flow.tasks) (đo 08/11, ghi chú nội bộ): ở quy mô khách đầu tiên, chính sách RLS tính lại biến phiên ở TỪNG DÒNG |
| `055_agent_autorun_switch.sql` | 0144 (chốt 09/11) — MỘT công tắc công ty cho tự chủ theo LỚP: bật ⇒ mọi lệnh rủi ro thấp ĐẢO ĐƯỢC (promotable + undone_by) trợ lý |
| `056_agent_preset_rule.sql` | 0144 mức tự chủ đặt sẵn (Thận trọng / Cân bằng / Toàn quyền): lệnh mới admin.set_agent_preset ghi công tắc + chính sách |
| `057_session_claims.sql` | N11b (ADR 0146) — CLAIMS PHIÊN DO LÕI CẤP, SQL của gói (kể cả bị chèn) không đổi được công ty / người / quyền hệ thống. |
| `058_kinds_off.sql` | hiệu năng sau N11b (ADR 0146, perf doc §11). "Gói của loại đối tượng có bật không" tính MỘT LẦN mỗi câu lệnh ở chính sách |
| `060_kb_visible_shelves.sql` | hiệu năng (perf doc §13). Luật "người này đọc được kệ nào" tính MỘT LẦN mỗi câu lệnh (InitPlan `(SELECT kb.visible_shelves())`) |
| `061_flow_cases_kinds_off.sql` | hiệu năng (perf doc §14). Chính sách "gói của hồ sơ có bật không" trên flow.cases gọi core.subject_on(subject_kind) ở TỪNG |
| `066_setting_on.sql` | 0152 — chính sách RLS của gói đọc CÔNG TẮC công ty (0128) qua MỘT hàm lõi thay vì SQL của module đọc thẳng core.settings |
| `067_pack_install_records.sql` | 0153: mặc định của gói thêm loại "record" — dòng cấu hình ghi qua lệnh của module sở hữu (vd chặng lead mặc định qua crm.save_stage). |
| `070_ai_usage_error_class.sql` | 070 (runbook 15): LOẠI LỖI của lượt model hỏng — ``agent/reliability.classify`` (rate_limit · unavailable · timeout · config · quota · safety · |
| `071_ai_usage_error_class_validate.sql` | 071: kiểm nốt ràng buộc của 070 trên dòng đã có (cột mới toàn NULL ⇒ qua ngay). Bước riêng: VALIDATE chỉ giữ khoá nhẹ (không chặn ghi), không |
| `072_pack_requests.sql` | 0163: quản trị công ty xin MỞ một gói bán được mà bản cài chưa có (thẻ "Chưa có trên bản cài" ở Store). Chỉ ghi yêu cầu — không giá, không bật |
| `073_usage_reads.sql` | 0163: MỨC DÙNG theo gói. Nhật ký thao tác (core.audit_log) chỉ có LỆNH — người chỉ xem (giám đốc đọc báo cáo, kế toán duyệt xem) không để lại dấu, nên đếm |
| `074_company_timezone.sql` | 0169: MÚI GIỜ CÔNG TY. Lưu mốc vẫn là timestamptz (UTC bên trong); NGÀY / GIỜ của nghiệp vụ (hôm nay, ranh ngày, giờ làm việc, kỳ báo cáo, hiển thị) |
| `075_import_log.sql` | 0168 §2 — NHẬT KÝ NHẬP FILE: ai nhập file nào, lúc nào, bằng lệnh gì, bao nhiêu dòng vào / lỗi, dòng nào lỗi vì sao. Trước đây kết quả từng dòng |
| `076_import_row_retention.sql` | 0174 §4 — GIỮ NỘI DUNG DÒNG CỦA NHẬT KÝ NHẬP BAO LÂU là DỮ LIỆU của từng công ty (mặc định 90 ngày; trống = giữ mãi). Quá hạn ⇒ vòng quét |
| `077_apps_publish.sql` | 077 (0176): ĐƯA DASHBOARD VÀO "BÁO CÁO QUẢN TRỊ" — chia ĐỊNH NGHĨA app cho cả công ty (không chia ảnh chụp số): người xem mở bằng quyền CHÍNH MÌNH. |
| `078_idempotency_retention.sql` | 0177 §2 — KHOÁ CHỐNG LẶP chỉ có ích trong CỬA SỔ phát lại (client gửi lại cùng khoá khi mất phản hồi; nhập lại cùng file) — không giữ mãi. Cửa sổ là DỮ LIỆU của từng |
| `079_events_historical.sql` | 0185 — NẠP LỊCH SỬ từ hệ khác: sự kiện phát ra trong một lần nạp (``executor.run(historical=True)`` / ``imports.run_import(historical=True)``) mang dấu này. Bên nghe |
| `080_flow_cases_historical.sql` | 0185 — hồ sơ tự mở cho đối tượng NẠP TỪ HỆ KHÁC (giao dịch cũ…) là tham chiếu: vòng quét "hồ sơ kẹt chặng" và màn Cần xử lý không xét (không việc "hồ sơ kẹt", |
| `081_ai_tiers.sql` | 081 (ADR 0193): HẠNG TRỢ LÝ AI THEO VAI — chính sách là dữ liệu. Mỗi công ty có các HẠNG (model dùng, model người trong hạng tự chọn thêm, hạn mức |
| `082_ai_policy_operator.sql` | 082 (ADR 0193, quyết định chủ sản phẩm 12/11/2026 chiều): CHÍNH SÁCH TRỢ LÝ AI là của NHÀ VẬN HÀNH, không phải của khách. |
| `083_ai_skills.sql` | 083 (ADR 0198, barista-docs): KỸ NĂNG CỦA TRỢ LÝ là DỮ LIỆU công ty — cách làm một việc hay gặp (khi dùng, vai thấy, hướng dẫn markdown có trần |
| `084_company_country.sql` | 0199: QUỐC GIA CÔNG TY (mã ISO 3166-1 alpha-2). SĐT lưu E.164 ở mọi nơi; HIỂN THỊ theo quốc gia công ty: số cùng nước ⇒ dạng nội địa (Việt Nam: |
| `085_operator_door.sql` | 085 (ADR 0206, quyết định chủ sản phẩm 12/11/2026): CỬA NHÀ VẬN HÀNH (``python -m barista.operator``). |
| `086_login_codes.sql` | 086 (0205 §5c): ĐĂNG NHẬP BẰNG MÃ QUA EMAIL — cho người không dùng Google (và là khuôn cho cách đăng nhập khác sau này). Mã 6 số gửi tới email ĐÃ |
| `087_app_shadow.sql` | 087 (0207): APP CHỈ GHI NHẬN — người vận hành bật cho một app từ xa ⇒ mọi lệnh app gửi chạy như NẠP LỊCH SỬ (0185): dữ liệu vào đủ (lead, chặng…), |
| `088_role_tools.sql` | 088 (ADR 0218, barista-docs): BỘ CÔNG CỤ TRỢ LÝ THEO VAI là DỮ LIỆU công ty — vai mang sẵn nhóm (khoá module) / công cụ lẻ (tên thao tác) nào |
| `089_task_start_deps.sql` | 089 (ADR 0222, barista-docs): DÒNG THỜI GIAN CỦA KẾ HOẠCH — việc có thể có NGÀY BẮT ĐẦU, NHÓM (giai đoạn) và PHỤ THUỘC (chờ việc khác trong CÙNG kế hoạch). |
| `090_kb_file_sha256.sql` | dấu SHA-256 của file gốc để biết file vừa thả vào kho đã có chưa (0225); cột thêm, trống được — bản cũ vẫn chạy (không cần bảo trì) |
| `091_import_mappings.sql` | 0226 — ÁNH XẠ CỘT NHẬP EXCEL NHỚ THEO CÔNG TY. Màn nhập tự khớp cột của file vào trường của lệnh; người xác nhận một lần, lần sau file CÙNG BỐ CỤC |
| `092_task_plan_ref.sql` | 092 (ADR 0222 §15/11, barista-docs): NHẬP KẾ HOẠCH TỪ EXCEL — mỗi việc nhớ MÃ của dòng đó trong file kế hoạch (STT / WBS: "1.2.3") để lần nhập lại một file đã |
| `093_field_defs.sql` | 0060 lát 1 — TRƯỜNG TUỲ BIẾN THEO CÔNG TY. Định nghĩa trường là DỮ LIỆU của công ty: đối tượng (module khai ``Module.extensible``), khoá ổn định, nhãn, |
| `094_docread.sql` | 0232 — ĐỌC TÀI LIỆU / OCR là MỘT năng lực lõi, cấu hình theo công ty × mục đích, có bộ nhớ theo băm file, đo theo mục đích. |
| `095_embed_profiles.sql` | 0232 (mục "Nhúng theo công ty", 16/11/2026) — HỒ SƠ NHÚNG THEO CÔNG TY: model embedding + số chiều (+ máy chủ tự dựng) là chính sách của nhà vận hành, |
| `096_role_hints.sql` | 096 (ADR 0239 phần 4, barista-docs): CÂU GỢI Ý CỦA TRỢ LÝ THEO VAI là DỮ LIỆU công ty. Bộ MẶC ĐỊNH vẫn do gói khai (Role.suggest / showcase, |
| `097_search_fold.sql` | 0087 (cập nhật 18/11/2026) — GẤP CHỮ VIỆT cho tìm nhanh ⌘K và ô lọc danh sách: "nguyen thi" khớp "Nguyễn Thị", "DANG" khớp "Đặng". |
| `098_template_default_published.sql` | 098 (rà form soạn từ mẫu, 18/11/2026): BỘ MẪU MẶC ĐỊNH của gói (``Pack(records=…)`` → ``papers.create_template`` với ``publish``) được cài lúc tạo công ty / |
| `099_audit_partial_indexes.sql` | 099 (quét màn hình, 18/11/2026): hai màn nhìn vào nhật ký thao tác bằng điều kiện HIẾM trên bảng LỚN — "Sức khoẻ dữ liệu" / "Tổng quan điều hành" đếm lệnh |
| `100_connectors.sql` | 100 (ADR 0244, 19/11/2026) — KHUNG KẾT NỐI CHUNG: mọi nối ra hệ ngoài (tổng đài, quảng cáo, kênh bán, vận chuyển, CMS…) dùng chung bốn bảng này; |
| `101_connector_routes.sql` | 101 (bổ sung ADR 0244, api 1.66, 19/11/2026) — ĐỊNH TUYẾN WEBHOOK CHUNG: nhà cung cấp chỉ cho MỘT địa chỉ webhook cho cả app (Meta: mọi Trang của mọi |
| `102_field_changes.sql` | 102 (ADR 0246, api 1.69, 20/11/2026) — LỊCH SỬ THAY ĐỔI THEO TRƯỜNG: "ai đổi trường nào của đối tượng nào từ gì sang gì, lúc nào, qua lệnh nào, người / |
| `103_automation_dates_actions.sql` | 103 (ADR 0246): LUẬT TỰ ĐỘNG mở rộng — chỉ THÊM cột / nới ràng buộc (bản cũ còn chạy lúc chuyển vẫn đọc / ghi luật theo sự kiện như trước). |
| `104_ledger_whole_entries.sql` | 104 (rà Codex 20/11/2026 lõi tiền) — BÚT TOÁN LÀ MỘT KHỐI, và mỗi bút toán gốc chỉ đảo MỘT lần. Bất biến giữ ở DB bằng trigger, KHÔNG bằng |
| `105_record_files.sql` | 105 (ADR 0249 lát 1, api 1.72, 21/11/2026) — TỆP CỦA HỒ SƠ: một tệp gắn vào một đối tượng nghiệp vụ (loại, mã) — hợp đồng của giao dịch, CCCD của |
| `106_file_shared_uses.sql` | 106 (ADR 0249 lát 1, api 1.72, 21/11/2026) — DÙNG CHUNG THEO THAM CHIẾU (sửa luật 0122): một tệp trong sổ ``core.files`` có thể có NHIỀU chỗ dùng thuộc nhiều |
| `107_company_brand.sql` | ADR 0249 lát 2 — NHẬN DIỆN THƯƠNG HIỆU là dữ liệu của CÔNG TY (cài đặt công ty), không của riêng phân hệ ấn phẩm: ấn phẩm, giấy tờ, |
| `108_papers_live.sql` | ADR 0251 — giấy tờ đọc số SỐNG của hồ sơ + thẩm quyền ban hành theo LOẠI giấy. |
| `109_decision_preview.sql` | ADR 0253 — BẢN CHẠY THỬ CHUẨN của việc chờ người duyệt (hồ sơ · cũ → mới · vì sao · đảo được không), lưu cùng đề xuất và phiếu duyệt. |
| `110_proposal_running.sql` | lệnh có bước chuẩn bị gọi ra hệ ngoài (op.prepare) cần chiếm thẻ đề xuất NGUYÊN TỬ trước khi nhả kết nối DB để gọi mạng: |
| `111_rail.sql` | ADR 0255 lát 1 (thanh bên theo vai + ghim phân hệ + "Tất cả mục"). Hai việc nhỏ, đều CHỈ THÊM / NỚI (bản cũ chạy song song không gãy): |
| `112_team_terms.sql` | ADR 0256: MỘT nguồn cho cơ cấu đội, có ngày hiệu lực. |
| `113_team_term_editors.sql` | ADR 0256 (rà 24/11/2026): một dòng ``core.team_terms`` mang HAI căn cứ — "là thành viên của đội này (đội chính hay không)" và "là trưởng đội" — |
| `114_tenant_fks.sql` | ADR 0258 — một thủ tục của lõi siết khoá ngoại theo công ty cho mọi schema của gói nền |
| `115_usage_reads_query.sql` | ADR 0260: bộ đếm LƯỢT ĐỌC (0163, ``core.usage_reads``) đếm theo GÓI — không biết màn nào được mở. Quyết định bỏ / gộp / viết giải thích cho màn phải theo số dùng |
| `116_onboard.sql` | 116 (ADR 0263, 28/11/2026) — ĐƯA CÔNG TY VÀO DÙNG: khung chuyển dữ liệu từ hệ cũ (sổ mã gốc + dấu vân tay, lượt chuyển, ngoại lệ dòng), đối chiếu có |
| `117_config_bundle.sql` | ADR 0263 mục C — GÓI CẤU HÌNH CÔNG TY (xuất / so / nhập); phần core = luật duyệt mặc định của lệnh nhập cho công ty đã có. Tệp cấu hình tải lên được GIỮ lại (đã đọc + kiểm, dạng JSON) để |
| `118_outbox.sql` | ADR 0265 — hộp thư đi (schema mới outbound) + quyền mặc định mới của gói nền cho công ty có trước (chỉ thêm dòng core.grants + nhật ký cài, theo dõi bằng pack_installs — như schedule/073) |
| `119_automation_schedule.sql` | 119 (ADR 0265 mục 1, 4): LUẬT TỰ ĐỘNG chạy THEO LỊCH + hai hành động mới — chỉ THÊM cột / nới ràng buộc (bản cũ còn chạy lúc chuyển vẫn đọc / ghi |
| `120_role_config_columns.sql` | ADR 0269 (P1): cấu hình THEO VAI là cột của core.roles. Ba bảng một-dòng-mỗi-vai (bộ công cụ trợ lý — 088, thanh bên — 111, hạng trợ |
| `121_legal_entity_print_fields.sql` | ADR 0269 (P14): thông tin pháp nhân MỘT nguồn. Các ô CHỈ in trên giấy (viết tắt trong số ký hiệu, điện thoại, địa danh, chức vụ + họ |
| `122_kb_document_file.sql` | ADR 0269 (P2), chỉ mục dấu tệp chuyển từ bảng của kb sang sổ tệp của lõi — file gốc của tài liệu là MỘT cột kb.documents.file_id trỏ sổ tệp (core.files — ADR 0122). Bảng kb.files (1–1 với |
| `123_remote_app_events_column.sql` | ADR 0269 (P7, phần an toàn): danh sách sự kiện một app từ xa nhận là MỘT cột mảng của core.remote_apps (trước: bảng |
| `124_papers_sealed.sql` | ADR 0269 (P4): bản chốt lúc ban hành là MỘT cột của chính tờ giấy (papers.documents.sealed), không còn hai bảng |
| `125_chat_turns.sql` | ADR 0269 (J3): mỗi LƯỢT của cuộc trò chuyện với trợ lý là một dòng (core.chat_turns), không còn cả cuộc là MỘT mảng jsonb trên |
| `126_subject_keys.sql` | ADR 0270 (mục A): KHOÁ HỒ SƠ trên mọi dấu vết. Nhật ký lệnh, phiếu duyệt, thẻ đề xuất và sự kiện outbox mang (subject_kind, subject_id) = |
| `127_users_drop_birthday.sql` | ADR 0270 mục C: bỏ cột chết core.users.birthday (không mã nào đọc / ghi; ngày sinh của một người có MỘT nguồn là parties.birth_dates — |
| `128_background.sql` | ADR 0270 (mục F): KHÔNG GÌ TỰ CHẠY KHI CHƯA BẬT. Sổ "việc tự chạy" của từng công ty: công ty × việc nền (khoá ``<module>.<tên>`` do module |
| `129_papers_on_the_record.sql` | ADR 0270 mục E — giấy tờ đi hai chiều với hồ sơ, dữ kiện người nhập thuộc HỒ SƠ chứ không thuộc tờ giấy; loại hồ sơ của giấy tờ là loại hồ sơ của lõi (core.subject_kinds) nên quyền xem dùng core.subject_visible, và chính… |

### Gói `books` — 3 file

| File | Mô tả (dòng đầu) |
|---|---|
| `000_baseline/08_books.sql` | BẢN GỐC (baseline 05/11/2026, quyết định 0085) — schema cuối của chuỗi migration 001–186 cho module này (năng lực chung — books). |
| `054_rls_initplan.sql` | N11 — chính sách RLS của gói dùng biến phiên dạng InitPlan `(SELECT core.x())`, tính một lần mỗi câu thay vì mỗi dòng |
| `114_tenant_fks.sql` | ADR 0258 — khoá ngoại giữa hai bảng cùng mang tenant_id phải mang cả tenant_id (thủ tục core.tenant_fks của base/114): DB tự giữ dòng con |

### Gói `directory` — 9 file

| File | Mô tả (dòng đầu) |
|---|---|
| `016_parties.sql` | tạo identity và bật capability phụ thuộc/cấp quyền danh mục cho vai hiện hữu |
| `021_parties_every_member.sql` | mọi thành viên công ty có đúng một định danh ngay khi vào công ty; trigger đặt trên core.memberships |
| `024_party_identity.sql` | định danh người (0111): gộp bằng con trỏ, mã định danh (SĐT / email), quan hệ, sự đồng ý, nghi trùng. Tách từ |
| `029_parties_minors.sql` | 0112: dữ liệu trẻ em trong định danh. Chỉ THÊM (bản cũ đang chạy không vỡ): bảng mới, cột sinh tự động, cột có mặc định. |
| `054_rls_initplan.sql` | N11 — chính sách RLS của gói dùng biến phiên dạng InitPlan `(SELECT core.x())`, tính một lần mỗi câu thay vì mỗi dòng |
| `081_phone_new_mobile_prefix.sql` | 0197: SĐT là khoá gộp người. ``parse_phone`` giờ đổi đầu số di động cũ 11 chữ số (0162…, 0120…) sang đầu số mới 10 chữ số (Bộ |
| `082_phone_e164.sql` | 0199: định danh SĐT lưu dạng E.164 (``parse_phone`` trả ``+84…`` thay cho ``0…``) ⇒ đổi giá trị đã lưu theo đúng luật mã mới sinh ra: |
| `114_tenant_fks.sql` | ADR 0258 — khoá ngoại giữa hai bảng cùng mang tenant_id phải mang cả tenant_id (thủ tục core.tenant_fks của base/114): DB tự giữ dòng con |
| `115_identity_papers_addresses.sql` | ADR 0270 mục C — người / tổ chức là hồ sơ trung tâm: giấy tờ tuỳ thân + địa chỉ có loại là bảng con của party (một nguồn cho mọi giấy tờ soạn về người đó), tài nguyên quyền riêng parties.identity cho công ty có trước, và… |

### Gói `finance` — 28 file

| File | Mô tả (dòng đầu) |
|---|---|
| `000_baseline/07_acct.sql` | BẢN GỐC (baseline 05/11/2026, quyết định 0085) — schema cuối của chuỗi migration 001–186 cho module này (năng lực chung — finance). |
| `013_acct_entities.sql` | 013 (0099): chứng từ tiền mang PHÁP NHÂN — khoản phải thu (pháp nhân ghi doanh thu, vd theo dự án), phiếu thu (= pháp nhân của khoản), |
| `017_payables.sql` | chuyển số dư ví lịch sử sang nghĩa vụ/ứng bằng bút toán phân loại một lần. Bản của finance/017_acct_payables.sql (0130, ghi chú 08/11): bảng Hoa hồng nay ở thư mục gói Hoa hồng, chạy SAU gói này trên DB mới ⇒ câu chép ki… |
| `019_acct_payout_investigation.sql` | 0104 C19: a payout under bank investigation may end as transferred OR cancelled; cancelled requires a recorded investigation result. |
| `046_opening_balances.sql` | bảng lô số dư đầu kỳ của Tài chính (0119); chuỗi duyệt "mở lại kỳ" cho công ty đang chạy (phát hành chỉ chạy migration — như 020) |
| `054_rls_initplan.sql` | N11 — chính sách RLS của gói dùng biến phiên dạng InitPlan `(SELECT core.x())`, tính một lần mỗi câu thay vì mỗi dòng |
| `061_payments_line_index.sql` | hiệu năng (perf doc §16). Kiểm "dòng sao kê lệch phân bổ" (Sức khoẻ dữ liệu, Tổng quan điều hành) cộng thanh toán / phiếu thu hồi |
| `063_confidential_settlements.sql` | 0150 §8 (review an ninh 09/11): nghĩa vụ / lệnh chi / đề nghị chi MẬT theo nguồn. Nguồn ghi nghĩa vụ nêu tài nguyên quyền mà người xem phải có phạm |
| `064_bank_accounts_invoices.sql` | ADR 0151: tiền vào / ra theo TÀI KHOẢN ngân hàng của công ty và số hoá đơn đã xuất. Chỉ THÊM bảng / cột có mặc định ⇒ bản cũ chạy song song |
| `065_out_line_source.sql` | ADR 0151, sửa sau review 10/11: dòng tiền ra biết NGUỒN — chỉ dòng từ file sao kê làm bằng chứng "đã thấy trên sao kê"; dòng gõ tay / ảnh không đóng |
| `066_money_corrections.sql` | 0156 — nhà cho tiền "âm" và tiền thừa mà KHÔNG nới ràng buộc số dương: sửa = bản ghi điều chỉnh chỉ thêm, trỏ vào cái nó sửa, |
| `067_payment_reversal_cap.sql` | 0156 (sửa sau review) — rào CUỐI ở DB: tổng đã đảo của MỘT phiếu thu không vượt số của phiếu, kể cả khi một đường ghi quên kiểm / hai |
| `068_deferred_nature.sql` | 0147 lát A — bản chất khoản phải thu thứ tư `deferred` (doanh thu nhận trước): lập khoản Nợ phải thu / Có `deferred:<pháp nhân>`, doanh thu |
| `069_vat_output.sql` | 0165 — thuế GTGT ĐẦU RA lát A. (1) LOẠI THUẾ của công ty (dữ liệu: cách tính theo luật, có được giảm 2% không, giá đã gồm |
| `070_expense_bills.sql` | 0170 — CHI PHÍ VẬN HÀNH: phiếu chi phí / hoá đơn mua vào. (1) PHIẾU (acct.bills): bên bán (party), ngày chứng từ, pháp nhân, |
| `071_receivable_party.sql` | 0177 — BÊN NỢ của khoản phải thu là MỘT ĐỊNH DANH (``party_id``, cùng cách ``acct.payables.party_id``), không còn là chữ tự do: |
| `072_bill_transfer.sql` | 0183 — CHUYỂN PHÁP NHÂN của phiếu chi phí đã ghi: không bao giờ UPDATE entity_id của tiền đã ghi (sổ cái chỉ thêm). Chuyển = ĐẢO bút toán ở pháp nhân cũ |
| `073_placement_receipts.sql` | 0182 — tiền đặt tại đối tác được HOÀN về: phần phân bổ của MỘT dòng sao kê (0057) cũng là một sự thật có dòng riêng, như phiếu thu (acct.payments) và tiền |
| `074_payable_due_on.sql` | 0211: NGÀY ĐẾN HẠN của nghĩa vụ phải trả — nguồn nêu lúc ghi (vd phiếu lương: ngày chi lương) để Dòng tiền dự phóng xếp khoản chi vào đúng tháng |
| `075_line_deductions.sql` | 0217 — KHẤU TRỪ CỦA BÊN TRẢ trên MỘT dòng sao kê (0057): bên thu hộ (hãng vận chuyển thu COD, sàn TMĐT) chuyển về MỘT khoản đã TRỪ phí cho NHIỀU khoản |
| `076_discrepancy_dossiers.sql` | 0223 — HỒ SƠ ĐIỀU TRA KHOẢN LỆCH: tiền về (dòng sao kê) không khớp công nợ ⇒ code dựng hồ sơ (ứng viên có điểm + lời giải thích tính bằng code theo mẫu đã biết, |
| `077_receivable_issued_facts.sql` | số lúc lập của khoản phải thu lấy từ bút toán LẬP khoản trong sổ cái (chỉ đọc) |
| `114_tenant_fks.sql` | ADR 0258 — khoá ngoại giữa hai bảng cùng mang tenant_id phải mang cả tenant_id (thủ tục core.tenant_fks của base/114): DB tự giữ dòng con |
| `115_payable_facts.sql` | ADR 0269 (đợt 2, J1) — nghĩa vụ và lệnh chi: một sự thật một chỗ. Cột ``payload`` (jsonb) của ``acct.payables`` / ``acct.payouts`` chép lại các cột |
| `116_payout_kinds.sql` | ADR 0269 (đợt 2, P9) — MỘT bảng lệnh tiền ra chờ chuyển khoản: ``acct.payouts(kind)`` nhận ``acct.remittances`` (chi trả tiền thu hộ / hoàn cọc). |
| `117_bank_lines.sql` | ADR 0269 (đợt 2, P10) — MỘT bảng dòng sao kê ngân hàng hai chiều: ``acct.bank_lines(direction)`` = ``acct.statement_lines`` (tiền vào) đổi tên + nhận |
| `118_corrections.sql` | ADR 0269 (đợt 2, P11) — MỘT sổ sửa tiền của khoản phải thu: ``acct.corrections(kind)`` = ``acct.payment_reversals`` (đảo phiếu thu) + |
| `119_paper_bank_account.sql` | ADR 0269 (P14), chép số tài khoản in giấy từ bảng của papers sang acct rồi bỏ bảng đó — tài khoản nhận tiền in trên giấy tờ là MỘT tài khoản ngân hàng của pháp nhân (acct.bank_accounts), không còn là hai |

### Gói `hr` — 11 file

| File | Mô tả (dòng đầu) |
|---|---|
| `022_hr.sql` | 0107: thin work record referencing parties. No salary, tax, insurance, contract or obligation tables here. Effective-dated so history starts at cutover. |
| `054_rls_initplan.sql` | N11 — chính sách RLS của gói dùng biến phiên dạng InitPlan `(SELECT core.x())`, tính một lần mỗi câu thay vì mỗi dòng |
| `063_hr_terms.sql` | 0150 lát 1: ĐIỀU KIỆN TRẢ theo hợp đồng, tài nguyên riêng `hr.terms` (người được xem hồ sơ làm việc không mặc nhiên thấy). Lát này chỉ có LOẠI |
| `064_hr_pay_terms.sql` | 0150 lát 3: ĐIỀU KIỆN TRẢ cho luật lương Việt Nam — lương đóng bảo hiểm, vùng lương tối thiểu nơi làm việc, đoàn viên công đoàn (thêm cột vào |
| `065_team_heads.sql` | 0160: TRƯỞNG ĐỘI THEO NGÀY — ai đứng đầu một đội trong khoảng nào (khuyết = không có dòng phủ ngày đó). Cùng kiểu với phân công: chỉ thêm và đóng. |
| `066_structure_editors.sql` | 0160 (review 11/11/2026): AI SỬA cơ cấu thì không tự xác nhận hoa hồng dựng từ cơ cấu đó. Mỗi dòng phân công / trưởng đội ghi NGƯỜI sửa lần cuối + lúc nào |
| `067_credentials.sql` | 0202: CHỨNG CHỈ / GIẤY PHÉP HÀNH NGHỀ của nhân sự — chung cho mọi ngành. LOẠI chứng chỉ là dữ liệu của công ty (không loại nào viết trong code; |
| `068_structure_to_core.sql` | chép MỘT LẦN lịch sử cơ cấu của hr sang bảng của lõi trước khi bỏ bảng / cột bên hr (bên dưới) |
| `114_tenant_fks.sql` | ADR 0258 — khoá ngoại giữa hai bảng cùng mang tenant_id phải mang cả tenant_id (thủ tục core.tenant_fks của base/114): DB tự giữ dòng con |
| `115_employment_guards.sql` | Rà schema 24/11/2026 (điểm 2): hai luật của hồ sơ làm việc do trigger TỰ TRUY VẤN giữ (hr.check_employment — 022) — hai giao dịch ghi cùng lúc đều không thấy |
| `116_drop_structure_notes.sql` | ADR 0269 đợt 0, bảng của lõi nhưng hr/068 ghi vào nên phải bỏ SAU hr/068 — bỏ bảng ghi chú một lần của lần chép cơ cấu (ADR 0256). Bảng tạo ở base/112, hr/068 ghi vào; không mã, không màn nào đọc. |

### Gói `kpi` — 3 file

| File | Mô tả (dòng đầu) |
|---|---|
| `010_kpi.sql` | 010 (0101): KPI & XẾP HẠNG — chỉ tiêu là DỮ LIỆU: một dòng mỗi (kỳ = tháng, chỉ số, người HOẶC đội); số thực tế KHÔNG lưu — tính lúc xem từ |
| `054_rls_initplan.sql` | N11 — chính sách RLS của gói dùng biến phiên dạng InitPlan `(SELECT core.x())`, tính một lần mỗi câu thay vì mỗi dòng |
| `114_tenant_fks.sql` | ADR 0258 — khoá ngoại giữa hai bảng cùng mang tenant_id phải mang cả tenant_id (thủ tục core.tenant_fks của base/114): DB tự giữ dòng con |

### Gói `meet` — 6 file

| File | Mô tả (dòng đầu) |
|---|---|
| `028_meet.sql` | 0114: cuộc gọi gắn vào một đối tượng (hoặc phòng trao đổi), link là của công ty (Google Meet / Zoom). Ai thấy đối tượng mới thấy cuộc gọi — kiểm ở DB |
| `034_meet_direct.sql` | 0114 (bổ sung 07/11/2026): nhà cung cấp "direct" — gọi trực tiếp 1–1 bằng WebRTC ngang hàng trong trình duyệt, không máy chủ media. |
| `054_rls_initplan.sql` | N11 — chính sách RLS của gói dùng biến phiên dạng InitPlan `(SELECT core.x())`, tính một lần mỗi câu thay vì mỗi dòng |
| `059_kinds_off.sql` | 058 (ADR 0146, perf doc §11) — chính sách meet.* gọi core.subject_visible cần vế InitPlan "gói đang tắt" (core.kinds_off()); bản cài mới |
| `114_tenant_fks.sql` | ADR 0258 — khoá ngoại giữa hai bảng cùng mang tenant_id phải mang cả tenant_id (thủ tục core.tenant_fks của base/114): DB tự giữ dòng con |
| `115_presence_one_stream.sql` | ADR 0269 (P5): "ai vào / ra cuộc gọi lúc nào" là MỘT luồng sự kiện chỉ-thêm (meet.presence). Trước: lượt BẤM tham gia / rời của thành viên |

### Gói `mgmt` — 3 file

| File | Mô tả (dòng đầu) |
|---|---|
| `001_snapshots.sql` | 001 (0213): BẢN CHỐT THÁNG của Báo cáo quản trị — chốt tháng thì chụp ĐẦU RA của từng trang chính thức trong menu (đúng trang app vẽ, bằng quyền |
| `002_snapshot_source.sql` | 002 (0213, rà của Codex 14/11): bản chốt ghi "số lấy theo cách nào" — phiên bản bề mặt lõi (`barista.api`) + phiên bản từng gói lúc chụp, truy vấn + |
| `114_tenant_fks.sql` | ADR 0258 — khoá ngoại giữa hai bảng cùng mang tenant_id phải mang cả tenant_id (thủ tục core.tenant_fks của base/114): DB tự giữ dòng con |

### Gói `pay` — 3 file

| File | Mô tả (dòng đầu) |
|---|---|
| `063_pay.sql` | 0150 lát 1 "Trả theo công": sổ công chỉ thêm (nguồn ghi bằng khoá của mình), khoản lương + mức có phiên bản / hiệu lực, kỳ lương nháp → gửi duyệt → |
| `064_pay_statutory.sql` | 0150 lát 3 "Luật VN" + nối lát 4 (chấm công): hai máy tính mới — `prorata` (mức tháng × ngày công có lương / ngày công chuẩn, từ bảng công đã chốt) |
| `114_tenant_fks.sql` | ADR 0258 — khoá ngoại giữa hai bảng cùng mang tenant_id phải mang cả tenant_id (thủ tục core.tenant_fks của base/114): DB tự giữ dòng con |

### Gói `schedule` — 9 file

| File | Mô tả (dòng đầu) |
|---|---|
| `030_schedule.sql` | 0113: lịch và nguồn lực dùng chung mọi ngành — người / phòng / thiết bị, giờ rảnh theo tuần, sự kiện giữ nhiều nguồn lực, KHÔNG TRÙNG LỊCH do DB chặn. |
| `054_rls_initplan.sql` | N11 — chính sách RLS của gói dùng biến phiên dạng InitPlan `(SELECT core.x())`, tính một lần mỗi câu thay vì mỗi dòng |
| `055_schedule_always_on.sql` | 0157 — gói Lịch & nguồn lực thành gói LUÔN BẬT (Pack(always_on=True), như gói nền): không còn dòng core.tenant_packs, mọi công ty |
| `070_calendar.sql` | 0158 — lịch chung; quyền mặc định mới của gói Lịch (xem bận / rảnh cho vai bán hàng, xem chi tiết `schedule.details`) cài cho công ty có trước như 055 (chỉ thêm dòng quyền + nhật ký cài). |
| `071_events_import.sql` | 0179 — LỊCH NẠP TỪ HỆ KHÁC giữ giờ gốc và người làm: cùng bảng schedule.events (một lịch cho mọi thứ chiếm thời gian — 0158), đánh dấu nguồn bằng |
| `072_kind_tone.sql` | 0240 — MÀU của loại lịch là dữ liệu công ty: màn Lịch (khối ``calendar``) tô mục theo loại; app không viết cứng màu nào cho loại nào. |
| `073_calendar_own_view.sql` | 0240 — quyền mặc định mới của gói Lịch (xem lịch của mình cho kế toán / marketing) cài cho công ty có trước như 055 / 070 (chỉ thêm dòng core.grants + nhật ký cài, theo dõi bằng pack_installs) |
| `114_tenant_fks.sql` | ADR 0258 — khoá ngoại giữa hai bảng cùng mang tenant_id phải mang cả tenant_id (thủ tục core.tenant_fks của base/114): DB tự giữ dòng con |
| `115_kind_usage.sql` | Rà 23/11/2026: cột "Đã dùng" ở màn Loại lịch đếm dưới RLS ⇒ chỉ thấy lịch người xem được đọc; hẹn khách của sale lưu riêng tư nên quản trị thấy 0 và dễ tắt nhầm |

### Gói `crm` — 29 file

| File | Mô tả (dòng đầu) |
|---|---|
| `000_baseline/11_crm.sql` | BẢN GỐC (baseline 05/11/2026, quyết định 0085) — schema cuối của chuỗi migration 001–186 cho module này (ngành — sales). |
| `000_baseline/12_leadflow.sql` | BẢN GỐC (baseline 05/11/2026, quyết định 0085) — schema cuối của chuỗi migration 001–186 cho module này (ngành — sales). |
| `024_customer_identity.sql` | định danh người (0111) nối khách CRM; trigger trên crm.customers bảo đảm mọi đường chèn đều có định danh (cùng cách 021); chuyển crm.lead và bật gói crm / directory cho công ty đang có sales (0110). Tách từ directory/024… |
| `038_offering_columns.sql` | đổi tên cột "thứ khách quan tâm" (project_* → offering_*, 0110 "Còn mở", bất biến 11); khoá chữ cũ còn nằm trong dữ liệu đã lưu của flow (điều kiện tự động hoá) và core (sự kiện chờ giao, đề xuất / phiếu chờ duyệt) nên đ… |
| `047_external_ref_party.sql` | 0140 — nạp lead từ app từ xa trả {party_id, lead_id}; lần gửi lặp (cùng nhà cung cấp + mã ngoài) phải trả CÙNG |
| `054_rls_initplan.sql` | N11 — chính sách RLS của gói dùng biến phiên dạng InitPlan `(SELECT core.x())`, tính một lần mỗi câu thay vì mỗi dòng |
| `066_leadflow_plus.sql` | 0152 — chia lead hơn hệ cũ: bằng chứng liên hệ là luật, nhắc trước hạn + báo trưởng nhóm + ân hạn trước thu hồi, |
| `067_members_only_holder_sees.sql` | 0152 sau review độc lập 10/11 — bật "chỉ thành viên" không được giấu lead người đó ĐANG GIỮ (vòng quét vẫn chấm hạn / |
| `068_lead_safety.sql` | 0153 — lead không có ngõ cụt, một nguồn "ai giữ lead", chặng là dữ liệu công ty. |
| `069_appointments_on_calendar.sql` | 0158 — GIỜ + NGƯỜI của lịch hẹn chuyển sang lịch chung (một nguồn): mỗi hẹn đang có ⇒ một lịch nguồn 'crm.appointment' (sale phụ trách là người tham dự, khách là bên ngoài, riêng tư) + loại lịch của hẹn khách. Gói Lịch l… |
| `074_appointments_at_deprecated.sql` | 0158 (dọn nợ): giờ của hẹn khách nằm ở lịch chung (schedule.events, nguồn 'crm.appointment'); crm.appointments.at chỉ còn là BẢN CHÉP cho bản cũ chạy song song |
| `075_leadflow_history.sql` | 0168 — LỊCH SỬ CHIA LEAD NẠP TỪ HỆ KHÁC: bảng RIÊNG (không trộn vào leadflow.sla_events — sổ đó là việc Barista tự làm theo luật của nó; mọi đọc |
| `076_metric_ranges.sql` | đo quy mô thật 11/11 (ADR 0172 §1): chỉ số KPI (crm.metric_calls / metric_connected / metric_leads) lọc kỳ bằng khoảng trên cột |
| `077_activity_import.sql` | 0174 — CHĂM SÓC NẠP TỪ HỆ KHÁC giữ giờ gốc và người làm: cùng bảng crm.activities (một định nghĩa "đã liên hệ" cho hạn gọi lead, thẻ buổi sáng, |
| `078_lead_loaded_at.sql` | 0185 — DỮ LIỆU NẠP TỪ HỆ KHÁC LÀ THAM CHIẾU. ``crm.leads.loaded_at``: lead tạo trong một lần nạp lịch sử (``ctx.historical``) — không hẹn "gọi lại hôm nay" lúc tạo; |
| `079_parked_lead_state.sql` | 0185 — LEAD ĐỖ. Trạng thái chia mang ``leadflow.lead_state.imported_at`` (nạp từ hệ khác — 0168, hoặc ghi trong một lần nạp lịch sử) là tham chiếu: vòng quét không chấm |
| `081_phone_new_mobile_prefix.sql` | 0197: cùng luật với directory/081 cho SĐT của khách (``crm.customers.phone`` là khoá gộp khách, UNIQUE theo công ty). Chỉ đổi dòng mà |
| `082_customer_phone_international.sql` | 0197: ràng buộc định dạng SĐT của khách phải nhận đúng những gì ``parse_phone`` sinh ra — số Việt Nam dạng nội địa (như cũ) HOẶC số quốc tế |
| `083_customer_phone_e164.sql` | khoá SĐT của khách và định danh người phải đổi CÙNG lượt (chuỗi gói chạy directory trước crm: lần nâng cấp từ bản rất cũ, |
| `084_campaign_plan_routing.sql` | 0204: CHIA LEAD THEO KẾ HOẠCH CHIẾN DỊCH. Một kế hoạch (mã ``mkt.campaigns.plan_code``, vd gói đồng chi trả với một đội — 0196) có luật chia riêng và |
| `085_lead_ad.sql` | 0210: LEAD NHỚ MẪU QUẢNG CÁO đưa khách tới (không chỉ chiến dịch) — để biết MẪU nào ra khách thật (lead vào CRM, khách quan tâm, giao dịch), không |
| `086_leadflow_hide_contact.sql` | 0214: CHE LIÊN HỆ TỚI KHI BẤM NHẬN. Luật chia có bước bấm nhận (accept_min > 0) được bật thêm "che SĐT / liên hệ": lead đang chờ nhận thì mọi người |
| `087_lead_extra.sql` | 0060 lát 1: giá trị TRƯỜNG TUỲ BIẾN của lead (định nghĩa ở core.field_defs, đối tượng "lead") — {khoá: giá trị đã kiểm kiểu}. Khác ``interest`` (thuộc tính |
| `088_lost_reasons.sql` | ADR 0246 — LÝ DO THUA LÀ DANH MỤC CỦA CÔNG TY: người đánh dấu mất khách CHỌN một lý do trong danh sách (ADR 0225: chọn, không gõ), ghi chú ngắn vẫn tuỳ chọn. |
| `089_stage_idle_days.sql` | ADR 0246 — LEAD NẰM IM QUÁ LÂU Ở MỘT CHẶNG: mỗi chặng có thể đặt số ngày tối đa lead được nằm yên (không chuyển chặng, không chăm sóc). Quá ngưỡng ⇒ thẻ / danh sách |
| `114_tenant_fks.sql` | ADR 0258 — khoá ngoại giữa hai bảng cùng mang tenant_id phải mang cả tenant_id (thủ tục core.tenant_fks của base/114): DB tự giữ dòng con |
| `115_lead_steps.sql` | ADR 0264 — chia lead theo BẬC: bậc + hạn giữ là dữ liệu của luật, mời nhiều người (ai nhận trước giữ), sale trả lead, |
| `116_appointment_one_source.sql` | ADR 0270 mục D — trạng thái + giờ của lịch hẹn có MỘT nguồn là lịch chung (schedule.events nguồn 'crm.appointment'). Trước khi bỏ bản chép ở crm, lịch chung khớp theo hẹn đã chốt ở crm mà lịch còn "đã đặt" (khe của bản c… |
| `117_customer_one_source.sql` | ADR 0270 mục C — ngày sinh và email của khách có MỘT nguồn là danh mục cá nhân & tổ chức (parties.birth_dates, parties.identifiers); trước khi bỏ hai cột chép ở crm.customers, chép giá trị còn thiếu sang danh mục (ngày s… |

### Gói `marketing` — 9 file

| File | Mô tả (dòng đầu) |
|---|---|
| `000_baseline/15_mkt.sql` | BẢN GỐC (baseline 05/11/2026, quyết định 0085) — schema cuối của chuỗi migration 001–186 cho module này (ngành — marketing). |
| `038_campaign_offering_columns.sql` | đổi tên cột "thứ khách quan tâm" của chiến dịch (project_* → offering_*, 0110 / 0124, bất biến 11). Tách từ |
| `054_rls_initplan.sql` | N11 — chính sách RLS của gói dùng biến phiên dạng InitPlan `(SELECT core.x())`, tính một lần mỗi câu thay vì mỗi dòng |
| `081_spend_delivery_campaign_origin.sql` | 0195: (1) chi phí theo ngày mang số giao nhận (lượt hiển thị, lượt nhấp ⇒ CTR / CPC / CPM) và TIỀN GỐC của nền tảng (tài khoản quảng cáo |
| `082_cost_shares.sql` | 0196: ĐỒNG CHI TRẢ chi phí quảng cáo. Một đội hoặc một người góp X% chi phí của các chiến dịch thuộc một kế hoạch (``plan_code``) hoặc của |
| `083_ads_and_ad_days.sql` | 0198: tầng QUẢNG CÁO dưới chiến dịch. `mkt.ads` = một quảng cáo trên nền tảng (mã nền tảng, tên, nhóm quảng cáo, nội dung: tiêu đề, thân, loại, |
| `084_ad_control.sql` | 0209: phần QUYẾT + LÀM của vòng quảng cáo dời từ gói kết nối Meta (0208) vào lõi, KHÔNG phụ thuộc kênh: chính sách công ty (ngưỡng theo dõi |
| `085_ad_control_team_scope.sql` | 0209 (bổ sung 14/11/2026): điều khiển quảng cáo theo ĐỘI. Phát hiện / sổ thay đổi / chuyển đổi mang người phụ trách + đội của CHIẾN DỊCH |
| `114_tenant_fks.sql` | ADR 0258 — khoá ngoại giữa hai bảng cùng mang tenant_id phải mang cả tenant_id (thủ tục core.tenant_fks của base/114): DB tự giữ dòng con |

### Gói `talk` — 8 file

| File | Mô tả (dòng đầu) |
|---|---|
| `000_baseline/09_talk.sql` | BẢN GỐC (baseline 05/11/2026, quyết định 0085) — schema cuối của chuỗi migration 001–186 cho module này (năng lực chung — talk). |
| `031_talk_daily.sql` | 0115 · Trao đổi dùng hằng ngày: tin riêng 1–1, tệp đính kèm, trả lời / cảm xúc / sửa / thu hồi có vết, ghim, tìm trong tin nhắn. |
| `040_links_team_rooms.sql` | 0128: tab "Tệp" / phòng đội của Trao đổi (talk.links, talk.rooms.team_id). Tách từ base/040_chat_files_team_spaces.sql (0130, ghi chú 08/11; phần lõi ở base/040_company_settings.sql). |
| `041_attachment_file_ref.sql` | 0122 bước 1/2 cho tệp đính kèm của Trao đổi: cột file_id (cho phép trống) ở talk.attachments trỏ sổ tệp core.files của lõi; deployment: maintenance |
| `042_attachments_file_required.sql` | bước 2/2 của 0122 cho talk.attachments — bỏ bytea, file_id bắt buộc; deployment: maintenance |
| `054_rls_initplan.sql` | N11 — chính sách RLS của gói dùng biến phiên dạng InitPlan `(SELECT core.x())`, tính một lần mỗi câu thay vì mỗi dòng |
| `059_kinds_off.sql` | 058 (ADR 0146, perf doc §11) — chính sách talk.* gọi core.subject_visible cần vế InitPlan "gói đang tắt" (core.kinds_off()); bản cài mới |
| `114_tenant_fks.sql` | ADR 0258 — khoá ngoại giữa hai bảng cùng mang tenant_id phải mang cả tenant_id (thủ tục core.tenant_fks của base/114): DB tự giữ dòng con |

### Gói `timekeeping` — 3 file

| File | Mô tả (dòng đầu) |
|---|---|
| `065_timekeeping.sql` | 0150 lát 4 "Chấm công & nghỉ phép": giờ chấm là SỰ THẬT (chỉ thêm), bảng công là PHÉP TÍNH (không lưu ngày — hàm thuần), chỉ phần ĐÃ CHỐT mới thành |
| `066_company_timezone.sql` | 0169: khoá kỳ đã chốt xét THÁNG của giờ chấm theo múi giờ công ty (core.tz() — base/074) thay cho múi Việt Nam viết cứng. Công ty múi Việt Nam: cùng |
| `114_tenant_fks.sql` | ADR 0258 — khoá ngoại giữa hai bảng cùng mang tenant_id phải mang cả tenant_id (thủ tục core.tenant_fks của base/114): DB tự giữ dòng con |

### Gói `training` — 3 file

| File | Mô tả (dòng đầu) |
|---|---|
| `000_baseline/10_training.sql` | BẢN GỐC (baseline 05/11/2026, quyết định 0085) — schema cuối của chuỗi migration 001–186 cho module này (năng lực chung — training). |
| `054_rls_initplan.sql` | N11 — chính sách RLS của gói dùng biến phiên dạng InitPlan `(SELECT core.x())`, tính một lần mỗi câu thay vì mỗi dòng |
| `114_tenant_fks.sql` | ADR 0258 — khoá ngoại giữa hai bảng cùng mang tenant_id phải mang cả tenant_id (thủ tục core.tenant_fks của base/114): DB tự giữ dòng con |

### Gói `word` — 4 file

| File | Mô tả (dòng đầu) |
|---|---|
| `001_documents.sql` | 001 (0227): VĂN BẢN WORD sửa ngay trong app. Mỗi văn bản là một file .docx ở kho tệp (0122: thân ở kho đối tượng, đây chỉ tham chiếu); mỗi lần |
| `002_chat.sql` | 002 (0251 lát 2 — màn Soạn thảo): CUỘC TRÒ CHUYỆN với agent gắn theo VĂN BẢN — mở lại văn bản là thấy lại đúng phần đã nhắn (như phiên của Soạn với AI). |
| `114_tenant_fks.sql` | ADR 0258 — khoá ngoại giữa hai bảng cùng mang tenant_id phải mang cả tenant_id (thủ tục core.tenant_fks của base/114): DB tự giữ dòng con |
| `115_document_subject.sql` | ADR 0270 mục E — văn bản Word gắn được vào một HỒ SƠ bằng cùng cặp khoá (subject_kind, subject_id) với giấy tờ và ấn phẩm, và chính văn bản là một loại hồ sơ (word.document) để lệnh trên văn bản mang khoá trên nhật ký. |

## Lần nén 1 — chuỗi 001–186 trước bản gốc 05/11/2026

Ngày 05/11/2026 toàn bộ chuỗi migration được gộp thành bản gốc `backend/src/barista/migrations/000_baseline/` (quyết định
0085). Bảng dưới là mục lục chuỗi cũ: số, tên, dòng mô tả đầu file. Nguyên văn một file:

```
git show 988c216:backend/src/barista/migrations/<tên file>
```

Lý do của từng thay đổi nằm ở `barista-docs/decisions/` (file migration thường nhắc số quyết định).

Từ 0130 (08/11/2026) migration nằm theo GÓI: bản gốc ở `migrations/base/000_baseline/`, dãy `001…` sau bản gốc chia vào `migrations/<gói>/`
theo module dòng đầu (giữ nguyên tên + nội dung; `031_talk_daily` ở gói nền vì 040–042 của nền dựa vào nó). Sổ dãy số chung cũ
(`public.barista_migrations`) tự ánh xạ sang sổ theo gói. Số `mig NNN` trong ADR / ROADMAP cũ trỏ vào bảng này.

Đổi tên chỉ để sửa chú thích (16/11/2026, ADR 0233): `base/054_rls_initplan.sql` ⇒ `base/054_rls_initplan_core.sql` (thân SQL giữ nguyên,
dòng đầu bỏ tên khách) qua `base/provenance.json` (tên cũ + checksum bản cũ) — bản cài đã chạy bản cũ không chạy lại gì.

| Số | File | Mô tả (dòng đầu) |
|---|---|---|
| 001 | `001_core.sql` | LÕI — công ty, người, vai trò, cây tổ chức, MA TRẬN QUYỀN (dữ liệu), hàm RLS, nhật ký, khoá chống lặp, outbox sự kiện, chuỗi duyệt + luật duyệt. |
| 002 | `002_ledger.sql` | SỔ CÁI GHI KÉP — mọi đồng tiền (hoa hồng, tạm ứng, phí môi giới, chi trả) đi qua đây.  |
| 010 | `010_catalog.sql` | HÀNG — dự án, căn (mã căn, trục, tầng, số PN, giá, trạng thái), profile căn + kịch bản tư vấn. Cả công ty đọc (sale cần bảng hàng); chỉ người có catalog:write (quản trị nhập liệu) sửa. |
| 020 | `020_crm.sql` | KHÁCH — khách hàng (một người = một SĐT trong công ty), lead (khách × dự án, chặng lead → tiềm năng → giao dịch), lịch sử chăm sóc. Sale thấy khách của mình; trưởng nhóm thấy cả đội; giám đốc thấy hết — một luật, ở DB. |
| 030 | `030_deals.sql` | GIAO DỊCH — từng giao dịch (căn × khách × sale) + lịch đóng tiền của khách theo tiến độ dự án. Quản trị / sale nhập; ký hợp đồng phát sự kiện deals.deal_signed ⇒ hoa hồng + kế toán tự chạy (outbox). |
| 040 | `040_commission.sql` | HOA HỒNG — chính sách (luật là DỮ LIỆU, có hiệu lực theo ngày), khoản hoa hồng theo giao dịch, phiếu ứng / rút. Tiền KHÔNG nằm ở đây: số dư ví của sale = tài khoản sổ cái wallet:<user_id> (002_ledger). Bảng này chỉ là… |
| 050 | `050_acct.sql` | KẾ TOÁN — hoá đơn phí môi giới gửi chủ đầu tư, phiếu thu, lệnh chi (ứng / rút hoa hồng → chuyển khoản), bảng ánh xạ tài khoản sổ cái → tài khoản MISA (dữ liệu của công ty, kế toán sửa). |
| 060 | `060_mkt.sql` | MARKETING — chiến dịch + chi phí theo ngày. Số lead / giao dịch của chiến dịch lấy từ crm qua truy vấn tổng hợp nội bộ (chỉ số đếm) — marketing không cần và không có quyền đọc tên / SĐT khách. |
| 070 | `070_kb.sql` | KHO TÀI LIỆU — chính sách bán hàng, pháp lý, quy trình, FAQ, kịch bản… để người và trợ lý tra cứu, trích nguồn.  |
| 080 | `080_papers.sql` | GIẤY TỜ — đề nghị thanh toán phí môi giới, biên bản đối chiếu công nợ, giấy đề nghị tạm ứng, công văn. Soạn = NHÁP (ai có quyền cũng soạn được, trợ lý soạn được); BAN HÀNH = cấp số + khoá nội dung (người có quyền quản… |
| 090 | `090_kb_external_acl.sql` | TÀI LIỆU TỪ NGUỒN NGOÀI (Google Drive…) — quyền = quyền ở NGUỒN (chép về) VÀ kệ nội bộ.  |
| 100 | `100_work.sql` | VIỆC THEO DÕI — việc sống nhiều ngày / nhiều tháng của trợ lý (quyết định 0021). Bảng này là NGUỒN SỰ THẬT của việc; DBOS chỉ giữ cho mỗi việc một workflow bền (ngủ / thức / chạy tiếp sau khi khởi động |
| 110 | `110_journey.sql` | HÀNH TRÌNH KHÁCH — lịch sử chuyển chặng CHỈ THÊM (TMS chỉ giữ lần vào đầu / lần ra cuối nên mất vòng lặp và không có người làm / lý do), kết quả cuộc gọi chuẩn, sự kiện giao dịch, và mục hồ sơ giao dịch do người xác n… |
| 111 | `111_mkt_coverage.sql` | MARKETING — thời điểm lead thật + mốc dữ liệu tin cậy (học từ hợp đồng số liệu chuẩn của Phê Nâu, doc 108). Lead nhập sau (import / sale nhập muộn) phải tính vào ngày KHÁCH để lại thông tin, không phải ngày nhập; chi… |
| 120 | `120_leadflow.sql` | LÕI LEAD — nhận lead từ nhiều nguồn, chia theo luật (dữ liệu có hiệu lực theo ngày), hạn xử lý chụp lại kèm lịch sử vi phạm, thu hồi khi quá hạn, hàng chờ cho lead chưa chia được. Thay phần "chia lead / SLA" của TMS (… |
| 121 | `121_unit_holds.sql` | GIỮ CĂN CÓ HẠN — thay "hàng đợi + hạn UNC + admin xác nhận" của TMS (không chắc chỉ một giữ chỗ / căn, giá không chụp, quên thì giữ mãi). MỘT giữ chỗ hiệu lực / căn do chỉ mục duy nhất của DB bảo đảm; hạn tự nhả; hàng… |
| 122 | `122_leadflow_routing.sql` | CHIA LEAD LINH HOẠT — luật theo NGUỒN lead (vd quảng cáo đi đường riêng), chế độ ĐIỀU PHỐI (lead về hàng chờ của một đội chỉ định — vd team Digital — người điều phối chia, hệ thống gợi ý người nhận), lý do nằm hàng ch… |
| 123 | `123_customer_visible_via_lead.sql` | THẤY KHÁCH khi thấy MỘT lead của khách đó. Một khách nhiều dự án có thể do nhiều sale giữ (thu hồi / chuyển một dự án): trước đây quyền thấy khách chỉ theo chủ khách ⇒ đổi chủ khách vì một lead làm sale giữ lead dự án… |
| 124 | `124_auth.sql` | ĐĂNG NHẬP THẬT (quyết định 0040) — danh tính Google gắn theo `sub` (mã bất biến của Google, không theo email: email công ty hay được cấp lại cho người mới), phiên lưu Postgres (thu hồi được, hết hạn ngắn). Chỉ barista… |
| 125 | `125_flow.sql` | QUY TRÌNH & VIỆC (quyết định 0043) — mẫu quy trình là DỮ LIỆU có phiên bản, hồ sơ ghim phiên bản lúc mở, chặng do CODE quyết (chặng đầu còn mục bắt buộc chưa đạt), nhật ký chỉ thêm, và MỘT bảng việc cho mọi việc của n… |
| 126 | `126_notifications.sql` | THÔNG BÁO (quyết định 0044) — hộp thông báo của từng người + thiết bị nhận đẩy (iPhone). Ai gây ra việc thì module ghi thông báo cho người cần biết, CÙNG giao dịch với việc đó (đề xuất chạy thử của trợ lý hoàn lại ⇒ k… |
| 127 | `127_packs.sql` | GÓI NGHIỆP VỤ (quyết định 0045) — công ty bật gói nào thì thấy / chạy được thao tác của gói đó. "base" luôn bật (không có dòng). Bảng của mọi gói vẫn có sẵn (một dòng migration chung) — tắt gói chỉ chặn ở cửa (executo… |
| 128 | `128_talk.sql` | TRAO ĐỔI (quyết định 0046) — trao đổi gắn vào đối tượng công việc (hồ sơ, giao dịch, khách…), @nhắc tên.  |
| 129 | `129_talk_grants.sql` | quyền "Trao đổi" (0046) cho công ty ĐÃ CÓ trước 128 — ai làm việc được với hồ sơ (quyền "flow") thì trao đổi được, cùng phạm vi. Quản trị chỉnh lại ở Vai trò & quyền. Công ty tạo sau dùng ma trận mặc định của seed. (1… |
| 130 | `130_appointments.sql` | LỊCH HẸN (học từ "Lịch của bạn" của barista_bds) — hẹn gặp / dẫn xem nhà mẫu / hẹn gọi, gắn vào lead. Bảng CON của crm.leads: ai thấy lead thì thấy hẹn; đổi người phụ trách ⇒ lịch đi theo (không chép người sang đây). |
| 131 | `131_exec_grant.sql` | quyền "Tổng quan điều hành" (module exec) cho công ty ĐÃ CÓ trước khi có module — vai giám đốc, phạm vi cả công ty (chỉ xem). Quản trị chỉnh lại ở Vai trò & quyền (vai khác muốn xem thì cấp "exec" phạm vi cả công ty).… |
| 132 | `132_talk_rooms.sql` | PHÒNG NHẮN TIN NHÓM (quyết định 0048) — phòng đội, phòng dự án, phòng cả công ty.  |
| 133 | `133_ai_usage.sql` | ĐO TOKEN của trợ lý (quyết định 0049) — mỗi lượt chạy model một dòng: ai, ở đâu, loại việc gì, bao nhiêu token, ước tính chi phí.  |
| 134 | `134_kb_shelves.sql` | KỆ TÀI LIỆU LÀ DỮ LIỆU (quyết định 0051) — quản trị tự tạo kệ (Marketing, Kinh doanh A, Pháp lý…) và chọn ai được đọc: cả công ty · đội (tính cả đội con) · vai · người cụ thể. Trước đây 3 kệ viết cứng (Chung / Kế toán… |
| 135 | `135_project_aliases.sql` | BÍ DANH DỰ ÁN (họp 31/10, A04) — tên dự án đang bị dùng như mã: khác cách viết hoa, tên thương mại / phân khu / toà ⇒ lệch đồng bộ giữa quảng cáo, file nhập, TMS. Mã dự án (code) là định danh ổn định; bí danh là các c… |
| 136 | `136_unit_brief.sql` | BẢN TƯ VẤN CĂN GỬI KHÁCH (họp khách 31/10 — docs/clients/<khách>, S04) — từ một mã căn, sale soạn được tài liệu gửi khách (giá, đơn giá, lịch thanh toán tính sẵn, chính sách, điểm nổi bật, vì sao hợp nhu cầu khách). Là m… |
| 137 | `137_health_grant.sql` | quyền "Sức khoẻ dữ liệu" (module health, họp khách 31/10 — docs/clients/<khách>) cho công ty ĐÃ CÓ — vai giám đốc + quản trị, phạm vi cả công ty (chỉ xem). Số trên thẻ là số cả công ty nên chỉ cấp phạm vi "all". Công ty… |
| 138 | `138_kb_versions_pages.sql` | KHO TÀI LIỆU bản 2 (quyết định 0052) — hiệu lực + phiên bản, trang, file gốc.  |
| 139 | `139_kb_one_successor.sql` | chuỗi phiên bản tài liệu (quyết định 0052, sửa sau review 31/10): MỖI BẢN CHỈ MỘT BẢN THAY.  |
| 140 | `140_flow_stage_deadline.sql` | CANH HẠN THEO QUY TRÌNH (họp khách 31/10 — docs/clients/<khách>, H12). Mẫu quy trình khai hạn tối đa cho từng chặng ("/ tối đa 30 ngày, báo @KT"); hồ sơ nằm một chặng quá hạn ⇒ vòng quét sinh MỘT việc "hồ sơ kẹt" (origin… |
| 141 | `141_acct_statement_lines.sql` | ĐỐI SOÁT SAO KÊ (họp khách 31/10 — docs/clients/<khách>, F02/F03). Dòng tiền VÀO từ sao kê ngân hàng / bảng đối soát CĐT được NẠP vào đây trước (chưa đụng sổ cái), code khớp với hoá đơn phí (mã trong nội dung chuyển khoả… |
| 142 | `142_kb_validity_suggestion.sql` | GỢI Ý HIỆU LỰC khi tải tài liệu lên (quyết định 0052 bổ sung). Trợ lý đọc văn bản, đoán ngày hiệu lực + bản mà nó thay; code kiểm lại (câu làm bằng phải có NGUYÊN VĂN trong tài liệu, bản bị thay phải nằm trong danh sá… |
| 143 | `143_packs_by_industry.sql` | GÓI THEO HAI TRỤC (quyết định 0056). "Tài chính" thành năng lực DÙNG CHUNG (sổ cái, sao kê & đối soát, dòng tiền, MISA, việc theo dõi); phí môi giới chủ đầu tư + hoa hồng + màn điều hành tách thành gói NGÀNH "Môi giới… |
| 144 | `144_acct_receivables.sql` | KHOẢN PHẢI THU DÙNG CHUNG (quyết định 0057) — phần "sales-to-cash" mọi ngành dùng: gói ngành (cho thuê, sau này học phí / đơn hàng) cắm khoản phải thu vào đây qua acct.issue_receivable; Tài chính lo phiếu thu, ghi sổ… |
| 145 | `145_hosting.sql` | GÓI CHO THUÊ & QUẢN LÝ CĂN HỘ (hosting — quyết định 0058), gói NGÀNH đầu tiên cắm trên khoản phải thu dùng chung (0057). Ngành thứ hai của khách đầu tiên: nhận uỷ thác căn của chủ nhà, cho khách thuê, thu tiền nhà, tr… |
| 146 | `146_pack_installs.sql` | NHẬT KÝ CÀI CẤU HÌNH MẶC ĐỊNH CỦA GÓI (quyết định 0059). Mỗi mục mặc định (vai, quyền, đội, chuỗi / luật duyệt, mẫu quy trình) đã từng cài cho công ty ghi một dòng ⇒ bật lại gói / cài lại KHÔNG khôi phục thứ công ty đ… |
| 147 | `147_pack_off_hides_subjects.sql` | GÓI TẮT ⇒ ĐỐI TƯỢNG CỦA GÓI "KHÔNG CÓ" Ở MỌI NƠI (quyết định 0059). Trước đây tắt gói chỉ chặn ở cửa lệnh / menu; hồ sơ quy trình bám đối tượng của gói (hồ sơ bàn giao của hợp đồng thuê…) vẫn hiện trên bảng hồ sơ, mục… |
| 148 | `148_delivery_dismissed.sql` | việc giao sự kiện đã HẾT LƯỢT THỬ (dead) = nghiệp vụ CHƯA xử lý, không phải đã xong (review 01/11). Chỉ "giải phóng" khi chạy lại thành công hoặc quản trị BỎ QUA có lý do (ai, lúc nào, vì sao) — trạng thái riêng, khôn… |
| 149 | `149_training.sql` | ĐÀO TẠO NỘI BỘ (gói năng lực "training" — quyết định 0061). Khoá học dựng từ tài liệu ĐANG HIỆU LỰC của kho (kb), câu hỏi trắc nghiệm mỗi câu kèm câu trích NGUYÊN VĂN đã kiểm, giao bài theo đội / người có hạn, chấm đi… |
| 150 | `150_books_practice.sql` | SỔ SÁCH & NGHĨA VỤ (gói năng lực "books") + DỊCH VỤ KẾ TOÁN NHIỀU KHÁCH (gói ngành "practice") — quyết định 0063. books ở MỖI công ty khách (hoặc công ty có kế toán nội bộ): thiết lập dịch vụ, danh mục nghĩa vụ (dữ li… |
| 151 | `151_ai_switch_filing_log.sql` | dùng nội bộ cho công ty dịch vụ kế toán (0063) — ba chỗ phải chặt trước khi có dữ liệu khách thật. 1) Công tắc trợ lý AI theo công ty: tắt ⇒ không dựng model nào (chat, giọng nói, tài liệu, đào tạo, việc theo dõi) — d… |
| 152 | `152_public_links_requests.sql` | LINK GỬI KHÁCH (quyết định 0064) — khách bấm link trên Zalo, không đăng nhập, nộp chứng từ / trả lời câu hỏi của MỘT yêu cầu. Xác thực bằng quyền sở hữu link: mã ngẫu nhiên 256 bit, CHỈ lưu mã băm; có hạn, thu hồi đượ… |
| 153 | `153_client_kind_referral.sql` | dịch vụ kế toán (0063) — loại khách (doanh nghiệp / hộ kinh doanh) quyết bộ nghĩa vụ mặc định; nguồn giới thiệu + tỷ lệ chia phí (dữ liệu, người dùng nhập theo thoả thuận — hệ thống không đặt sẵn con số). |
| 154 | `154_ledger_check_definer.sql` | kiểm "bút toán cân" (ràng buộc HOÃN tới commit) phải thấy MỌI dòng của bút toán, bất kể phiên lúc commit là của ai. Lệnh do người bấm mà ghi sổ qua hợp đồng nội bộ bằng quyền hệ thống (vd thu phí một lần của dịch vụ k… |
| 155 | `155_practice_billings.sql` | PHÍ ĐÃ LẬP theo từng tháng — bản chụp CHỈ THÊM lúc lập phí (phí, bên giới thiệu, tỷ lệ chia, mã khoản phải thu). Báo cáo phí giới thiệu đọc từ đây ⇒ sửa phí / tỷ lệ / đổi bên giới thiệu về sau KHÔNG đổi số các tháng đ… |
| 156 | `156_pack_entitlements.sql` | QUYỀN DÙNG GÓI theo công ty (thương mại). Gói MẶC ĐỊNH của bản cài (BARISTA_PACKS) mọi công ty tự có quyền; gói khác (trả tiền) nhà cung cấp cấp quyền bằng lệnh vận hành (python -m barista.entitle) — quản trị công ty… |
| 157 | `157_ai_usage_tools.sql` | công cụ trợ lý ĐÃ GỌI trong mỗi lượt (tên thao tác, theo thứ tự, kể cả lần lỗi) — màn chi phí trợ lý thống kê công cụ dùng nhiều / hay lỗi, để quyết công cụ nào luôn mang theo, công cụ nào ít ai dùng (đo thay vì đoán). |
| 158 | `158_membership_provided_by.sql` | Thành viên do công ty dịch vụ cấp theo hợp đồng (quyết định 0066): ghi NGUỒN để đổi người phụ trách / ngừng dịch vụ thu hồi ĐÚNG phần do hợp đồng cấp, không đụng người công ty khách tự mời (provided_by NULL). Chỉ kern… |
| 159 | `159_books_regulation_packs.sql` | Bộ quy định có phiên bản (quyết định 0067): nghĩa vụ theo luật đến từ bộ quy định (barista/regulations/<bộ>/<ngày hiệu lực>.json), khách chỉ khai DỮ KIỆN (hồ sơ: kỳ khai GTGT, có lao động…). Nghĩa vụ kế toán tự thêm v… |
| 160 | `160_books_rules_synced.sql` | Bộ quy định (0067): ngày gần nhất danh mục nghĩa vụ được đồng bộ với phiên bản đang hiệu lực — vòng quét đồng bộ MỖI NGÀY MỘT LẦN / công ty, để phiên bản mới có hiệu lực GIỮA hai kỳ cũng hiện ngay ở danh mục + báo kế… |
| 161 | `161_books_filing_amendments.sql` | nghĩa vụ của kỳ giữ hạn ban đầu + lịch đã dùng. Bổ sung / đổi hạn là lệnh có căn cứ, lịch sử chỉ thêm. Bản cũ còn chạy khi đổi phiên bản: INSERT chưa có original_due_on thì lấy chính hạn vừa ghi. |
| 162 | `162_books_obligation_holiday_rule.sql` | CHÍNH SÁCH NGÀY NGHỈ là thuộc tính khai rõ của từng nghĩa vụ (giữ nguyên ngày / dời sang ngày làm việc kế tiếp theo một lịch), không suy từ nguồn nghĩa vụ. Bộ quy định điền cho nghĩa vụ theo luật; kế toán chọn cho ngh… |
| 163 | `163_backfill_provenance_fix.sql` | Sửa phần ĐOÁN nguồn gốc dữ liệu cũ của 158 / 159 (review 02/11) — chạy trước khi app đồng bộ lần đầu sau nâng cấp, nên còn kịp giữ đúng: (1) 158 coi MỌI thành viên công ty khách là quyền do hợp đồng cấp. Người được mờ… |
| 164 | `164_approval_basis.sql` | DUYỆT GẮN CĂN CỨ (quyết định 0071) — phiếu lưu căn cứ của lệnh lúc xin ({nhãn: dấu phiên bản}); người đồng ý mà căn cứ đã đổi ⇒ phiếu "stale" (Căn cứ đã đổi), lệnh không chạy. Phiếu cũ: basis NULL ⇒ không so, chạy như… |
| 165 | `165_kb_extractions.sql` | TRÍCH TRƯỜNG CÓ NGUỒN (quyết định 0070) — chứng từ trong kho ⇒ các ô theo khuôn của gói, mỗi ô kèm trang + câu nguyên văn + kết quả kiểm của code. Trích lại = dòng MỚI (không sửa đè); người sửa / xác nhận = dòng ở kb.… |
| 166 | `166_org_department_and_plans.sql` | 166 (quyết định 0073): (1) loại đội chung 'department' — phòng là DỮ LIỆU, gộp / tách tuỳ công ty (vd Kế toán – Kế hoạch – Hành chính); loại chỉ là gợi ý hiển thị, code không rẽ nhánh theo loại. (2) KẾ HOẠCH: một mục… |
| 167 | `167_trade_finance.sql` | GÓI TÀI TRỢ THƯƠNG MẠI (quyết định 0072) — kiểm bộ chứng từ xuất trình theo L/C. Ngân hàng là công ty; các bên chỉ là chữ trên chứng từ. Giá trị của L/C / tu chỉnh / chứng từ KHÔNG chép vào đây: đọc sống từ lần trích… |
| 168 | `168_plan_visible_via_task.sql` | 168 (0073): THẤY KẾ HOẠCH khi thấy MỘT việc của nó. Kế hoạch nhiều phòng (mở bán: marketing + kinh doanh + hành chính…) thuộc một phòng chủ trì, nhưng người nhận việc và trưởng các phòng tham gia phải mở được kế hoạch… |
| 169 | `169_work_calendar_and_plan_close.sql` | 169 (0073): (1) LỊCH LÀM VIỆC là dữ liệu của công ty — một lịch mặc định + lịch riêng từng đội (sale BĐS làm cả cuối tuần, văn phòng nghỉ T7–CN). Hạn việc rơi ngày nghỉ theo lịch của ĐỘI người nhận thì dời; không viết… |
| 170 | `170_morning_proposals.sql` | 170 (0074 A): ĐỀ XUẤT BUỔI SÁNG — lệnh đã chạy thử, soạn sẵn cho MỘT người, chờ người đó bấm. Chỉ chủ nhân thấy (như hội thoại trợ lý). Mỗi người mỗi ngày tối đa vài thẻ; trùng khoá gợi ý trong ngày ⇒ không soạn lại.… |
| 171 | `171_plan_goal.sql` | 171 (0074 B): GIAO MỤC TIÊU — kế hoạch có thêm CHỈ SỐ đo được (khoá chỉ số module công bố) + đích + lọc dự án. Giá trị đo lần cuối và ngày đã báo người giao mục tiêu lưu lại để vòng kiểm hằng ngày không báo dồn. |
| 172 | `172_resource_requests.sql` | 172 (0074 C): YÊU CẦU NGUỒN LỰC — việc NGOÀI phạm vi giao việc của người lập. Nhờ PHÒNG (không nhờ người): trưởng phòng đó nhận và tự chia người, hoặc từ chối kèm lý do; quá hạn chưa xử lý ⇒ báo sếp chung. THUÊ NGOÀI:… |
| 174 | `174_asks.sql` | YÊU CẦU GỬI BÊN NGOÀI QUA LINK (quyết định 0075) — năng lực LÕI dùng chung: gửi người ngoài công ty (khách, người thụ hưởng L/C, nhà cung cấp…) một link nộp giấy tờ / trả lời câu hỏi, có HẠN, hệ thống nhắc người gửi k… |
| 175 | `175_papers_kinds_from_packs.sql` | GIẤY TỜ chỉ là năng lực chung (quyết định 0076) — loại giấy của ngành do GÓI khai khi soạn (papers.save_draft), không còn danh sách loại cứng trong lõi. Mỗi bản ghi tự mang tên loại (danh sách), viết tắt trong số ký h… |
| 176 | `176_work_kinds_from_packs.sql` | VIỆC THEO DÕI là năng lực của gói nền (quyết định 0076) — loại việc do gói khai (Module.work_kind), không còn danh sách cứng trong DB. Gói của loại việc tắt ⇒ bộ máy dừng việc êm (kiểm ở code mỗi lần chạy), như trước. |
| 177 | `177_books_requests_to_asks.sql` | YÊU CẦU GỬI KHÁCH của Sổ sách (0064) chuyển sang năng lực chung "yêu cầu gửi bên ngoài" (asks, 0075) — quyết định 0077. Chuyển CẢ vòng đời dữ liệu: yêu cầu, mục, câu trả lời, file đã nộp, trạng thái đã nhận (ai / lúc… |
| 178 | `178_flow_request_subject.sql` | 178 (0074 C): việc NHỜ / THUÊ NGOÀI là ĐỐI TƯỢNG mà yêu cầu gửi bên ngoài (asks, 0075) bám vào — gửi đề bài, nhận báo giá + bàn giao qua link. Thấy đối tượng = thấy yêu cầu (RLS của flow.requests: người xin + phòng đư… |
| 179 | `179_fee_invoices_become_receivables.sql` | HOÁ ĐƠN PHÍ CĐT thành KHOẢN PHẢI THU CHUNG (quyết định 0079) — Tài chính chỉ còn một đường thu tiền: tiền vào ⇒ phân bổ ⇒ khoản phải thu (0057). Cách phát sinh phí CĐT + quy tắc hoa hồng là của gói Môi giới (nguồn "co… |
| 180 | `180_kb_document_context.sql` | deployment: maintenance 0080: Phạm vi tài liệu là mã do công ty/gói sử dụng (dự án, gian hàng, nghiệp vụ...), không phụ thuộc gói BĐS. |
| 181 | `181_plan_goal_context.sql` | deployment: maintenance 0081: phạm vi của mục tiêu đo được là mã gói hiểu (dự án, gian hàng…), không phải khái niệm "dự án" của gói BĐS trong lõi (như 0080 cho |
| 182 | `182_drop_retired_money_and_request_tables.sql` | deployment: maintenance 0082: bỏ phần đã nghỉ — không giữ rác. Dữ liệu của chúng đã chuyển + ĐỐI SOÁT TỪNG DÒNG ở 177 (yêu cầu gửi khách ⇒ asks) và 179 (hoá đơn / |
| 183 | `183_equity_research.sql` | GÓI PHÂN TÍCH CHỨNG KHOÁN (quyết định 0084) — khối phân tích của công ty chứng khoán: mã theo dõi, dự phóng của chuyên viên (có phiên bản), đối chiếu kết quả kinh doanh công bố với dự phóng (số đọc SỐNG từ lần trích c… |
| 184 | `184_research_autopilot.sql` | PHÂN TÍCH CHỨNG KHOÁN TỰ HÀNH (quyết định 0084, bổ sung 05/11) — báo cáo mới vào kho ⇒ trợ lý của chuyên viên tự nhận diện, trích, đối chiếu, soạn sẵn bản tin, theo tới khi phát hành. Công ty quyết trợ lý được tự làm… |
| 185 | `185_ai_usage_duration.sql` | 185 (ROADMAP A4): THỜI GIAN mỗi lượt trợ lý — từ lúc nhận câu hỏi tới lúc xong (gồm mọi lần gọi model + công cụ). NULL = nơi chạy chưa đo (khác 0). Thêm cột, không đổi dữ liệu cũ ⇒ bản cũ còn chạy lúc chuyển không bị… |
| 186 | `186_research_statement_scope.sql` | PHÂN TÍCH CHỨNG KHOÁN — phạm vi báo cáo (quyết định 0084, bổ sung 05/11). Doanh nghiệp có công ty con công bố CẢ báo cáo hợp nhất lẫn báo cáo riêng (công ty mẹ) cùng kỳ, số khác nhau; dự phóng làm theo một loại. Mã th… |
