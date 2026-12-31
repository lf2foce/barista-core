"""Phần mặc định bản mới thêm cho công ty ĐANG CHẠY (ADR 0304): ba mức — hệ thống tự bổ sung · quản trị duyệt · chủ tài khoản quyết; công ty cố ý thu hẹp /
gỡ ⇒ "công ty đổi khác", không nút nào đụng. Màn, nút, bước cuối của phát hành và báo cáo dùng chung một danh sách."""

import uuid
from typing import Any, LiteralString

import pytest

from barista import defaults_report, presets, seed
from barista.db import db
from barista.kernel import executor, registry
from barista.kernel.principal import system_principal
from tests.conftest import edge, ok, owner_val, q

# hai chủ tài khoản: quyền mới phải qua người thứ hai
ADMIN = [("admin", "Quản trị", "admin", "QT", True), ("giamdoc", "Giám đốc", "director", "HQ", True)]


def _cur(**kw: Any) -> presets.Current:
    base: dict[str, Any] = {"logged": set(), "roles": set(), "teams": set(), "grants": {}, "chains": {}, "rules": {}, "settings": {}, "vocab": set(),
                            "flows": set()}
    return presets.Current(**{**base, **kw})


def _grant(role: str, res: str, scope: str, actions: str, pack: str = "p") -> presets.Item:
    return presets.Item("grant", f"{role}|{res}", pack, {"role": role, "resource": res, "scope": scope, "actions": actions.split()})


def _record(command: str, **inp: Any) -> presets.Item:
    return presets.Item("record", f"{command}:x", "p", {"command": command, "input": inp})


def test_each_kind_of_default_has_one_level() -> None:
    level = {i.key: presets.tier(i) for i in (
        presets.Item("role", "r", "p", {}), presets.Item("team", "t", "p", {}), presets.Item("flow", "f", "p", {}), presets.Item("chain", "c", "p", {}),
        presets.Item("vocab", "v", "p", {}), presets.Item("setting", "s", "p", {}), presets.Item("rule", "acct.reverse_receipt", "p", {"chain": "c"}),
        presets.Item("rule", "admin.grant_held_defaults", "p", {"chain": "c"}))}
    assert level == {"r": "admin", "t": "admin", "f": "admin", "c": "auto", "v": "auto", "s": "auto", "acct.reverse_receipt": "admin",
                     "admin.grant_held_defaults": "auto"}   # lệnh này không có luật thì từ chối chạy ⇒ thêm luật không đổi cách ai đang làm
    # kỹ năng cài vào là chạy ngay, bộ công cụ đổi việc trợ lý làm ⇒ có người duyệt; danh mục và hạng chỉ thêm lựa chọn
    assert {c: presets.tier(_record(c)) for c in ("core.install_skill", presets.ROLE_TOOLS, "schedule.save_kind", presets.ROLE_TIER,
                                                  presets.SEAT_TEMPLATE, "core.default_ai_tier", "khong.co")} == {
        "core.install_skill": "admin", presets.ROLE_TOOLS: "admin", "schedule.save_kind": "auto", presets.ROLE_TIER: "auto",
        presets.SEAT_TEMPLATE: "auto", "core.default_ai_tier": "auto", "khong.co": "admin"}


def test_a_permission_nobody_labelled_waits_for_the_owner() -> None:
    """Rà Codex 30/12: ``core.send_out`` không gắn lệnh nào nên cách suy theo rủi ro của lệnh xếp nhầm là thường. Nay không khai = chủ tài khoản quyết,
    kể cả quyền chỉ đọc."""
    for res in ("core.send_out", "ledger", "pay.slips", "parties.bank", "outbound", "tai_nguyen_la"):
        assert presets.tier(_grant("sale", res, "own", "read")) == "owner", res
    assert presets.tier(_grant("sale", "talk", "own", "read write")) == "admin"
    assert not registry.ORDINARY_RESOURCES & {g.resource for _, g in registry.info_groups()}


def test_an_ordinary_resource_may_not_carry_money_or_authority(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(registry, "ORDINARY_RESOURCES", registry.ORDINARY_RESOURCES | {"core.admin", "parties.bank"})
    with pytest.raises(RuntimeError, match=r"core\.admin khai thường nhưng có lệnh rủi ro") as e:
        registry.validate()
    assert "parties.bank khai thường nhưng là nhóm thông tin nhạy cảm" in str(e.value)
    with pytest.raises(ValueError, match="tài nguyên thường"):
        registry.Module("tmp_thuong", "Thử", pack=next(k for k in registry.PACKS if k != "base"), ordinary=("chua_khai",))
    registry.MODULES.pop("tmp_thuong")
    registry.MODULE_PACK.pop("tmp_thuong")


def test_drift_names_who_decides_and_never_calls_a_company_choice_missing() -> None:
    items = [_grant("sale", "talk", "own", "read write"), _grant("sale", "acct", "all", "read manage"), _grant("sale", "c", "team", "read write"),
             _grant("sale", "d", "own", "read"), _grant("sale", "e", "own", "read"), _grant("clerk", "talk", "own", "read"),
             presets.Item("chain", "ch", "p", {"label": "Chuỗi", "steps": [{"role": "director"}]}),
             presets.Item("rule", "x.do", "p", {"chain": "ch"}), presets.Item("role", "clerk", "p", {"label": "Thư ký"}),
             presets.Item("role", "bo", "p", {"label": "Vai công ty bỏ"}), _grant("bo", "talk", "own", "read")]
    cur = _cur(logged={("grant", "sale|c"), ("grant", "sale|d"), ("rule", "x.do"), ("role", "bo")}, roles={"sale"},
               grants={("sale", "c"): ("own", {"read", "write"}), ("sale", "e"): ("all", {"read", "write"})})
    got = {g.key: g for g in presets.drift(items, cur)}
    assert got["sale|talk"].status == "missing" and got["sale|talk"].waiting       # tài nguyên khai thường ⇒ quản trị duyệt
    assert got["sale|acct"].status == "held" and got["sale|acct"].waiting          # tiền ⇒ chủ tài khoản
    assert got["sale|c"].status == "changed" and "phạm vi own < mặc định team" in got["sale|c"].detail and not got["sale|c"].waiting
    assert got["sale|d"].status == "changed" and "đã gỡ" in got["sale|d"].detail   # đã cài rồi công ty gỡ
    assert "sale|e" not in got                                                     # rộng hơn mặc định ⇒ không báo
    assert got["ch"].status == "auto" and got["clerk"].status == "missing"
    assert "cần thêm vai" in got["clerk|talk"].detail
    assert got["x.do"].status == "changed" and "chạy thẳng" in got["x.do"].detail  # công ty bỏ luật duyệt: quyết định của công ty
    assert got["bo"].status == "changed" and "bo|talk" not in got                  # công ty bỏ vai ⇒ không hỏi quyền của vai đó


async def _exec(sql: LiteralString, params: Any = None) -> None:
    async with db.owner.connection() as conn:
        await conn.execute(sql, params)


async def _company() -> tuple[Any, Any, str]:
    d = f"{uuid.uuid4().hex[:6]}.drift.test"
    name = f"Công ty kiểm mặc định {d}"
    tid = await seed.create_tenant(name, d, packs=("finance",), people=ADMIN, about="thử kiểm mặc định")
    return tid, await seed.who(tid, "admin", d), name


async def _plan(tid: Any) -> list[presets.Item]:
    roles = set(await _all("SELECT key FROM core.roles WHERE tenant_id = %s", (tid,)))
    on = {*registry.always_on(), *await _all("SELECT pack FROM core.tenant_packs WHERE tenant_id = %s", (tid,))}
    return presets.plan(on, on, roles)


async def _pick(tid: Any, tier: str) -> presets.Item:
    """Một quyền mặc định có ghi / quản lý ĐÃ cài ở công ty, thuộc mức ``tier``."""
    return next(i for i in await _plan(tid) if i.kind == "grant" and i.data["role"] != "admin" and len(i.data["actions"]) > 1 and presets.tier(i) == tier)


async def _forget(tid: Any, it: presets.Item) -> None:
    """Đưa công ty về lúc gói chưa có mục này: không dòng, không nhật ký cài."""
    if it.kind == "grant":
        await _exec("DELETE FROM core.grants WHERE tenant_id = %s AND role = %s AND resource = %s", (tid, it.data["role"], it.data["resource"]))
    await _exec("DELETE FROM core.pack_installs WHERE tenant_id = %s AND kind = %s AND key = %s", (tid, it.kind, it.key))


async def _granted(tid: Any, it: presets.Item) -> bool:
    return bool(await _all("SELECT 1 FROM core.grants WHERE tenant_id = %s AND role = %s AND resource = %s", (tid, it.data["role"], it.data["resource"])))


async def _all(sql: LiteralString, params: Any) -> list[Any]:
    async with db.owner.connection() as conn:
        cur = await conn.execute(sql, params)
        return [next(iter(r.values())) for r in await cur.fetchall()]


def _rows(page: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {r["id"]: r for r in page["rows"]}


def _button(page: dict[str, Any], command: str) -> dict[str, Any]:
    return next(a["preset"] for b in page["header"] for a in b.get("actions", []) if a["command"] == command)


async def _bells(tid: Any, who: str, key: str) -> int:
    return int(await owner_val("""SELECT count(*) FROM core.notifications n JOIN core.users u ON u.id = n.user_id
                                  WHERE n.tenant_id = %s AND u.email LIKE %s AND n.dedupe_key LIKE %s""", (tid, f"{who}@%", f"{key}%")))


async def test_an_upgrade_fills_harmless_rows_and_leaves_the_rest_to_the_right_person() -> None:
    tid, admin, name = await _company()
    page = await q(admin, "admin.defaults_drift")
    assert not [r for r in page["rows"] if r["waiting"]], page["rows"]   # công ty mới: đủ
    assert page["header"][0]["tone"] == "ok"

    plan = await _plan(tid)
    ordinary, sensitive = await _pick(tid, "admin"), await _pick(tid, "owner")
    kind = next(i for i in plan if i.kind == "record" and i.data["command"] == "schedule.save_kind")
    rule = next(i for i in plan if i.key == "admin.grant_held_defaults")
    for it in (ordinary, sensitive, kind, rule):
        await _forget(tid, it)
    await _exec("DELETE FROM schedule.kinds WHERE tenant_id = %s AND key = %s", (tid, kind.data["input"]["key"]))
    await _exec("DELETE FROM core.approval_rules WHERE tenant_id = %s AND command = %s", (tid, rule.key))
    # công ty CỐ Ý thu hẹp một quyền mặc định khác (chỉ còn xem)
    narrow = next(i for i in plan if i.kind == "grant" and i.key not in (ordinary.key, sensitive.key) and len(i.data["actions"]) > 1 and i.data["role"] != "admin")
    await _exec("UPDATE core.grants SET actions = '{read}' WHERE tenant_id = %s AND role = %s AND resource = %s",
                (tid, narrow.data["role"], narrow.data["resource"]))

    # bước cuối của phát hành: chỉ phần vô hại vào công ty; hai người được báo đúng việc của mình
    (line,) = await defaults_report.fill(name)
    assert "dòng cấu hình" in line and "luật duyệt" in line, line
    assert await _all("SELECT 1 FROM schedule.kinds WHERE tenant_id = %s AND key = %s", (tid, kind.data["input"]["key"]))
    assert not await _granted(tid, ordinary) and not await _granted(tid, sensitive)
    assert await _bells(tid, "admin", "new_defaults:") == 1 and await _bells(tid, "giamdoc", "held_grants:") == 1
    assert (await defaults_report.fill(name))[0].endswith("không có gì để bổ sung")   # chạy lại không thêm gì

    page = await q(admin, "admin.defaults_drift")
    rows = _rows(page)
    assert rows[f"grant|{ordinary.key}"]["status"] == "missing" and rows[f"grant|{sensitive.key}"]["status"] == "held"
    assert rows[f"grant|{narrow.key}"]["status"] == "changed" and "thiếu" in rows[f"grant|{narrow.key}"]["detail"]
    report = await defaults_report.collect(name)
    assert [c["tenant"] for c in report] == [name] and defaults_report.waiting(report) == 2 and "!" in defaults_report.render(report)

    # nút của quản trị: trợ lý không bấm thay; chỉ cài mục đang hiện, kể cả khi gửi lẫn khoá của mục chờ chủ tài khoản
    items = _button(page, "admin.install_missing_defaults")["items"]
    assert items == [f"grant|{ordinary.key}"]
    r = await executor.run(admin.as_agent(), "admin.install_missing_defaults", {"items": items})
    assert r.status == "denied", (r.status, r.error)
    assert (await ok(admin, "admin.install_missing_defaults", items=["grant|khong|co"]))["installed"] == []
    out = await ok(admin, "admin.install_missing_defaults", items=[*items, f"grant|{sensitive.key}"])
    assert out["installed"] == [f"grant {ordinary.key}"], out
    assert await _granted(tid, ordinary) and not await _granted(tid, sensitive)

    # quyền nhạy cảm: một phiếu tới chủ tài khoản, liệt kê đủ vai và tài nguyên; duyệt xong mới cấp
    held = _button(page, "admin.grant_held_defaults")["items"]
    r = await executor.run(admin, "admin.grant_held_defaults", {"items": held})
    assert r.status == "pending_approval", (r.status, r.error)
    text = await owner_val("SELECT summary || coalesce(preview::text, '') FROM core.approvals WHERE id = %s", (uuid.UUID(r.approval_id),))
    assert f"[{sensitive.data['role']}]" in text and f"[{sensitive.data['resource']}]" in text, text
    assert not await _granted(tid, sensitive)
    boss = await seed.who(tid, "giamdoc", admin.email.split("@")[1])
    await ok(edge(boss), "core.decide", approval_id=r.approval_id, approve=True)
    assert await _granted(tid, sensitive)
    assert await _all("SELECT actions FROM core.grants WHERE tenant_id = %s AND role = %s AND resource = %s",
                      (tid, narrow.data["role"], narrow.data["resource"])) == [["read"]]     # chỗ công ty thu hẹp: không ai đụng
    assert not [r for r in (await q(admin, "admin.defaults_drift"))["rows"] if r["waiting"]]


async def test_without_its_approval_rule_the_sensitive_button_refuses() -> None:
    tid, admin, _ = await _company()
    sensitive = await _pick(tid, "owner")
    await _forget(tid, sensitive)
    await _exec("DELETE FROM core.approval_rules WHERE tenant_id = %s AND command = 'admin.grant_held_defaults'", (tid,))
    r = await executor.run(admin, "admin.grant_held_defaults", {"items": [f"grant|{sensitive.key}"]})
    assert r.status == "denied" and "luật duyệt" in r.error and not await _granted(tid, sensitive)


async def test_a_new_role_brings_its_ai_tier_once_the_admin_accepts_it() -> None:
    """Phần tự bổ sung gắn với vai chưa có thì CHỜ vai (không ghi nhật ký là đã cài); quản trị duyệt vai xong là có ngay, không đợi lần nâng cấp sau."""
    tid, admin, name = await _company()
    tier = next(i for i in await _plan(tid) if i.kind == "record" and i.data["command"] == presets.ROLE_TIER and i.data["input"]["role"] not in ("admin", "director"))
    role = tier.data["input"]["role"]
    await _exec("DELETE FROM core.grants WHERE tenant_id = %s AND role = %s", (tid, role))
    await _exec("DELETE FROM core.roles WHERE tenant_id = %s AND key = %s", (tid, role))
    await _exec("DELETE FROM core.pack_installs WHERE tenant_id = %s AND ((kind, key) IN (('role', %s), ('record', %s)) OR kind = 'grant' AND key LIKE %s)",
                (tid, role, tier.key, f"{role}|%"))
    await defaults_report.fill(name)
    assert not await _all("SELECT 1 FROM core.pack_installs WHERE tenant_id = %s AND key = %s", (tid, tier.key))
    page = await q(admin, "admin.defaults_drift")
    out = await ok(admin, "admin.install_missing_defaults", items=_button(page, "admin.install_missing_defaults")["items"])
    assert f"role {role}" in out["installed"] and f"record {tier.key}" in out["installed"], out
    assert await _all("SELECT ai_tier FROM core.roles WHERE tenant_id = %s AND key = %s", (tid, role)) == [tier.data["input"]["tier"]]


async def test_a_rule_whose_chain_the_company_removed_is_skipped_with_a_reason() -> None:
    tid, _, _ = await _company()
    rule = next(i for i in await _plan(tid) if i.key == "admin.grant_held_defaults")
    await _exec("DELETE FROM core.approval_rules WHERE tenant_id = %s AND chain = 'access_change'", (tid,))
    await _exec("DELETE FROM core.approval_chains WHERE tenant_id = %s AND key = 'access_change'", (tid,))
    await _forget(tid, rule)
    out = await ok(system_principal(tid), "admin.fill_defaults")
    assert out["installed"] == [] and "không còn chuỗi access_change" in out["skipped"][0]


async def test_an_upgrade_turns_on_the_pack_that_the_new_version_of_a_running_pack_needs() -> None:
    """31/12/2026: gói lập báo cáo tài chính bản mới đòi thêm gói Kế toán; công ty đã bật từ trước mất hết màn của gói vì gói Kế toán chưa bật."""
    tid, _, name = await _company()
    await _exec("INSERT INTO core.tenant_packs (tenant_id, pack) VALUES (%s, 'timekeeping')", (tid,))   # như công ty bật gói trước khi gói đòi ``hr``
    roles = await _all("SELECT key FROM core.roles WHERE tenant_id = %s ORDER BY 1", (tid,))
    grants = await _all("SELECT role || resource FROM core.grants WHERE tenant_id = %s ORDER BY 1", (tid,))
    (line,) = await defaults_report.fill(name)
    assert f"gói {registry.pack_title('hr')} (gói đang dùng cần)" in line, line
    assert set(await _all("SELECT pack FROM core.tenant_packs WHERE tenant_id = %s", (tid,))) >= {"timekeeping", "hr", "finance", "directory"}
    # bật bù chỉ cho màn hiện ra: vai và quyền của gói đó vẫn chờ người của công ty (ADR 0304)
    assert await _all("SELECT key FROM core.roles WHERE tenant_id = %s ORDER BY 1", (tid,)) == roles
    assert await _all("SELECT role || resource FROM core.grants WHERE tenant_id = %s ORDER BY 1", (tid,)) == grants
    page = (await executor.query(system_principal(tid), "admin.defaults_drift", {})).output
    assert {r["status"] for r in page["rows"] if r["pack_key"] == "hr"} & {"missing", "held"}
    assert (await ok(system_principal(tid), "admin.fill_defaults"))["also_enabled"] == []   # chạy lại không làm gì thêm
