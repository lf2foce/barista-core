"""Kỹ năng trợ lý (0198): DỮ LIỆU công ty — bộ mặc định của gói cài một lần (giữ bản công ty sửa), công ty soạn → gửi duyệt → người KHÁC duyệt →
đang dùng → ngừng. Mỗi lượt trợ lý chỉ thấy danh sách ngắn kỹ năng ĐANG DÙNG cho vai người hỏi; ``core.use_skill`` trả hướng dẫn + mở công cụ của
kỹ năng nhưng KHÔNG cấp quyền; kỹ năng đã dùng ghi vào ``core.ai_usage.skills``. Model giả theo kịch bản."""

import uuid
from typing import Any
from unittest.mock import patch

import pytest

from barista import seed
from barista.agent import chat
from barista.kernel import executor, registry, skill_specs
from barista.kernel.principal import system_principal
from tests.conftest import fresh_phone, owner_val, q
from tests.test_assistant import Scripted, load

PEOPLE = [("qt", "Quản trị", "admin", "QT", True), ("gd", "Giám đốc", "director", "HQ", True),
          ("lead", "Trưởng nhóm", "team_lead", "KD-A", True), ("sale1", "Sale Một", "sale", "KD-A", False)]
GUIDE = "1. Gọi crm__brief để lấy danh sách khách cần chăm.\n2. Xếp theo độ gấp trên thẻ, mỗi khách một lý do ngắn."


async def _company() -> tuple[Any, str]:
    d = f"{uuid.uuid4().hex[:6]}.skill.test"
    tid = await seed.create_tenant("Công ty kỹ năng (test)", d, people=PEOPLE, packs=("crm",))
    # gói nền mang sẵn kỹ năng mặc định (tim_vi_sao — 0220 lát 6); các test ở đây đo vòng đời kỹ năng CỦA CÔNG TY từ một bảng trống
    # ⇒ ngừng bản mặc định đó (giữ khoá — cài lại không thêm), các câu đếm bên dưới chỉ nhìn kỹ năng test tạo
    await owner_val("WITH u AS (UPDATE core.ai_skills SET status = 'retired' WHERE tenant_id = %s AND key = 'tim_vi_sao' RETURNING 1) SELECT count(*) FROM u", (tid,))
    return tid, d


def _skill(key: str, **kw: Any) -> dict[str, Any]:
    return {"key": key, "title": kw.get("title", "Ưu tiên gọi khách"), "when_to_use": kw.get("when", "Sale hỏi hôm nay nên gọi ai trước"),
            "roles": kw.get("roles", ["sale"]), "instructions": kw.get("instructions", GUIDE), "tools": kw.get("tools", ["crm.brief"])}


async def _ok(p: Any, op: str, args: dict[str, Any]) -> Any:
    r = await executor.run(p, op, args)
    assert r.status == "ok", (op, r.status, r.error)
    return r.output


async def _turn(p: Any, message: str, script: list[Any]) -> tuple[list[dict[str, Any]], Scripted]:
    events: list[dict[str, Any]] = []

    async def emit(ev: dict[str, Any]) -> None:
        events.append(ev)

    model = Scripted(script)
    await chat.chat_turn(p, message, emit=emit, model=model)
    return events, model


async def _activate(qt: Any, gd: Any, data: dict[str, Any]) -> None:
    await _ok(qt, "core.save_skill", data)
    await _ok(qt, "core.submit_skill", {"key": data["key"]})
    await _ok(gd, "core.approve_skill", {"key": data["key"]})


async def test_only_active_skills_of_the_askers_role_are_listed() -> None:
    tid, d = await _company()
    qt, gd, lead, sale = [await seed.who(tid, u, d) for u in ("qt", "gd", "lead", "sale1")]
    await _ok(qt, "core.save_skill", _skill("goi_truoc"))
    _, model = await _turn(sale, "Hôm nay gọi ai trước?", ["Chưa có gì."])
    assert "ky_nang_goi_truoc" not in model.instructions_seen[0]             # nháp: trợ lý không thấy
    await _ok(qt, "core.submit_skill", {"key": "goi_truoc"})
    await _ok(gd, "core.approve_skill", {"key": "goi_truoc"})
    _, model = await _turn(sale, "Hôm nay gọi ai trước?", ["Dạ."])
    assert "ky_nang_goi_truoc" in model.instructions_seen[0] and GUIDE not in model.instructions_seen[0]   # mức 1 trong danh mục, hướng dẫn chưa
    _, model = await _turn(lead, "Hôm nay gọi ai trước?", ["Dạ."])
    assert "ky_nang_goi_truoc" not in model.instructions_seen[0]             # vai không có trong danh sách vai của kỹ năng
    await _ok(gd, "core.retire_skill", {"key": "goi_truoc"})
    _, model = await _turn(sale, "Hôm nay gọi ai trước?", ["Dạ."])
    assert "ky_nang_goi_truoc" not in model.instructions_seen[0]             # đã ngừng


async def test_the_author_cannot_approve_and_the_assistant_cannot_manage_skills() -> None:
    tid, d = await _company()
    qt, gd, sale = [await seed.who(tid, u, d) for u in ("qt", "gd", "sale1")]
    await _ok(qt, "core.save_skill", _skill("goi_truoc"))
    r = await executor.run(gd, "core.approve_skill", {"key": "goi_truoc"})
    assert r.status != "ok" and "gửi duyệt" in (r.error or "")                # chưa gửi duyệt
    await _ok(qt, "core.submit_skill", {"key": "goi_truoc"})
    r = await executor.run(qt, "core.approve_skill", {"key": "goi_truoc"})
    assert r.status != "ok" and "không tự duyệt" in (r.error or "")
    # người sửa nháp sau cùng là người soạn: giám đốc sửa ⇒ chính giám đốc không duyệt được, quản trị duyệt được
    await _ok(gd, "core.save_skill", _skill("goi_truoc", title="Ưu tiên gọi khách (sửa)"))
    await _ok(gd, "core.submit_skill", {"key": "goi_truoc"})
    assert (await executor.run(gd, "core.approve_skill", {"key": "goi_truoc"})).status != "ok"
    await _ok(qt, "core.approve_skill", {"key": "goi_truoc"})
    # sale không có quyền tài nguyên kỹ năng; trợ lý (kể cả của quản trị) không soạn / duyệt thay
    assert (await executor.run(sale, "core.save_skill", _skill("cua_sale"))).status == "denied"
    for op in ("core.save_skill", "core.submit_skill", "core.approve_skill", "core.retire_skill", "core.install_skill"):
        assert registry.OPS[op].agent == "deny"
    assert not {op.name for op, _ in await chat.catalog(qt)} & {"core.save_skill", "core.approve_skill", "core.retire_skill"}
    # nháp được sửa tại chỗ ⇒ vẫn một bản, nay đang dùng
    assert await owner_val("SELECT json_agg(status ORDER BY version) FROM core.ai_skills WHERE tenant_id = %s AND key <> 'tim_vi_sao'", (tid,)) == ["active"]


async def test_new_version_waits_for_approval_while_the_old_one_keeps_running() -> None:
    tid, d = await _company()
    qt, gd, sale = [await seed.who(tid, u, d) for u in ("qt", "gd", "sale1")]
    await _activate(qt, gd, _skill("goi_truoc"))
    await _ok(qt, "core.save_skill", _skill("goi_truoc", instructions=GUIDE + "\n3. Bản mới."))
    assert await owner_val("SELECT json_agg(json_build_array(version, status) ORDER BY version) FROM core.ai_skills WHERE tenant_id = %s AND key <> 'tim_vi_sao'",
                           (tid,)) == [[1, "active"], [2, "draft"]]
    _, model = await _turn(sale, "Hôm nay gọi ai trước?", [[load("ky_nang_goi_truoc")], "Dạ."])
    assert "1. Gọi crm__brief" in model.texts[1] and "Bản mới" not in model.texts[1]   # trợ lý vẫn dùng bản đã duyệt
    await _ok(qt, "core.submit_skill", {"key": "goi_truoc"})
    await _ok(gd, "core.approve_skill", {"key": "goi_truoc"})
    assert await owner_val("SELECT json_agg(json_build_array(version, status) ORDER BY version) FROM core.ai_skills WHERE tenant_id = %s AND key <> 'tim_vi_sao'",
                           (tid,)) == [[1, "retired"], [2, "active"]]


async def test_use_skill_returns_instructions_but_never_opens_a_tool_the_asker_lacks() -> None:
    tid, d = await _company()
    qt, gd, sale = [await seed.who(tid, u, d) for u in ("qt", "gd", "sale1")]
    await _activate(qt, gd, _skill("goi_truoc", tools=["crm.brief", "admin.users"]))
    await _activate(qt, gd, _skill("chi_quan_tri", title="Xem người dùng", when="Hỏi ai bị khoá", tools=["admin.users"]))
    events, model = await _turn(sale, "Hôm nay gọi ai trước?", [[load("ky_nang_goi_truoc")], "Dạ."])
    assert "admin__users" not in model.tools_seen[0]
    got = model.texts[1]
    assert "1. Gọi crm__brief" in got and "Công cụ của kỹ năng: crm__brief\n" in got and "ngoài quyền" in got   # công cụ ngoài quyền: không mở, nói rõ
    assert "admin__users" not in model.tools_seen[1] and "crm__brief" in model.tools_seen[1]
    assert any(e.get("type") == "step" and e.get("tool") == "core.use_skill" and e.get("summary") == "Ưu tiên gọi khách" for e in events)
    # kỹ năng mà người hỏi không có công cụ nào của nó: không nằm trong danh mục ⇒ nạp không được
    _, model = await _turn(sale, "Ai bị khoá?", [[load("ky_nang_chi_quan_tri")], "Dạ."])
    assert "ky_nang_chi_quan_tri" not in model.instructions_seen[0] and "No capability found" in str(model.returns[0])
    # khoá + phiên bản kỹ năng ghi vào lượt dùng
    sale_id = sale.user_id
    used = await owner_val("SELECT json_agg(skills ORDER BY at) FROM core.ai_usage WHERE tenant_id = %s AND user_id = %s AND skills IS NOT NULL",
                           (tid, sale_id))
    assert used == [["goi_truoc@1"]]


async def test_at_most_two_skills_per_turn() -> None:
    tid, d = await _company()
    qt, gd, sale = [await seed.who(tid, u, d) for u in ("qt", "gd", "sale1")]
    for k in ("mot", "hai", "ba"):
        await _activate(qt, gd, _skill(k, title=f"Kỹ năng {k}"))
    _, model = await _turn(sale, "Hôm nay gọi ai trước?", [[load("ky_nang_mot")], [load("ky_nang_hai")], [load("ky_nang_ba")], "Dạ."])
    assert f"Đã mở {skill_specs.OPEN_MAX} kỹ năng" in str(model.returns[2]) and "ky_nang_ba" not in model.texts[3]
    assert skill_specs.OPEN_MAX == 2


async def test_size_cap_and_policy_values_are_rejected() -> None:
    tid, d = await _company()
    qt = await seed.who(tid, "qt", d)
    r = await executor.run(qt, "core.save_skill", _skill("qua_dai", instructions="x" * (skill_specs.MAX_CHARS + 1)))
    assert r.status != "ok"
    for bad in ("Khách quá 20% ngân sách thì bỏ qua", "Chỉ gọi khách ngân sách trên 3 tỷ", "Hoa hồng 1,5 % mỗi căn"):
        r = await executor.run(qt, "core.save_skill", _skill("chinh_sach", instructions=bad))
        assert r.status != "ok" and "giá trị chính sách" in (r.error or ""), bad
    await _ok(qt, "core.save_skill", _skill("duoc", instructions="Chọn 5 khách quá hạn lâu nhất, mỗi khách 3 câu."))   # số đếm cách làm thì được
    r = await executor.run(qt, "core.save_skill", _skill("cong_cu_la", tools=["crm.khong_co"]))
    assert r.status != "ok" and "crm.khong_co" in (r.error or "")
    with pytest.raises(ValueError):
        skill_specs.declare("x" * 2, title="T", when_to_use="Khi", roles=("sale",), instructions="Mức phí 2% cho mọi căn")


async def _company_with_pack_skill(key: str, monkeypatch: pytest.MonkeyPatch) -> tuple[Any, str]:
    record = skill_specs.declare(key, title="Ưu tiên gọi khách", when_to_use="Sale hỏi hôm nay gọi ai trước", roles=("sale",),
                                 instructions=GUIDE, tools=("crm.brief",))
    crm = registry.PACKS["crm"]
    monkeypatch.setitem(crm.__dict__, "records", (*crm.records, record))
    return await _company()


@patch.dict(skill_specs.DECLARED)
async def test_pack_skills_follow_switch_in_chat_and_my_skills(monkeypatch: pytest.MonkeyPatch) -> None:
    key = "goi_khach_theo_vung"
    tid, d = await _company_with_pack_skill(key, monkeypatch)
    assert await owner_val("SELECT pack FROM core.ai_skills WHERE tenant_id = %s AND key = %s", (tid, key)) == "crm"
    qt, gd, sale = [await seed.who(tid, u, d) for u in ("qt", "gd", "sale1")]
    await _activate(qt, gd, _skill(key, title="Gọi khách theo vùng"))
    await _activate(qt, gd, _skill("viec_chung", title="Việc chung", tools=[], instructions="Hỏi mục tiêu hôm nay."))

    for enabled in (False, True):
        await _ok(qt, "admin.set_pack", {"pack": "crm", "enabled": enabled})
        _, model = await _turn(sale, "Hôm nay làm gì?", ["Dạ."])
        card = await q(sale, "core.my_skills")
        titles = {t["title"] for b in card["blocks"] if b.get("type") == "tiles" for t in b["items"]}
        assert (f"ky_nang_{key}" in model.instructions_seen[0]) is enabled
        assert ("Gọi khách theo vùng" in titles) is enabled
        assert "ky_nang_viec_chung" in model.instructions_seen[0] and "Việc chung" in titles


@patch.dict(skill_specs.DECLARED)
async def test_pack_defaults_are_installed_once_and_company_edits_are_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    key = f"mac_dinh_{uuid.uuid4().hex[:6]}"
    tid, d = await _company_with_pack_skill(key, monkeypatch)
    qt, gd, sale = [await seed.who(tid, u, d) for u in ("qt", "gd", "sale1")]
    assert await owner_val("SELECT json_build_array(version, status, source, pack, author_id) FROM core.ai_skills WHERE tenant_id = %s AND key = %s",
                           (tid, key)) == [1, "active", "pack", "crm", None]
    _, model = await _turn(sale, "Hôm nay gọi ai trước?", ["Dạ."])
    assert f"ky_nang_{key}" in model.instructions_seen[0]
    # công ty sửa (bản 2 đang dùng) rồi ngừng ⇒ cài lại mặc định (nâng cấp bản cài) không thêm, không ghi đè, không bật lại
    await _activate(qt, gd, {**_skill(key), "instructions": GUIDE + "\n3. Cách của công ty."})
    await _ok(gd, "core.retire_skill", {"key": key})
    before = await owner_val("SELECT count(*) FROM core.ai_skills WHERE tenant_id = %s AND key <> 'tim_vi_sao'", (tid,))
    await _ok(system_principal(tid), "admin.install_defaults", {"packs": ["base", "crm"]})
    await owner_val("DELETE FROM core.pack_installs WHERE tenant_id = %s AND kind = 'record' AND key LIKE 'core.install_skill:%%' RETURNING 1", (tid,))
    await _ok(system_principal(tid), "admin.install_defaults", {"packs": ["base", "crm"]})   # kể cả mất nhật ký cài: lệnh tự giữ bản công ty
    assert await owner_val("SELECT count(*) FROM core.ai_skills WHERE tenant_id = %s AND key <> 'tim_vi_sao'", (tid,)) == before
    assert await owner_val("SELECT json_agg(status ORDER BY version) FROM core.ai_skills WHERE tenant_id = %s AND key = %s",
                           (tid, key)) == ["retired", "retired"]
    # người gọi chỉ nêu khoá: không có lời khai của gói ⇒ không cài được gì (không có đường đưa nội dung chưa duyệt vào "đang dùng")
    r = await executor.run(qt, "core.install_skill", {"key": key})            # hợp đồng nội bộ của cài mặc định: người không gọi thẳng được
    assert r.status != "ok"
    r = await executor.run(system_principal(tid), "core.install_skill", {"key": "khong_co_trong_goi"})
    assert r.status != "ok"                                                   # không có lời khai của gói ⇒ không cài được gì


async def test_my_month_counts_only_my_own_work() -> None:
    tid, d = await _company()
    sale, lead = [await seed.who(tid, u, d) for u in ("sale1", "lead")]
    out = await _ok(sale, "crm.create_lead", {"name": "Khách Thử Tháng", "phone": fresh_phone(), "offering_code": ""})
    lead_id = out["lead_id"]
    await _ok(sale, "crm.log_activity", {"lead_id": lead_id, "kind": "call", "outcome": "connected", "note": "Đã gọi"})
    await _ok(sale, "crm.log_activity", {"lead_id": lead_id, "kind": "note", "note": "Ghi chú nội bộ — không tính liên hệ"})
    r = await executor.query(sale, "crm.my_month", {})
    assert r.status == "ok", r.error
    table = next(b["page"] for b in r.output["blocks"] if b["type"] == "table")
    now = {row["id"]: row["now"] for row in table["rows"]}
    assert now["contacted"] == 1 and now["touches"] == 1 and now["talked"] == 1
    r = await executor.query(lead, "crm.my_month", {})                       # trưởng nhóm thấy lead của đội nhưng số là việc của CHÍNH mình
    table = next(b["page"] for b in r.output["blocks"] if b["type"] == "table")
    assert {row["id"]: row["now"] for row in table["rows"]}["contacted"] == 0
    assert (await executor.query(sale, "crm.my_month", {"month": "2099-01"})).status != "ok"


async def test_guided_rules_are_separate_from_chat_and_bound_to_a_reviewed_revision(monkeypatch: pytest.MonkeyPatch) -> None:
    from barista.kernel import ai

    tid, d = await _company()
    qt, gd, sale = [await seed.who(tid, user, d) for user in ("qt", "gd", "sale1")]
    other, domain = await _company()
    outsider = await seed.who(other, "qt", domain)
    wf = skill_specs.skill_workflow("core", resource="core.ai_skills", title="Thử quy trình", question="Cần theo dõi trường hợp nào?",
        cases={"late": "Trễ", "early": "Sớm"}, actions={"review": "Xem", "suggest": "Đề xuất việc"}, examples={"late": "Trễ hẹn", "early": "Trước hẹn"})

    async def model(*args: Any, **kw: Any) -> Any:
        assert not kw.get("tools")
        return kw["output_type"](issue="ok", changes=[{"case": "late", "action": "suggest"}])

    monkeypatch.setattr(ai, "run", model)
    try:
        ask = {"key": wf.key, "goal": "Trễ thì đề xuất việc"}
        for op in ("core.design_skill", "core.propose_workflow", "core.skill_preview", "core.workflow_state"):
            assert registry.OPS[op].agent == "deny"
        assert (await executor.run(sale, "core.design_skill", ask)).status == "denied"
        first = await _ok(qt, "core.design_skill", ask)
        assert not (await executor.query(outsider, "core.skill_preview", {"preview_id": first["preview_id"]})).ok
        await _ok(qt, "core.propose_workflow", {"preview_id": first["preview_id"]})
        assert not (await executor.run(qt, "core.save_skill", _skill(wf.key))).ok
        second = await _ok(qt, "core.design_skill", ask)
        await _ok(qt, "core.propose_workflow", {"preview_id": second["preview_id"]})
        assert not (await executor.run(gd, "core.approve_skill", {"key": wf.key, "proposal_id": first["preview_id"]})).ok
        await _ok(gd, "core.approve_skill", {"key": wf.key, "proposal_id": second["preview_id"]})
        assert await owner_val("SELECT workflow->'rules' FROM core.ai_skills WHERE tenant_id=%s AND key=%s AND status='active'", (tid, wf.key)) == {
            "early": "review", "late": "suggest"}
        assert not await owner_val("SELECT count(*) FROM core.ai_skills WHERE tenant_id=%s AND key=%s", (other, wf.key))
        _, seen = await _turn(qt, "Xem quy trình", ["Dạ."])
        assert f"ky_nang_{wf.key}" not in seen.instructions_seen[0]
    finally:
        del skill_specs.WORKFLOWS[wf.key]
