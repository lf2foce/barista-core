"""GHẾ AGENT thay mặt người ủy quyền (ADR 0284 lát 1) — mục "Giữ bằng" của ADR cho lát 1.

Thao tác thử đăng ký TẠM vào module ``core`` (gói nền luôn bật — không phải dựng gói thế vai) suốt file này, kèm MỘT mẫu ghế ``core.lab``; gỡ khi xong file.
Người ủy quyền = giám đốc của công ty mẫu (vai có quyền ``core.seats`` mặc định). Không đụng cơ cấu mẫu (đội / thành viên); đổi quyền vai trong test thì trả lại.
"""

import asyncio
import re
import uuid
from collections.abc import AsyncIterator
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
import pytest_asyncio
from pydantic_ai.models.test import TestModel

from barista.agent import usage
from barista.kernel import ai, executor, principal, registry, seat_gate
from barista.kernel.core_ops import m
from barista.kernel.errors import Denied, Invalid
from barista.kernel.executor import Ctx, Prep
from barista.kernel.fields import Input, field
from barista.kernel.principal import system_principal
from tests.conftest import Who, ok, owner_val

SRC = Path(__file__).resolve().parents[1] / "src" / "barista"
TEMPLATE = "core.lab"


class Touch(Input):
    task_id: UUID | None = field("Việc", None)


class Plain(Input):
    text: str = field("Chữ", "")


class Spend(Input):
    amount_vnd: int = field("Số tiền", 0, kind="money")
    mode: str = field("Kiểu", "ok")


GATE = asyncio.Event()


async def lab_touch(ctx: Ctx, inp: Touch) -> dict[str, Any]:
    return {"task_id": str(inp.task_id or uuid.uuid4()), "summary": "Đã chạm"}


async def lab_plain(ctx: Ctx, inp: Plain) -> dict[str, Any]:
    return {"summary": "Đã ghi"}


async def lab_spend(ctx: Ctx, inp: Spend) -> dict[str, Any]:
    return {"summary": f"Đã chi {inp.amount_vnd}"}


async def send_prepare(prep: Prep, inp: Spend) -> dict[str, Any]:
    if inp.mode == "wait":
        await GATE.wait()
    if inp.mode == "fail_sure":
        raise Invalid("Nhà cung cấp từ chối — chưa gửi")
    if inp.mode == "fail_unknown":
        raise RuntimeError("mất mạng giữa lúc gửi")
    return {"sent": True}


async def lab_send(ctx: Ctx, inp: Spend) -> dict[str, Any]:
    return {"sent": ctx.prepared, "summary": "Đã gửi"}


async def lab_look(ctx: Ctx, inp: Plain) -> dict[str, Any]:
    return {"rows": []}


LAB: tuple[tuple[str, Any, dict[str, Any]], ...] = (("lab_touch", lab_touch, {"agent": "allow", "subject": ("flow.task", "task_id")}),
       ("lab_plain", lab_plain, {"agent": "allow"}),
       ("lab_spend", lab_spend, {"agent": "allow", "spend": "amount_vnd"}),
       ("lab_send", lab_send, {"agent": "allow", "spend": "amount_vnd", "prepare": send_prepare}),
       ("lab_record", lab_plain, {"agent": "allow", "outcome": True}),
       ("lab_propose", lab_plain, {}),
       ("lab_order", lab_spend, {"spend": "amount_vnd", "risk": "low"}),            # chi tiền MÔ PHỎNG, agent="propose" mặc định
       ("lab_real", lab_spend, {"spend": "amount_vnd", "risk": "money", "purpose": "Chi thật", "reversible": "Hoàn"}),
       ("lab_real_capped", lab_spend, {"spend": "amount_vnd", "risk": "money", "provider_capped": True, "purpose": "Chi thật", "reversible": "Hoàn"}),
       ("lab_forbidden", lab_plain, {"agent": "deny"}),
       ("lab_secret", lab_plain, {"agent": "allow"}),
       ("lab_ledger", lab_plain, {"agent": "allow", "resource": "ledger"}))
CAPS = ("core.lab_touch", "core.lab_plain", "core.lab_spend", "core.lab_send", "core.lab_record", "core.lab_propose", "core.lab_order", "core.lab_real",
        "core.lab_real_capped", "core.lab_look", "core.lab_ledger")


@pytest_asyncio.fixture(scope="module", autouse=True, loop_scope="session")
async def lab(demo: dict[str, Any]) -> AsyncIterator[None]:
    before = set(registry.OPS)
    for name, fn, extra in LAB:
        kw: dict[str, Any] = {"resource": "core.seats", "title": f"Thử {name}", **extra}
        m.command(name, **kw)(fn)
    m.query("lab_look", resource="core.seats", title="Thử xem")(lab_look)
    m.seat("lab", "Ghế thử", capabilities=CAPS, help="Ghế của bộ test")
    assert not registry.seat_template_problems()
    r = await executor.run(system_principal(demo["tenant"]), "core.default_seat_template", {"key": TEMPLATE})
    assert r.status == "ok", r.error
    try:
        yield
    finally:
        for k in set(registry.OPS) - before:
            del registry.OPS[k]
        registry.SEATS.pop(TEMPLATE, None)


async def _seat(p: Any, **mandate: Any) -> UUID:
    out = await ok(p, "core.create_seat", template=TEMPLATE, **{"capabilities": [c for c in CAPS if c != "core.lab_ledger"], **mandate})
    return UUID(str(out["seat_id"]))


async def _prep(tenant: UUID, seat_id: UUID) -> Prep:
    return await executor.core_prep(system_principal(tenant), "core").for_seat(seat_id)


async def test_only_the_core_builds_a_seat_caller() -> None:
    """``as_seat`` chỉ lõi gọi (như ``elevate``) và không bao giờ từ quyền hệ thống."""
    callers = [p.relative_to(SRC).as_posix() for p in SRC.rglob("*.py") if re.search(r"\bas_seat\(", p.read_text())]
    assert sorted(callers) == ["kernel/principal.py", "kernel/seat_gate.py"], callers
    with pytest.raises(TypeError):
        principal.as_seat(system_principal(uuid.uuid4()), uuid.uuid4())


async def test_seat_acts_for_the_delegator_and_the_log_names_both(who: Who, demo: dict[str, Any]) -> None:
    gd = await who("giamdoc")
    sid = await _seat(gd)
    prep = await _prep(demo["tenant"], sid)
    assert prep.p.user_id == gd.user_id and prep.p.via == "agent" and prep.p.seat_id == sid
    r = await prep.run("core.lab_touch")
    assert r["status"] == "ok", r
    row = await owner_val("""SELECT json_build_object('user', user_id, 'via', via, 'seat', seat_id) FROM core.audit_log
                             WHERE command = 'core.lab_touch' AND seat_id = %s ORDER BY at DESC LIMIT 1""", (sid,))
    assert row == {"user": str(gd.user_id), "via": "agent", "seat": str(sid)}
    assert (await prep.run("core.lab_propose"))["status"] == "ok"             # lệnh "propose" ghi đích danh trong ủy quyền ⇒ ghế tự làm (B.4)
    assert (await prep.query("core.lab_look")) == {"rows": []}


async def test_seat_cannot_call_outside_its_capabilities_or_the_delegators_rights(who: Who, demo: dict[str, Any]) -> None:
    gd = await who("giamdoc")
    sid = await _seat(gd, capabilities=["core.lab_touch"])
    prep = await _prep(demo["tenant"], sid)
    for name in ("core.lab_plain", "core.lab_secret"):                    # trong mẫu mà không giao / ngoài mẫu
        r = await prep.run(name)
        assert r["status"] == "denied" and "không được giao" in r["error"], (name, r)
    with pytest.raises(Denied):
        await prep.query("core.lab_look")
    # người tạo chỉ giao trong quyền HIỆN TẠI của mình: giám đốc không ghi sổ cái ⇒ không giao được
    r = await executor.run(gd, "core.create_seat", {"template": TEMPLATE, "capabilities": ["core.lab_ledger"]})
    assert r.status == "invalid" and "ngoài quyền" in r.error
    assert (await prep.run("core.decide", approval_id=str(uuid.uuid4()), approve=True))["status"] in ("denied", "not_found")


async def test_delegator_losing_the_right_takes_it_from_the_seat(who: Who, demo: dict[str, Any]) -> None:
    gd = await who("giamdoc")
    sid = await _seat(gd)
    prep = await _prep(demo["tenant"], sid)
    assert (await prep.run("core.lab_touch"))["status"] == "ok"
    grant = "SELECT scope, actions FROM core.grants WHERE tenant_id = %s AND role = 'director' AND resource = 'core.seats'"
    saved = await owner_val(f"SELECT json_build_object('scope', scope, 'actions', actions) FROM ({grant}) g", (demo["tenant"],))
    await owner_val("DELETE FROM core.grants WHERE tenant_id = %s AND role = 'director' AND resource = 'core.seats' RETURNING 1", (demo["tenant"],))
    try:
        r = await prep.run("core.lab_touch")                                   # người gọi dựng TRƯỚC khi đổi quyền ⇒ cửa ghế nạp lại, từ chối
        assert r["status"] == "denied", r
        again = await _prep(demo["tenant"], sid)                               # dựng lại ⇒ quyền mới: không còn quyền ⇒ không chạy
        assert (await again.run("core.lab_touch"))["status"] == "denied"
    finally:
        await owner_val("INSERT INTO core.grants (tenant_id, role, resource, scope, actions) VALUES (%s, 'director', 'core.seats', %s, %s) RETURNING 1",
                        (demo["tenant"], saved["scope"], saved["actions"]))
    assert (await (await _prep(demo["tenant"], sid)).run("core.lab_touch"))["status"] == "ok"


async def test_paused_stopped_and_expired_seats_are_refused_on_the_next_call(who: Who, demo: dict[str, Any]) -> None:
    gd = await who("giamdoc")
    sid = await _seat(gd)
    prep = await _prep(demo["tenant"], sid)
    await ok(gd, "core.pause_seat", seat_id=str(sid))
    r = await prep.run("core.lab_touch")
    assert r["status"] == "denied" and "tạm dừng" in r["error"]
    assert (await prep.run("core.lab_record"))["status"] == "ok"            # ghi nhận kết quả việc đã gửi vẫn được khi tạm dừng
    await ok(gd, "core.resume_seat", seat_id=str(sid))
    assert (await prep.run("core.lab_touch"))["status"] == "ok"
    await owner_val("UPDATE core.agent_seats SET expires_at = now() - interval '1 minute' WHERE id = %s RETURNING 1", (sid,))
    r = await prep.run("core.lab_touch")
    assert r["status"] == "denied" and "hết hạn" in r["error"]
    await owner_val("UPDATE core.agent_seats SET expires_at = NULL WHERE id = %s RETURNING 1", (sid,))
    out = await ok(gd, "core.stop_seat", seat_id=str(sid))
    assert out["status"] == "stopped"                                          # không còn khoản chờ ⇒ dừng hẳn ngay
    assert (await prep.run("core.lab_touch"))["status"] == "denied"
    assert (await prep.run("core.lab_record"))["status"] == "denied"           # dừng hẳn: không ghi nhận gì nữa
    with pytest.raises(Denied):
        await _prep(demo["tenant"], sid)
    r = await executor.run(gd, "core.resume_seat", {"seat_id": str(sid)})
    assert r.status == "conflict"


async def test_stopping_refuses_new_work_but_records_what_was_already_sent(who: Who, demo: dict[str, Any]) -> None:
    gd = await who("giamdoc")
    sid = await _seat(gd, money_total_vnd=1_000_000)
    prep = await _prep(demo["tenant"], sid)
    GATE.clear()
    sending = asyncio.create_task(prep.run("core.lab_send", amount_vnd=300_000, mode="wait"))
    for _ in range(200):                                                       # khoản giữ chỗ đã COMMIT trước khi gọi nhà cung cấp
        if await owner_val("SELECT count(*) FROM core.seat_holds WHERE seat_id = %s AND event = 'hold'", (sid,)):
            break
        await asyncio.sleep(0.02)
    out = await ok(gd, "core.stop_seat", seat_id=str(sid))
    assert out["status"] == "stopping" and "còn 1 việc" in out["summary"]
    r = await prep.run("core.lab_touch")
    assert r["status"] == "denied" and "đang dừng" in r["error"]
    assert (await prep.run("core.lab_send", amount_vnd=1, mode="ok"))["status"] == "denied"
    assert (await prep.run("core.lab_record"))["status"] == "ok"
    GATE.set()
    done = await sending
    assert done["status"] == "ok" and done["output"]["sent"] == {"sent": True}, done
    assert await owner_val("SELECT status FROM core.agent_seats WHERE id = %s", (sid,)) == "stopped"
    assert await owner_val("SELECT amount_vnd FROM core.seat_holds WHERE seat_id = %s AND event = 'settle'", (sid,)) == 300_000


async def test_subject_scope_of_a_capability(who: Who, demo: dict[str, Any]) -> None:
    gd = await who("giamdoc")
    own = await _prep(demo["tenant"], await _seat(gd, own_only=["core.lab_touch"]))
    created = (await own.run("core.lab_touch"))["output"]["task_id"]          # tạo mới: hồ sơ của chính ghế
    assert (await own.run("core.lab_touch", task_id=created))["status"] == "ok"
    r = await own.run("core.lab_touch", task_id=str(uuid.uuid4()))
    assert r["status"] == "denied" and "chính ghế tạo" in r["error"]
    given = uuid.uuid4()
    listed = await _prep(demo["tenant"], await _seat(gd, scopes=[{"command": "core.lab_touch", "subject_kind": "flow.task", "subject_ids": [str(given)]}]))
    assert (await listed.run("core.lab_touch", task_id=str(given)))["status"] == "ok"
    assert (await listed.run("core.lab_touch", task_id=str(uuid.uuid4())))["status"] == "denied"
    # lệnh không khai khoá hồ sơ ⇒ không lưu được phạm vi hồ sơ
    for bad in ({"own_only": ["core.lab_plain"]}, {"scopes": [{"command": "core.lab_plain", "subject_kind": "flow.task", "subject_ids": [str(given)]}]}):
        r = await executor.run(gd, "core.create_seat", {"template": TEMPLATE, "capabilities": list(CAPS[:-1]), **bad})
        assert r.status == "invalid" and "không khai hồ sơ" in r.error, (bad, r.error)


async def test_over_the_money_limit_becomes_a_proposal(who: Who, demo: dict[str, Any]) -> None:
    gd = await who("giamdoc")
    prep = await _prep(demo["tenant"], await _seat(gd, money_total_vnd=1_000_000, money_per_call_vnd=600_000))
    assert (await prep.run("core.lab_spend", amount_vnd=500_000))["status"] == "ok"
    r = await prep.run("core.lab_spend", amount_vnd=700_000)                  # vượt mức mỗi lần
    assert r["status"] == "proposed" and "mỗi lần" in " ".join(r["output"]["why"])
    r = await prep.run("core.lab_spend", amount_vnd=600_000)                  # 500k đã tiêu + 600k > 1tr
    assert r["status"] == "proposed" and "tổng hạn mức" in " ".join(r["output"]["why"])
    no_limit = await _prep(demo["tenant"], await _seat(gd))
    assert (await no_limit.run("core.lab_spend", amount_vnd=1))["status"] == "proposed"   # chưa giao hạn mức tiền ⇒ không chi thẳng
    human = await executor.run(gd, "core.lab_spend", {"amount_vnd": 9_999_999})
    assert human.status == "ok"                                                # người thật không bị hạn mức ghế


async def test_two_holds_at_once_do_not_overrun_the_budget(who: Who, demo: dict[str, Any]) -> None:
    gd = await who("giamdoc")
    sid = await _seat(gd, money_total_vnd=1_000_000)
    a, b = await _prep(demo["tenant"], sid), await _prep(demo["tenant"], sid)
    got = await asyncio.gather(a.run("core.lab_spend", amount_vnd=600_000), b.run("core.lab_spend", amount_vnd=600_000))
    assert sorted(r["status"] for r in got) == ["ok", "proposed"], got
    async with seat_gate_tx(demo["tenant"]) as conn:
        assert (await seat_gate.totals(conn, sid, "money"))["committed"] == 600_000


async def test_unknown_outcome_counts_as_spent_until_reconciled(who: Who, demo: dict[str, Any]) -> None:
    gd = await who("giamdoc")
    sid = await _seat(gd, money_total_vnd=1_000_000)
    prep = await _prep(demo["tenant"], sid)
    r = await prep.run("core.lab_send", amount_vnd=400_000, mode="fail_sure")   # nhà cung cấp từ chối chắc chắn ⇒ trả ngân sách
    assert r["status"] == "invalid"
    r = await prep.run("core.lab_send", amount_vnd=700_000, mode="fail_unknown")  # không biết tiền đã đi chưa ⇒ coi như đã tiêu
    assert r["status"] == "error"
    async with seat_gate_tx(demo["tenant"]) as conn:
        t = await seat_gate.totals(conn, sid, "money")
    assert t["committed"] == 700_000 and t["unknown"] == 1 and t["spent"] == 700_000
    assert (await prep.run("core.lab_spend", amount_vnd=400_000))["status"] == "proposed"
    ref = await owner_val("SELECT ref FROM core.seat_holds WHERE seat_id = %s AND event = 'unknown'", (sid,))
    await ok(gd, "core.reconcile_seat_hold", seat_id=str(sid), ref=ref, outcome="not_sent", note="Sao kê không có khoản này")
    assert (await prep.run("core.lab_spend", amount_vnd=400_000))["status"] == "ok"


async def test_ai_run_passes_the_thinking_level_only_when_the_pack_asks(who: Who, demo: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    """api 2.20: ``ai.run(thinking="low")`` gửi đúng mức đó cho lượt model; không nêu ⇒ không gửi mức nào. Hạn một lần gọi (api 2.24) luôn đi kèm, ngoài ra không có gì khác."""
    from barista.agent import llm

    seen: list[Any] = []
    real = llm.make_agent

    def spy(*a: Any, **kw: Any) -> Any:
        agent = real(*a, **kw)
        run = agent.run

        async def wrapped(*ra: Any, **rk: Any) -> Any:
            seen.append(rk.get("model_settings"))
            return await run(*ra, **rk)

        agent.run = wrapped  # type: ignore[method-assign]
        return agent

    monkeypatch.setattr(llm, "make_agent", spy)
    gd = await who("giamdoc")
    prep = await _prep(demo["tenant"], await _seat(gd, model_budget_vnd=4_000, model_per_call_vnd=2_000))
    for level in ("low", None):
        assert await ai.run(prep, "x", instructions="x", output_type=str, category="core:lab", modules=["core"],
                            model=TestModel(custom_output_text="ok"), thinking=level) == "ok"
    limits = {"timeout": 180.0, "request_timeout": 360.0}
    assert seen == [{**limits, "thinking": "low"}, limits]


async def test_ai_run_from_a_seat_prep_bills_the_delegator_and_the_seat_budget(who: Who, demo: dict[str, Any],
                                                                              monkeypatch: pytest.MonkeyPatch) -> None:
    gd = await who("giamdoc")
    sid = await _seat(gd, model_budget_vnd=4_000, model_per_call_vnd=2_000)
    prep = await _prep(demo["tenant"], sid)
    monkeypatch.setattr(usage, "cost_usd", lambda _m: Decimal("0.01"))           # 0,01 USD ⇒ 260 đ theo tỷ giá bản cài
    out = await ai.run(prep, "Chào", instructions="Trả lời ngắn", output_type=str, category="core:lab", modules=["core"],
                       model=TestModel(custom_output_text="xin chào"))
    assert out == "xin chào"
    await usage.flush()
    row = await owner_val("SELECT json_build_object('user', user_id, 'seat', seat_id) FROM core.ai_usage WHERE seat_id = %s", (sid,))
    assert row == {"user": str(gd.user_id), "seat": str(sid)}                   # lượt tính cho người ủy quyền, ghi theo ghế
    assert await owner_val("SELECT amount_vnd FROM core.seat_holds WHERE seat_id = %s AND kind = 'model' AND event = 'settle'", (sid,)) == 260
    monkeypatch.setattr(usage, "cost_usd", lambda _m: None)                     # chưa có giá ⇒ tính đủ mức đã giữ
    await ai.run(prep, "Lần 2", instructions="x", output_type=str, category="core:lab", modules=["core"], model=TestModel(custom_output_text="ok"))
    with pytest.raises(Denied, match="hết ngân sách model"):                   # 260 + 2000 đã dùng, lượt mới giữ 2000 > 4000 ⇒ từ chối, không gửi
        await ai.run(prep, "Lần 3", instructions="x", output_type=str, category="core:lab", modules=["core"], model=TestModel())
    with pytest.raises(Denied, match="ngân sách model"):
        await ai.run(await _prep(demo["tenant"], await _seat(gd)), "x", instructions="x", output_type=str, category="core:lab", modules=["core"],
                     model=TestModel())


async def test_bare_system_rights_still_cannot_call_a_model(demo: dict[str, Any]) -> None:
    with pytest.raises(Denied, match="quyền hệ thống"):
        await ai.run(executor.core_prep(system_principal(demo["tenant"]), "core"), "x", instructions="x", output_type=str, category="core:lab",
                     modules=["core"], model=TestModel())


async def test_only_the_delegator_or_background_work_opens_a_seat_turn(who: Who, demo: dict[str, Any]) -> None:
    gd, adm = await who("giamdoc"), await who("admin")
    sid = await _seat(gd)
    assert (await executor.core_prep(gd, "core").for_seat(sid)).p.seat_id == sid
    with pytest.raises(Denied):
        await executor.core_prep(adm, "core").for_seat(sid)                    # người khác không mở lượt của ghế không thay mặt mình
    with pytest.raises(Denied):
        await executor.core_prep(system_principal(demo["tenant"]), "flow").for_seat(sid)   # module khác không lái ghế của module này
    with pytest.raises(Denied):
        await executor.core_prep(gd, "core").run("core.lab_touch")              # prep.run chỉ trong lượt của ghế
    seats = await executor.core_prep(system_principal(demo["tenant"]), "core").seats()
    assert sid in {s["id"] for s in seats}
    # quản trị (cả công ty) dừng được ghế của người khác; không sửa được ủy quyền của họ
    r = await executor.run(adm, "core.set_seat_mandate", {"seat_id": str(sid), "capabilities": ["core.lab_touch"]})
    assert r.status == "denied"
    await ok(adm, "core.pause_seat", seat_id=str(sid))
    listing = await executor.query(gd, "core.seats", {"whose": "mine"})
    assert listing.status == "ok" and any(row["id"] == str(sid) and row["status"] == "paused" for row in listing.output["rows"])


async def test_mandate_is_versioned_and_append_only(who: Who, demo: dict[str, Any]) -> None:
    gd = await who("giamdoc")
    sid = await _seat(gd)
    await ok(gd, "core.set_seat_mandate", seat_id=str(sid), capabilities=["core.lab_plain"])
    prep = await _prep(demo["tenant"], sid)
    assert (await prep.run("core.lab_touch"))["status"] == "denied"            # bản mới thay bản cũ ngay lần gọi kế
    assert await owner_val("SELECT max(version) FROM core.seat_mandates WHERE seat_id = %s", (sid,)) == 2
    for table in ("core.seat_mandates", "core.seat_holds"):                   # ủy quyền + sổ giữ chỗ: ứng dụng chỉ đọc / thêm
        for action in ("UPDATE", "DELETE"):
            assert await owner_val("SELECT has_table_privilege('barista_app', %s, %s)", (table, action)) is False, (table, action)


def seat_gate_tx(tenant: UUID) -> Any:
    from barista.db import db

    return db.tenant_tx(system_principal(tenant))


async def test_one_hand_off_runs_a_whole_round_inside_the_limits_with_no_proposal(who: Who, demo: dict[str, Any]) -> None:
    """Nghiệm thu B.4: người dùng giao việc MỘT lần (tạo ghế + hạn mức); cả chuỗi lệnh có tiền (mô phỏng) trong phạm vi chạy trọn — 0 thẻ đề xuất."""
    gd = await who("giamdoc")
    sid = await _seat(gd, money_total_vnd=1_000_000, money_per_call_vnd=300_000)
    prep = await _prep(demo["tenant"], sid)
    steps = [("core.lab_order", {"amount_vnd": 200_000}), ("core.lab_propose", {}), ("core.lab_send", {"amount_vnd": 300_000}),
             ("core.lab_order", {"amount_vnd": 250_000}), ("core.lab_touch", {}), ("core.lab_spend", {"amount_vnd": 150_000}),
             ("core.lab_record", {})]
    for name, inp in steps:
        r = await prep.run(name, **inp)
        assert r["status"] == "ok", (name, r)
    assert await owner_val("SELECT count(*) FROM core.audit_log WHERE seat_id = %s AND status = 'proposed'", (sid,)) == 0
    async with seat_gate_tx(demo["tenant"]) as conn:
        assert (await seat_gate.totals(conn, sid, "money"))["spent"] == 900_000
    r = await prep.run("core.lab_order", amount_vnd=200_000)                   # bước kế vượt tổng hạn mức ⇒ ngoài phạm vi ⇒ đề xuất
    assert r["status"] == "proposed"


async def test_forbidden_and_uncapped_real_money_are_never_run_by_a_seat(who: Who, demo: dict[str, Any]) -> None:
    gd = await who("giamdoc")
    sid = await _seat(gd, money_total_vnd=1_000_000)
    prep = await _prep(demo["tenant"], sid)
    r = await prep.run("core.lab_real", amount_vnd=100_000)                    # tiền thật, kết nối chưa có trần phía nhà cung cấp ⇒ đề xuất
    assert r["status"] == "proposed" and "nhà cung cấp" in " ".join(r["output"]["why"])
    assert (await prep.run("core.lab_real_capped", amount_vnd=100_000))["status"] == "ok"
    # lệnh agent="deny" lọt vào ủy quyền (ghi tay vào DB, lối form đã chặn) vẫn bị từ chối ở cửa
    await owner_val("""INSERT INTO core.seat_mandates (tenant_id, seat_id, version, capabilities, money_total_vnd, created_by)
                       VALUES (%s, %s, 99, '[{"command": "core.lab_forbidden"}, {"command": "core.lab_touch"}]', 1000000, %s) RETURNING 1""",
                    (demo["tenant"], sid, gd.user_id))
    r = await prep.run("core.lab_forbidden")
    assert r["status"] == "denied", r
    r = await executor.run(gd, "core.create_seat", {"template": TEMPLATE, "capabilities": ["core.lab_forbidden"]})
    assert r.status == "invalid"
