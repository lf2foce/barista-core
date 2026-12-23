# 08 · Chia lead, hạn gọi, thu hồi — vận hành hằng ngày

Quyết định: 0034, 0204 (luật theo kế hoạch), 0294 (người chia lead, tuổi lead, lead rác).

## Đặt luật chia (giám đốc kinh doanh / quản lý cả công ty)
Cài đặt › Sales › **Lead đi đâu** › *Thêm luật chia* (hoặc nhờ trợ lý soạn — thẻ đề xuất hiện câu mô tả + cảnh báo trước khi bấm). Luật có *nguồn lead* và *cách nhận* (tự chia / về hàng chờ đội điều phối), quyết định 0038. Mỗi luật có **ngày hiệu lực**; muốn đổi thì thêm luật mới hiệu lực từ ngày đó (luật cũ giữ để tra cứu,
lead đã chia giữ hạn cũ). Trống "Dự án" = luật chung; có dự án = luật riêng, thắng luật chung. Cùng phạm vi + cùng ngày hiệu lực không thêm được lần hai.
- *Đội nhận lead*: gồm đội con. Trống = mọi người có vai trò được chọn.
- *Trần lead chưa gọi / người*: người đang giữ từng đó lead mà chưa gọi sẽ bị bỏ qua khi chia. 0 = không trần.
- *Hạn gọi lần đầu* tính bằng phút **làm việc** (ngoài giờ / Chủ nhật đồng hồ chưa chạy).

## Nạp lead từ nguồn ngoài + điều phối
Kinh doanh › **Lead chờ chia** › *Nạp lead* (hoặc Nhập liệu › Khách / lead; nhập tay hoặc Excel). Chỉ định được *giao cho đội* (về hàng chờ đội đó) hoặc *giao thẳng cho người*. Người điều phối (vai "Điều phối lead" / trưởng nhóm) thấy hàng chờ đội mình, mỗi lead có gợi ý người nhận — bấm "Giao cho …" hoặc nhờ trợ lý chia hộ. Có *Nhà cung cấp* + *Mã bên ngoài* thì gửi lại cùng mã không tạo lead mới.
Webhook tự động (Meta, web, Callio) sẽ gọi đúng lệnh này.

## Hàng chờ
Lead chưa chia được (chưa có luật, không ai đủ điều kiện, mọi người chạm trần, hoặc đã thu hồi hết số lần) nằm ở hàng chờ — chỉ phạm vi **cả công ty** thấy.
Màn **Lead chờ chia** (nhóm Khách hàng) hiện hàng chờ; *Chia lại hàng chờ* chạy lại ngay (vòng quét cũng tự thử mỗi phút). Chia tay: mở lead › Chuyển người phụ trách.

## Người chia lead làm được gì ở hàng chờ (0294)
- **Giao nhiều lead** (Lead chờ chia): chọn nhiều người thì chia đều; để trống người nhận thì mỗi lead giao theo gợi ý của luật. Lấy theo số lượng, nguồn, dự án hoặc chọn từng lead,
  mỗi lần tối đa 200. Mỗi người nhận một tin gộp.
- **Loại lead rác**: số ảo, quảng cáo, trùng, lead thử. Lead sang chặng Mất với lý do "Lead rác / số ảo" (hoặc "Trùng khách"), không ai bị báo. Xem lại và **Đưa lại hàng chờ** ở
  Lead chờ chia › tab *Lead rác* (chạm một dòng để chọn, rồi bấm nút). Lead từng là rác mà quay lại thì chờ người quyết, máy không tự chia.
- **Đổi kế hoạch** của một lead: lead đang chờ được chia lại theo luật của kế hoạch mới; lead đang có người giữ chỉ đổi mã, không rời tay ai.

## Các ô của luật chia thêm từ 0294
| Ô | Mặc định khi tạo luật mới | Nghĩa |
|---|---|---|
| Chỉ tự chia lead trong vòng (ngày) | 7 | Tính từ ngày khách để lại thông tin. Cũ hơn thì nằm hàng chờ để người quyết; chỉ xét lần chia đầu, lead thu hồi không xét |
| Thu hồi lead bỏ lửng sau (giờ làm việc) | 0 (chỉ nhắc) | Đã liên hệ một lần rồi để quá hạn chăm sóc lại thêm ngần này giờ. Người giữ được báo trước giờ thu hồi. Đã lên Tiềm năng, còn lịch hẹn hoặc còn ngày hẹn chăm lại trong 30 ngày tới thì không thu |
| Bỏ qua người để lead quá hạn chăm sóc lại hơn (ngày) | 0 (không xét) | Người đó tạm không được chia lead mới. Ai cũng quá hạn thì chọn người ít lead quá hạn nhất, lead không kẹt |
| Giao khác gợi ý phải ghi lý do | Tắt | Lý do lưu ở lịch sử chia của lead |
| Khách cũ để lại lead mới | Máy chọn | Luật của kế hoạch có danh sách người nhận: chỉ giữ người đang chăm khi người đó có tên trong danh sách, không thì chia theo kế hoạch và khách vẫn của người đang chăm. Luật khác: giữ người đang chăm |

Khách để lại thông tin lần nữa cho **cùng dự án** thì không sinh lead mới. Lead đang có người chăm vẫn của người đó, họ được báo; lead đã Mất mà mở lại thì theo kế hoạch của
chiến dịch khách vừa bấm.

Luật đã có từ trước giữ nguyên cách chạy cũ (mọi ô trên coi như 0 / tắt / luôn giữ người đang chăm).

## Người phụ trách chiến dịch tự chia lead (0294, mặc định tắt)
1. Quản trị › Cài đặt công ty: bật *Người phụ trách chiến dịch tự chia lead của chiến dịch mình*.
2. Thêm luật với cách nhận *Người phụ trách chiến dịch chia*; nên khai *Đội điều phối* làm dự phòng.
3. Người phụ trách (ô *Người chạy* của chiến dịch) có màn **Lead chờ tôi chia** ở phân hệ Marketing: thấy tên và nhu cầu của khách, không thấy SĐT, chỉ giao được cho người nhận của luật.

Chiến dịch không có người phụ trách, người đó nghỉ phép hoặc vai không có quyền: lead về đội dự phòng, không khai đội thì quản lý cả công ty chia. Công ty dựng trước bản này cần chạy lại
cài mặc định của gói để vai marketing có quyền *Chia lead của chiến dịch mình phụ trách* và danh mục lý do mất có "Lead rác / số ảo".

## Gắn kế hoạch cho chiến dịch đã có
Marketing › Hiệu quả quảng cáo › tab *Gắn kế hoạch*: máy đọc mã ở **đầu tên** chiến dịch (6–20 ký tự chữ hoa và số, có cả hai) và gom thành nhóm; bấm *Gắn cả nhóm*, hoặc chọn tay từng chiến dịch.
Lead mới của chiến dịch chia theo luật của kế hoạch; lead đang chờ nhận mã nhưng không tự chuyển cho ai.

## Nghỉ phép
Sale bấm **Tạm ngừng / nhận lại lead** ở Việc hôm nay (đặt ngày hết hạn; để trống = nhận lại). Quản lý đặt cho người khác bằng cách điền email.

## Nạp dữ liệu từ hệ cũ (0185)
Quy trình đầy đủ, sự cố đã gặp và bước kiểm trước khi lên bản cài: [runbook 16](16-nap-du-lieu-he-cu.md). Phần dưới là riêng cho chia lead.
Dữ liệu hệ cũ là **tham chiếu** — không bao giờ khởi động nhắc việc, báo trưởng nhóm, thu hồi, chia lại, việc theo dõi hay lượt trợ lý.
- **Lớp nạp BẮT BUỘC truyền `historical=True`** ở mọi lời gọi ghi: `imports.run_import(p, lệnh, dòng, dry_run=False, historical=True)` và
  `executor.run(p, lệnh, dữ_liệu, historical=True)` — kể cả tạo lead, giao dịch, ký, khoản phải thu, phiếu thu, khoá tài khoản người đã nghỉ ở hệ cũ. Thiếu cờ thì
  lệnh chạy như việc của hôm nay: người nhận được báo, khoản quá hạn mở việc nhắc nợ, trợ lý chạy. Cờ chỉ bật được từ mã trong tiến trình (không có ở API / màn hình).
- **Lead đỗ:** trạng thái chia nạp (`leadflow.import_state`, hoặc bất kỳ lần chia nào trong lần nạp) mang `imported_at` — vòng quét bỏ qua hẳn. Màn Chia lead có ô
  "Nạp từ hệ cũ — chưa kích hoạt"; Lead chờ chia ghi nhãn trên từng lead. Lead thành **lead sống** (hạn tính từ lúc đó) khi: quản lý giao từ hàng chờ, chuyển tay lead
  chờ gọi, đổi người phụ trách lead chưa liên hệ, hoặc khoá tài khoản người giữ (ngoài lần nạp). Chưa có lệnh kích hoạt hàng loạt — đó là bước chuyển giao, làm khi chốt ngày.
- **Sau khi nạp, kiểm:** `SELECT count(*) FROM core.notifications WHERE created_at > <lúc bắt đầu nạp>` phải bằng 0 cho lần nạp; `work.items` không tăng;
  `SELECT count(*) FROM leadflow.lead_state WHERE imported_at IS NOT NULL` = số trạng thái đã nạp.
- Dữ liệu nạp TRƯỚC 0185 (không có dấu ở `crm.leads.loaded_at`, `flow.cases.historical`, `acct.receivables.followed_at`): nạp lại, hoặc đánh dấu tay trên bản cài đó trước khi bật vòng quét.

**Tin báo trưởng nhóm là bản gộp:** mỗi lượt quét gửi mỗi người một tin cho mỗi loại (quá hạn gọi lần đầu / quá hạn chăm sóc lại / lead chờ chia quá lâu) kèm số
lead; cùng loại tối đa một tin mỗi giờ mỗi người. Tra từng lead ở `leadflow.sla_events` (loại `escalated`).

## Kiểm tra khi có chuyện
- Lead không được thu hồi dù quá hạn: tiến trình đã chạy vòng quét chưa (`BARISTA_LEADFLOW_SWEEP_S`, mặc định 60; 0 = tắt)? Người giữ có ghi chăm sóc loại "Ghi chú" không (ghi chú KHÔNG tính là liên hệ)?
- Lịch sử một lead: bảng `leadflow.sla_events` (chia, vi phạm, thu hồi) + `crm.stage_events` (đổi người kèm lý do).
- Chạy tay một vòng quét trong shell: `executor.run(system_principal(<tenant>), "leadflow.enforce_sla", {})`.
