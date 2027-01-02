"""KHOÁ HỒ SƠ trên mọi dấu vết (ADR 0270 mục A): lệnh khai hồ sơ nó tác động (``subject=`` / ``shows=`` trỏ màn hồ sơ), EXECUTOR ghi ``(subject_kind,
subject_id)`` lên nhật ký lệnh, phiếu duyệt, thẻ đề xuất và sự kiện — module không tự ghi.

Phần CẤU TRÚC (không DB, áp cho mọi gói đang cài — có trong ``tests/pack_guards.txt``): lệnh GHI công khai chưa khai hồ sơ bị ĐẾM. Lõi: con số theo module
chỉ được GIẢM (lệnh mới phải khai, hoặc hạ số khi khai thêm cho lệnh cũ). Gói ngoài repo: từng lệnh chưa khai nêu ở ``core_guards.json`` của gói
(``commands_without_subject``: {"<module>": "<số>: vì sao chưa khai / khi nào khai"})."""

import uuid
from collections import Counter
from datetime import timedelta
from typing import Any

from barista.agent import morning
from barista.kernel import executor, loader, registry
from barista.kernel.clock import today
from tests.conftest import Who, approved, ok, owner_val
from tests.module_src import core_modules, declared

loader.load()

# Lệnh ghi công khai CHƯA khai hồ sơ của các module trong repo này, đo 29/11/2026. Chỉ được GIẢM. Phần lớn là lệnh cấu hình (quản trị, chính sách trợ lý,
# cài đặt) không tác động một hồ sơ nào; phần còn lại chờ module khai loại hồ sơ của mình (``m.subject``) rồi khai ``subject=`` ở lệnh.
# (admin 35 = 33 + ``admin.set_background`` của mục F + ``admin.request_update`` của ADR 0278 — lệnh cấu hình công ty / bản cài, không gắn hồ sơ.)
# (acct 40 = 42 − 4 lệnh trên lệnh chi nay khai hồ sơ ``acct.payout`` (ADR 0280) + ``acct.upload_slip`` / ``acct.drop_slip`` — chứng từ chưa thuộc lệnh chi nào.)
# (acct 43 = 40 + ``acct.share_pay_link`` / ``acct.revoke_pay_link`` / ``acct.link_upload`` của ADR 0281 — link thu tiền của MỘT khoản phải thu; khoản phải
#  thu chưa là loại hồ sơ của acct. Khai ``acct.receivable`` (m.subject) thì ba lệnh này khai subject= và trần về 40.)
# (schedule 20 = 14 + sáu lệnh của ADR 0293, connectors 7 = 6 + ``connectors.drop_mine`` — lịch ngoài và địa chỉ lịch của CHÍNH người bấm, không gắn hồ sơ.)
# (papers 7 = 6 + ``papers.upload_template`` của ADR 0279 lát 3 — tải mẫu Word: lệnh cấu hình mẫu văn bản như ``create_template``, không gắn hồ sơ.)
# (leadflow 11 = 9 + ``assign_many`` / ``junk`` của ADR 0294 — một lần bấm tác động NHIỀU lead, từng lead có dòng ở lịch sử chia; mkt 13 = 12 +
#  ``tag_plan`` của ADR 0294 — gắn kế hoạch cho nhiều chiến dịch một lần.)
# (core 39 = 29 + mười lệnh chia sẻ tài liệu của ADR 0299 — loại tài liệu (``m.document``) không phải loại hồ sơ; dấu vết nằm ở ``core.document_send_events``.)
# (kb 10 = 9 + ``kb.publish_document`` của ADR 0299 — tài liệu trên kệ chưa là loại hồ sơ của kb, như ``add_document`` / ``update_document``.)
# (admin 37 = 35 + ``design_setup`` / ``apply_setting_baseline``, core 41 = 39 + ``design_skill`` / ``propose_workflow`` của ADR 0300 — soạn thử và đổi cấu hình
#  của công ty, không tác động hồ sơ nào; dấu vết nằm ở ``core.setting_history``, ``core.ai_skills`` và phiếu duyệt.)
# (core 46 = 41 + ba lệnh thư mục nhóm, đổi trạng thái và khôi phục phiên bản của m.document theo ADR 0299.)
# (admin 38 = 37 + ``admin.grant_held_defaults`` của ADR 0304 — chủ tài khoản duyệt các quyền bản mới cần: cấu hình công ty, dấu vết ở phiếu duyệt.)
# (acct 45 = 43 + ``load_old_balances`` / ``drop_old_balances`` 31/12 — bảng cân đối của phần mềm cũ để so trước ngày chạy thật: theo pháp nhân + ngày, không gắn hồ sơ.)
# (admin 39 = 38 + ``admin.ask_app`` của ADR 0309 — nhân viên xin bật ứng dụng: chỉ báo quản trị, như ``admin.request_update``; không gắn hồ sơ nào.)
WITHOUT_SUBJECT = {
    "acct": 45, "admin": 39, "apps": 10, "asks": 6, "books": 7, "connect": 5, "connectors": 7, "core": 46, "crm": 3, "flow": 4, "hr": 12, "kb": 10,
    "kpi": 4, "leadflow": 11, "meet": 15, "memory": 3, "mgmt": 2, "mkt": 13, "onboard": 3, "outbound": 5, "papers": 7, "parties": 3, "pay": 10,
    "schedule": 20, "talk": 13, "timekeeping": 16, "training": 8, "work": 3,
}


def _writes() -> list[registry.Op]:
    return [o for o in registry.OPS.values() if o.kind == "command" and not o.internal]


def test_core_write_commands_without_a_record_only_go_down() -> None:
    ours = core_modules()
    missing = Counter(o.module for o in _writes() if o.module in ours and registry.subject_decl(o) is None)
    assert sum(1 for o in _writes() if o.module in ours) >= 300   # cách liệt kê hỏng thì không để test xanh vì danh sách rỗng
    over = {m: (n, WITHOUT_SUBJECT.get(m, 0)) for m, n in sorted(missing.items()) if n > WITHOUT_SUBJECT.get(m, 0)}
    assert not over, (f"lệnh ghi MỚI chưa khai hồ sơ (module: (đang có, trần)) {over} — khai subject=(\"<module>.<loại>\", \"<ô mang mã>\") ở @m.command "
                      "(ADR 0270 mục A), hoặc shows= trỏ màn hồ sơ đã khai m.subject(view=)")


def _ceiling(why: str) -> int:
    head = why.split(":", 1)[0].strip()
    assert head.isdigit() and ":" in why and why.split(":", 1)[1].strip(), f"commands_without_subject: giá trị phải dạng \"<số>: <lý do>\" — đang là {why!r}"
    return int(head)


def test_pack_write_commands_without_a_record_only_go_down() -> None:
    """Gói ngoài repo: mỗi MODULE của gói còn lệnh ghi chưa khai hồ sơ nêu con số + lý do ở ``<package>/core_guards.json``:
    ``"commands_without_subject": {"<module>": "<số>: <lý do / khi nào khai>"}`` — số chỉ được GIẢM, hết thì xoá dòng."""
    ours, allowed = core_modules(), declared("commands_without_subject")
    missing = Counter(o.module for o in _writes() if o.module not in ours and registry.subject_decl(o) is None)
    over = {m: (n, _ceiling(allowed[m]) if m in allowed else 0) for m, n in sorted(missing.items()) if m not in allowed or n > _ceiling(allowed[m])}
    assert not over, (f"lệnh ghi của gói chưa khai hồ sơ (module: (đang có, trần gói khai)) {over} — khai subject= ở lệnh (ADR 0270 mục A), hoặc ghi "
                      "\"<module>\": \"<số>: <lý do>\" vào <package>/core_guards.json › commands_without_subject")
    assert not (stale := sorted(m for m in allowed if m not in missing)), f"core_guards.json › commands_without_subject: module {stale} đã khai hết — xoá dòng"


def test_declared_kinds_resolve_from_input_then_output_and_never_guess() -> None:
    op, tid = registry.OPS["flow.set_task"], uuid.uuid4()
    assert registry.subject_key(op, {"task_id": str(tid)}) == ("flow.task", tid)
    assert registry.subject_key(registry.OPS["flow.create_task"], {"title": "x"}, {"task_id": str(tid)}) == ("flow.task", tid)   # lệnh tạo: mã ở kết quả
    assert registry.subject_key(registry.OPS["flow.create_task"], {"title": "x"}, None) is None
    assert registry.subject_key(op, {"task_id": "không phải mã"}) is None
    attach = registry.OPS["core.attach_file"]                                                   # lệnh chung: loại nằm ở ô đầu vào
    assert registry.subject_key(attach, {"subject_kind": "flow.task", "subject_id": str(tid)}) == ("flow.task", tid)
    assert registry.subject_key(attach, {"subject_kind": "khong.co", "subject_id": str(tid)}) is None   # loại chưa khai m.subject ⇒ không ghi khoá
    assert registry.subject_decl(registry.OPS["flow.propose_plan"]) == ("flow.plan", "plan_id")   # suy từ shows= + m.subject(view=)
    assert registry.subject_decl(registry.OPS["admin.set_grant"]) is None


async def _trail(table: str, col: str, task: str) -> list[dict[str, Any]]:
    return await owner_val(f"SELECT coalesce(jsonb_agg(jsonb_build_object('c', {col}, 'k', subject_kind) ORDER BY {col}), '[]') "
                           f"FROM {table} WHERE subject_id = %s", (uuid.UUID(task),))


async def test_executor_stamps_the_record_on_audit_and_events(who: Who) -> None:
    truonga, gd = await who("truonga"), await who("giamdoc")
    made = await ok(truonga, "flow.create_task", title=f"Việc có khoá hồ sơ {uuid.uuid4().hex[:6]}", assignee_email=truonga.email)
    task = str(made["task_id"])
    await ok(truonga, "flow.set_task", task_id=task, status="doing")
    assert await _trail("core.audit_log", "command", task) == [{"c": "flow.create_task", "k": "flow.task"}, {"c": "flow.set_task", "k": "flow.task"}]
    # sự kiện lệnh phát mang cùng khoá (lệnh tạo: mã ở kết quả; khoá suy từ shows= + m.subject(view=)) — payload không bị thêm khoá lạ
    plan = str((await ok(gd, "flow.propose_plan", title=f"Kế hoạch có khoá {uuid.uuid4().hex[:6]}", team_code="MKT", due_on=(today() + timedelta(days=9)).isoformat(),
                         tasks=[{"title": "Việc một", "assignee_email": gd.email}]))["plan_id"])
    assert {"c": "flow.plan_created", "k": "flow.plan"} in await _trail("core.events", "type", plan)
    assert await owner_val("SELECT count(*) FROM core.events WHERE payload ? '_subject'") == 0
    # lệnh không gắn hồ sơ ⇒ để trống, không đoán
    await ok(truonga, "core.read_notifications", ids=[])
    assert await owner_val("SELECT count(*) FROM core.audit_log WHERE command = 'core.read_notifications' AND subject_id IS NOT NULL") == 0


async def test_approval_and_proposal_carry_the_target_commands_record(who: Who) -> None:
    admin, truonga = await who("admin"), await who("truonga")
    made = await ok(truonga, "flow.create_task", title=f"Việc qua duyệt {uuid.uuid4().hex[:6]}", assignee_email=truonga.email)
    task = str(made["task_id"])
    await approved(admin, "admin.set_chain", key="khoa_ho_so", label="Kiểm khoá hồ sơ", steps="owner")
    await approved(admin, "admin.set_rule", command="flow.set_task", chain="khoa_ho_so")
    try:
        r = await executor.run(truonga, "flow.set_task", {"task_id": task, "status": "doing"})
        assert r.status == "pending_approval", (r.status, r.error)
        assert await _trail("core.approvals", "command", task) == [{"c": "flow.set_task", "k": "flow.task"}]
    finally:
        await approved(admin, "admin.set_rule", command="flow.set_task", chain="")
    n = await morning.file_cards(truonga, f"test:{uuid.uuid4().hex[:8]}", [{"kind": "proposal", "command": "flow.set_task", "title": "Đóng việc",
                                                                           "input": {"task_id": task, "status": "done"}}], "kiểm khoá hồ sơ")
    assert n == 1
    assert await _trail("core.proposals", "command", task) == [{"c": "flow.set_task", "k": "flow.task"}]
