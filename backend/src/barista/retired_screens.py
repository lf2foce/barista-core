"""Màn TẠM BỎ khỏi menu mọi app (14/12/2026): chưa có dữ liệu / chưa có nghiệp vụ, để giao diện gọn rồi làm lại dần.

Chỉ bỏ khỏi menu — truy vấn, lệnh, dữ liệu và quyền giữ nguyên (trợ lý vẫn gọi được). Làm lại màn nào thì gỡ tên truy vấn của nó khỏi đây.
Chỉ ghi màn của LÕI: lõi không nêu tên thao tác của gói ngành — màn của gói thì ẩn bằng công tắc / gói của công ty, hoặc gỡ ở chính gói.
Bộ test tắt danh sách này (``BARISTA_RETIRE_SCREENS=0``) để vẫn kiểm khai báo của mọi màn."""

from barista.config import settings

RETIRED: frozenset[str] = frozenset({
    "acct.cost_objects",   # Cài đặt › Đối tượng tập hợp chi phí
    "acct.discrepancy_rules",   # Cài đặt › Luật phân công khoản lệch
    "acct.dossiers",   # Giao dịch › Khoản lệch
    "acct.expenses",   # Giao dịch › Phiếu chi phí
    "acct.intercompany",   # Giao dịch › Công nợ nội bộ
    "acct.line_answers",   # Giao dịch › Câu hỏi dòng sao kê
    "acct.out_lines",   # Giao dịch › Tiền ra theo sao kê
    "acct.remittances",   # Giao dịch › Chi trả thu hộ
    "acct.slips",   # Giao dịch › Uỷ nhiệm chi đã tải
    "acct.tax_category_list",   # Cài đặt › Loại thuế GTGT
    "admin.agent_actions",   # Vận hành › Hành động của trợ lý
    "admin.config",   # Vận hành › Cấu hình công ty
    "admin.config_bundles",   # Vận hành › Tệp cấu hình đã tải lên
    "admin.deliveries",   # Vận hành › Sự kiện lỗi
    "asks.requests",   # Văn bản & tài liệu › Yêu cầu gửi bên ngoài
    "connect.apps",   # Cài đặt › Ứng dụng đã kết nối
    "connectors.list",   # Cài đặt › Kết nối hệ thống ngoài
    "core.import_mappings",   # Cài đặt › Cách khớp cột nhập Excel
    "flow.automations",   # Cài đặt › Luật tự động
    "hr.credential_kinds",   # Cài đặt › Loại chứng chỉ
    "hr.credentials",   # Nhân sự › Chứng chỉ nhân sự
    "hr.my_credentials",   # Nhân sự › Chứng chỉ của tôi
    "hr.staff",   # Vận hành › Hồ sơ làm việc
    "kb.documents",   # Văn bản & tài liệu › Kho tài liệu
    "kpi.board",   # KPI & xếp hạng › KPI đội
    "kpi.mine",   # KPI & xếp hạng › KPI của tôi
    "kpi.ranking",   # KPI & xếp hạng › Xếp hạng KPI
    "leadflow.overview",   # Sales › Chia lead & hạn gọi
    "leadflow.scorecard",   # Sales › Phản hồi lead theo người
    "mkt.ad_changes",   # Marketing › Sổ thay đổi quảng cáo
    "mkt.ad_conversions",   # Marketing › Chuyển đổi gửi về kênh
    "mkt.ad_findings",   # Marketing › Tối ưu quảng cáo
    "mkt.ad_policy_page",   # Cài đặt › Chính sách quảng cáo
    "mkt.cost_share_statement",   # Marketing › Bảng kê đồng chi trả
    "mkt.cost_shares",   # Marketing › Đồng chi trả
    "mkt.creatives",   # Marketing › Mẫu quảng cáo ra khách
    "outbound.messages",   # Việc & kế hoạch › Hộp thư đi
    "papers.list",   # Văn bản & tài liệu › Giấy tờ & công văn
    "papers.settings_view",   # Cài đặt › Thông tin công ty trên giấy tờ
    "parties.merge_candidates",   # Giao dịch › Người nghi trùng
    "schedule.find_time",   # Lịch làm việc › Tìm giờ cho nhiều người
    "schedule.kinds",   # Cài đặt › Loại lịch
    "schedule.resources",   # Cài đặt › Người & phòng
    "work.outcomes",   # Việc & kế hoạch › Kết quả việc theo dõi
    # kỹ thuật / rỗng (rà 14/12): người dùng không đọc được hoặc chưa có gì để làm
    "admin.agent_groups",   # Cài đặt › Nhóm công cụ của trợ lý
    "core.connections",   # Kết nối & kỹ năng › Nguồn dữ liệu (toàn "Sắp có")
    "core.idempotency_retention",   # Cài đặt › Chống ghi trùng khi gửi lại
    "core.import_retention",   # Cài đặt › Giữ nội dung dòng nhập file
    "core.role_tools",   # Cài đặt › Công cụ trợ lý theo vai
    "flow.board",   # Việc & kế hoạch › Quy trình đang chạy (mọi cột trống)
})


def off_menu() -> frozenset[str]:
    """Màn không lên menu ở bản cài này: danh sách trên, và "Cập nhật" khi máy chủ không nối đường cập nhật (khách của cloud chung không tự cập nhật được gì — ADR 0304)."""
    if not settings.retire_screens:
        return frozenset()
    return RETIRED if settings.updates_dir else RETIRED | {"admin.instance_update"}
