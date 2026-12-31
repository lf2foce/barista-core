"""Màn hình (0069): phân hệ Kinh doanh do crm sở hữu + màn nhập liệu góp vào Quản trị."""

from barista.api import Action as A
from barista.api import Desk, Open, Screen, Workspace
from barista.modules.crm import m
from barista.modules.crm.morning import _attn_brief, _attn_brief_2

# ---- Màn hình (0069): module tự khai phân hệ / góp màn vào phân hệ khác; workspaces.py chỉ ráp và lọc theo quyền
LEAD_ROW_ACTIONS = (
    A("crm.log_activity", bind={"lead_id": "id"}, style="primary"),
    A("crm.set_stage", bind={"lead_id": "id"}),
    A("crm.assign", bind={"lead_id": "id"}),
)
m.workspace(Workspace("sales", "Sales", "person.2.fill", (
    Screen("today", "Khách cần gọi hôm nay", "sun.max.fill", "crm.brief", group="Khách hàng", tint="orange", actions=(A("leadflow.pause"),),
           desk=Desk("do", say=lambda o: [_attn_brief(o), _attn_brief_2(o)], rank=20),
           about="Khách bạn nên gọi trước trong hôm nay."),
    Screen("agenda", "Lịch hẹn khách", "calendar.circle.fill", "crm.agenda", group="Khách hàng", tint="red", desk=Desk("do", rank=25),
           about="Lịch hẹn gặp, hẹn gọi lại và hạn đóng tiền của khách."),
    Screen("leads", "Khách & lead", "person.crop.rectangle.stack.fill", "crm.leads", group="Khách hàng", tint="blue",
           # slot: gói ngành có thể thay nút này bằng form riêng của ngành (0124) — nhập Excel vẫn ở màn Nhập liệu (``leads_entry``) với ``create_lead``
           actions=(A("crm.create_lead", style="primary", slot="crm.add_lead"),), row_actions=LEAD_ROW_ACTIONS,
           row_click="open", open=Open("crm.journey", {"lead_id": "id"}, "Hành trình khách"),
           about="Toàn bộ khách và lead: ai đang chăm, đang ở chặng nào, bao giờ gọi lại. Mở khi cần tìm hoặc cập nhật một khách."),
), order=10))
# cấu hình phễu của công ty (0153, ADR 0246): chặng (kèm ngưỡng nằm im) và lý do mất khách — chỉ người sửa được thấy trên menu
m.screens("settings", (
    Screen("lead_stages", "Chặng của lead", "list.number", "crm.stages", needs_action=True, pinnable=False, group="Sales",
           actions=(A("crm.save_stage", "Thêm chặng", style="primary"),),
           row_actions=(A("crm.save_stage", "Sửa", prefill={"key": "key", "label": "label", "phase": "phase", "sort": "sort", "tone": "tone",
                                                            "active": "active", "idle_days": "idle_days"}),),
           about="Các bước chăm khách của công ty, từ mới tới chốt."),
    Screen("lost_reasons", "Lý do mất khách", "tag", "crm.lost_reasons", needs_action=True, pinnable=False, group="Sales",
           actions=(A("crm.save_lost_reason", "Thêm lý do", style="primary"),),
           row_actions=(A("crm.save_lost_reason", "Sửa", prefill={"key": "key", "label": "label", "sort": "sort", "needs_note": "needs_note",
                                                                  "active": "active"}),),
           about="Danh sách lý do khách không mua, để sale chọn khi đóng khách."),
), rank=90)
m.screens("admin", (
    Screen("leads_entry", "Khách / lead", "person.crop.rectangle.stack.fill", "crm.leads", tint="blue", min_scope="all", needs_action=True, group="Nhập liệu",
           actions=(A("crm.create_lead", style="primary"), A("leadflow.intake")), row_actions=LEAD_ROW_ACTIONS,
           about="Cùng danh sách với màn Khách & lead, đặt ở đây cho người nhập liệu."),
), rank=60)
