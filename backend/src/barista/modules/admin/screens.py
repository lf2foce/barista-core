"""Các màn của Cài đặt và Vận hành."""

from dataclasses import replace

from barista.api import Action as A
from barista.api import Open, Screen, Workspace
from barista.modules.admin.base import m

# ---- Màn hình (0069): module tự khai phân hệ / góp màn vào phân hệ khác; workspaces.py chỉ ráp và lọc theo quyền
_STORE_SCREENS = (
    Screen("profile", "Hồ sơ công ty cho trợ lý", "building.columns", "admin.profile",
           row_actions=(A("admin.set_profile", "Sửa", prefill={"about": "about"}, style="primary"),),
           about="Một câu giới thiệu công ty để trợ lý biết mình đang làm cho ai."),
    Screen("brand", "Nhận diện thương hiệu", "paintpalette", "admin.brand_view",
           row_actions=(A("admin.set_brand", "Sửa", prefill={"primary_color": "primary_color", "font": "font", "footer": "footer"}, style="primary"),),
           about="Màu, phông chữ, logo dùng cho mọi tài liệu xuất ra."),
    Screen("vocabulary", "Từ vựng công ty", "textformat", "admin.vocabulary",
           row_actions=(A("admin.set_term", "Đổi chữ", bind={"term": "id"}, prefill={"label": "label"}, style="primary"),),
           about="Đổi cách gọi cho hợp công ty, ví dụ Khách hàng thành Thành viên."),
    Screen("settings", "Cài đặt công ty", "switch.2", "admin.settings", tab="Mọi cài đặt",
           open=Open("admin.setting_impact", {"key": "id"}, "Tác động và lịch sử"), row_click="open",
           about="Các công tắc bật, tắt cách làm việc của công ty."),
    Screen("company_setup", "Thiết lập theo gói", "questionmark.bubble", "admin.company_setup", tab_of="settings",
           about="Trả lời câu hỏi của từng gói, xem phương án riêng và xác nhận từng thay đổi."),
    Screen("background", "Việc tự chạy", "clock.badge.checkmark", "admin.background",
           about="Những việc hệ thống tự làm không cần người bấm (nhắc hạn, gửi thư, kéo dữ liệu ngoài, luật tự động…) — mặc định tắt, bật từng việc.",
           row_actions=(A("admin.set_background", "Bật", bind={"job": "id"}, preset={"enabled": True}, when={"state": ["off"]}, style="primary"),
                        A("admin.set_background", "Tắt", bind={"job": "id"}, preset={"enabled": False}, when={"state": ["on"]}, style="destructive"))),
    Screen("field_defs", "Trường riêng của công ty", "rectangle.and.pencil.and.ellipsis", "admin.field_defs",
           actions=(A("admin.save_field", "Thêm trường", style="primary"),),
           row_actions=(A("admin.save_field", "Sửa", bind={"key": "key", "subject": "subject", "kind": "kind"},
                          prefill={"label": "label", "options": "choices", "help": "help", "active": "active"}),),
           about="Thêm ô thông tin riêng của công ty vào hồ sơ khách."),
    Screen("timezone", "Múi giờ công ty", "globe", "admin.timezone",
           row_actions=(A("admin.set_timezone", "Đổi", prefill={"timezone": "timezone"}, style="primary"),),
           about="Giờ dùng để tính hôm nay, hạn việc và lịch. Khai một lần."),
    Screen("country", "Quốc gia công ty", "flag", "admin.country",
           row_actions=(A("admin.set_country", "Đổi", prefill={"country": "country"}, style="primary"),),
           about="Quyết định cách hiện số điện thoại. Khai một lần."),
    Screen("import_retention", "Giữ nội dung dòng nhập file", "clock.arrow.circlepath", "core.import_retention",
           row_actions=(A("core.set_import_retention", "Đổi", style="primary"),),
           about="Giữ nội dung tệp Excel đã nhập bao nhiêu ngày. Khai một lần."),
    Screen("import_mappings", "Cách khớp cột nhập Excel", "tablecells", "core.import_mappings",
           row_actions=(A("core.edit_import_mapping", "Sửa", bind={"id": "id"}, prefill={"name": "name"}, style="primary"),
                        A("core.delete_import_mapping", "Quên", bind={"id": "id"}, style="destructive")),
           about="Các mẫu cột Excel đã nhập, lần sau tự khớp."),
    Screen("idempotency_retention", "Chống ghi trùng khi gửi lại", "arrow.triangle.2.circlepath", "core.idempotency_retention",
           row_actions=(A("core.set_idempotency_retention", "Đổi", style="primary"),),
           about="Bấm hai lần thì chỉ ghi một lần, nhớ trong bao nhiêu ngày. Khai một lần."),
)
_ADMIN_SCREENS = (
    Screen("users", "Người dùng", "person.badge.key.fill", "admin.users", tint="gray", group="Hệ thống",
           actions=(A("admin.invite_user", style="primary"),),
           row_actions=(A("admin.update_member", bind={"email": "email"}), A("admin.add_team", bind={"email": "email"}), A("admin.remove_team", bind={"email": "email"}),
                        A("admin.unlink_google", "Gỡ liên kết Google", bind={"email": "email"}, when={"google": ["linked"]},
                          style="destructive")),
           about="Thêm người, đổi vai, khoá tài khoản."),
    Screen("teams", "Cây tổ chức", "point.3.connected.trianglepath.dotted", "admin.teams", group="Hệ thống",
           actions=(A("admin.upsert_team", style="primary"),),
           about="Các phòng, đội và trưởng đội. Quyết định ai xem được dữ liệu của ai."),
    Screen("legal_entities", "Pháp nhân", "building.columns.fill", "admin.legal_entities", tint="gray", group="Hệ thống",
           actions=(A("admin.upsert_entity", style="primary"),), row_actions=(A("admin.upsert_entity", "Sửa", bind={"code": "code"}),),
           about="Các công ty con, mã số thuế, địa chỉ. Tiền và hoá đơn ghi theo từng nơi."),
    Screen("permissions", "Vai trò & quyền", "lock.shield.fill", "admin.permissions", tint="gray", group="Hệ thống",
           actions=(A("admin.set_grant", style="primary"), A("admin.upsert_role")),
           about="Mỗi vai được xem và làm gì."),
    # 0239 phần 3: ma trận đọc được — nhóm thông tin nhạy cảm × vai, ghi vào chính ma trận quyền
    Screen("info_access", "Ai thấy thông tin gì", "eye.trianglebadge.exclamationmark", "admin.info_access", tint="red", group="Hệ thống",
           actions=(A("admin.set_info_access", style="primary"),), row_actions=(A("admin.set_info_access", "Đổi", bind={"group": "id"}),),
           about="Từng loại thông tin nhạy cảm (tiền, khách, giấy tờ) thì vai nào được xem."),
    Screen("config_questions", "Câu hỏi cấu hình công ty", "questionmark.bubble", "admin.config_questions", group="Hệ thống", pinnable=False,
           about="Danh sách câu hỏi cần chốt khi đưa công ty vào dùng. Dành cho người triển khai."),
    Screen("chains", "Chuỗi & luật duyệt", "arrow.triangle.branch", "admin.chains", group="Hệ thống",
           actions=(A("admin.set_chain", style="primary"), A("admin.set_rule")),
           about="Việc nào phải duyệt, qua những ai."),
    # phần mặc định của gói còn thiếu sau bản cập nhật (vai / quyền / chuỗi duyệt mới) — xem + cài thêm, không ghi đè chỗ công ty đã đổi
    Screen("defaults_drift", "Phần mặc định chưa cài", "square.stack.3d.up", "admin.defaults_drift", group="Hệ thống",   # nút cài nằm trong khối cảnh báo, chỉ khi có mục thiếu
           about="Cấu hình công ty khác bản chuẩn ở đâu. Dành cho người triển khai."),   # nút cài nằm trong khối cảnh báo, chỉ khi có mục thiếu
    Screen("agent_groups", "Nhóm công cụ của trợ lý", "square.stack.3d.up", "admin.agent_groups", group="Hệ thống",
           row_actions=(A("admin.set_agent_group", "Đổi", bind={"group": "id"}, prefill={"mode": "mode"}),),
           about="Cho hoặc cấm trợ lý đụng tới từng mảng của công ty."),
    # bộ công cụ trợ lý theo vai (0218): vai mang sẵn nhóm nào mỗi lượt — gọn ⇒ ít token; không cấp quyền
    # 0239 phần 4: câu gợi ý của trợ lý theo vai là dữ liệu công ty — bật / tắt / sửa chữ / thêm câu riêng
    Screen("role_hints", "Câu gợi ý trợ lý theo vai", "text.bubble", "core.role_hints", group="Hệ thống", pinnable=False,
           actions=(A("core.set_role_hint", "Thêm câu riêng", style="primary"),),
           row_actions=(A("core.set_role_hint", "Sửa", bind={"role": "role", "key": "key"}, prefill={"text": "text", "enabled": "enabled"}, style="primary"),
                        A("core.set_role_hint", "Tắt", bind={"role": "role", "key": "key"}, preset={"enabled": False}, when={"enabled": [True]}),
                        A("core.reset_role_hint", "Về mặc định", bind={"role": "role", "key": "key"}, when={"changed": [True]})),
           about="Các câu hỏi gợi ý hiện ở ô chat của từng vai. Sửa cho hợp cách nói của công ty."),
    Screen("role_tools", "Công cụ trợ lý theo vai", "person.crop.rectangle.stack", "core.role_tools", group="Hệ thống",
           row_actions=(A("core.set_role_tools", "Đổi", bind={"role": "role"}, prefill={"groups": "groups_in", "tools": "tools_in"}, style="primary"),
                        A("core.clear_role_tools", "Để trợ lý tự tuyển", bind={"role": "role"}, when={"state": ["set"]})),
           about="Mỗi vai thì trợ lý dùng được những công cụ nào."),
    # thanh bên trái theo vai (ADR 0255): phân hệ hiện sẵn của vai là dữ liệu công ty (gói khai mặc định, công ty đổi, nâng gói không ghi đè); không cấp quyền
    Screen("role_rail", "Thanh bên theo vai", "sidebar.left", "core.role_rail", group="Hệ thống", pinnable=False,
           row_actions=(A("core.set_role_rail", "Đổi", bind={"role": "role"}, prefill={"workspaces": "workspaces_in"}, style="primary"),
                        A("core.clear_role_rail", "Về mặc định của gói", bind={"role": "role"}, when={"state": ["set"]})),
           about="Mỗi vai mở ra thì thấy sẵn mục nào ở thanh bên trái."),
    Screen("agent", "Trợ lý được làm gì", "sparkles", "admin.agent_policies", group="Hệ thống",
           actions=(A("admin.set_agent_policy", style="primary"), A("admin.set_agent_trust", "Ngưỡng tin cậy")),
           row_actions=(A("admin.set_agent_policy", "Đổi", bind={"command": "id"},
                          prefill={"mode": "mode_set", "daily_cap": "daily_cap", "money_cap_vnd": "money_cap_vnd"}),
                        A("admin.set_agent_policy", "Nới: tự làm", bind={"command": "id"}, preset={"mode": "allow"}, when={"can_promote": ["yes"]},
                          style="primary")),
           about="Việc nào trợ lý được tự làm, việc nào phải chờ người bấm."),
    Screen("audit", "Nhật ký thao tác", "list.bullet.rectangle.fill", "admin.audit", tint="gray", group="Hệ thống",
           about="Ai đã làm gì, lúc nào. Mở khi cần tra lại một thay đổi."),
    Screen("screen_usage", "Từ điển màn hình", "book.closed", "core.screen_usage", tint="gray", group="Hệ thống", pinnable=False,
           about="Mỗi màn dùng để làm gì và 30 ngày qua có ai mở không, để biết nên giữ, gộp hay bỏ."),
    Screen("agent_actions", "Hành động của trợ lý", "point.3.connected.trianglepath.dotted", "admin.agent_actions", tint="purple", group="Hệ thống",
           open=Open("admin.trace", {"audit_id": "id"}, "Chuỗi hành động"),
           about="Trợ lý đã làm gì, ai cho phép."),
    Screen("ai_usage", "Lượt dùng trợ lý AI", "gauge.with.dots.needle.bottom.50percent", "core.ai_usage", group="Hệ thống",
           about="Trợ lý được dùng bao nhiêu lượt, ai dùng, vào việc gì."),
    # CHÍNH SÁCH TRỢ LÝ AI (0193) — của NHÀ VẬN HÀNH (``core.ai_policy``, không vai nào của khách cấp được ⇒ khách không thấy các màn này):
    # hạng, model, hạn mức token mỗi người / tháng, giọng nói; vai → hạng; báo cáo token theo người × tháng. Trợ lý không làm thay.
    Screen("ai_tiers", "Hạng trợ lý AI", "brain.head.profile", "core.ai_tiers", group="Nhà vận hành",
           actions=(A("core.save_ai_tier", style="primary"),),
           row_actions=(A("core.save_ai_tier", "Sửa", bind={"key": "key"},
                          prefill={"label": "label", "model": "model_in", "choices": "choices_in", "person_monthly_tokens": "cap_in", "voice": "voice",
                                   "is_default": "is_default", "sort": "sort"}),),
           about="Các hạng trợ lý, model và hạn mức. Dành cho nhà vận hành."),
    Screen("ai_role_tiers", "Vai → hạng trợ lý AI", "person.2.badge.gearshape", "core.ai_role_tiers", group="Nhà vận hành",
           row_actions=(A("core.set_role_ai_tier", "Đổi hạng", bind={"role": "role"}, prefill={"tier": "tier"}, style="primary"),),
           about="Mỗi vai dùng hạng trợ lý nào. Dành cho nhà vận hành."),
    Screen("ai_tokens", "Token trợ lý AI theo người", "tablecells", "core.ai_token_report", group="Nhà vận hành",
           about="Mức dùng trợ lý của từng người để tính tiền. Dành cho nhà vận hành."),
)

# Cài đặt và Vận hành có cùng nguồn khai báo màn. Giữ khoá màn để manifest dời ghim cũ sang phân hệ mới.
_SETTINGS_GROUPS = {
    "Hồ sơ công ty": ("profile", "brand", "settings", "screen_usage", "company_setup", "legal_entities", "timezone", "country"),
    "Người & quyền": ("users", "teams", "permissions", "chains", "info_access", "role_rail"),
    "Trợ lý AI": ("agent", "agent_groups", "role_hints", "role_tools", "ai_tiers", "ai_role_tiers"),
    "Tự động hoá": ("background",),
    "Dữ liệu": ("vocabulary", "field_defs", "import_retention", "import_mappings", "idempotency_retention"),
}
_ADMIN_BY_KEY = {screen.key: screen for screen in (*_STORE_SCREENS, *_ADMIN_SCREENS)}
_SETTINGS_KEYS = {key for keys in _SETTINGS_GROUPS.values() for key in keys}

m.workspace(Workspace("settings", "Cài đặt", "gearshape", tuple(
    replace(_ADMIN_BY_KEY[key], group=group, pinnable=False)
    for group, keys in _SETTINGS_GROUPS.items() for key in keys
), order=99, fixed=True))
m.workspace(Workspace("admin", "Vận hành", "gearshape.2.fill",
                      tuple(s for s in _ADMIN_BY_KEY.values() if s.key not in _SETTINGS_KEYS), order=100))
# Gói bật ở đâu, bản mới xem ở đâu: màn Ứng dụng (ADR 0305) — Cài đặt không lặp lại
m.screens("plugins", (
    Screen("instance_update", "Cập nhật", "arrow.triangle.2.circlepath", "admin.instance_update", tint="green", pinnable=False, tab_of="plugin_apps",
           about="Phiên bản của Barista và từng gói đang bật. Có bản mới thì một nút cập nhật cả bộ."),
), rank=10)
m.screens("admin", (
    Screen("deliveries", "Sự kiện lỗi", "exclamationmark.triangle.fill", "admin.deliveries", tint="red", group="Hệ thống",
           row_actions=(A("admin.retry_delivery", bind={"delivery_id": "id"}, style="primary"),
                        A("admin.dismiss_delivery", "Bỏ qua (có lý do)", bind={"delivery_id": "id"}, style="destructive")),
           about="Các việc chạy ngầm bị lỗi, bấm chạy lại hoặc bỏ qua."),
), rank=30)
