"""NẠP BÙ (ADR 0263 bổ sung 01/12/2026, api 1.90) trên dữ liệu GIẢ: phiên bản ánh xạ riêng từng thực thể; sổ mã gốc nhớ đầu vào lần đồng bộ trước (kể cả
bản ghi nạp trước khi sổ có cột này — nhớ khi dấu khớp); nguồn đổi ⇒ ``adjust(new, prev, target)`` trả các bước bằng lệnh có sẵn; nguồn xoá ⇒ ``retire``."""

from typing import Any
from uuid import UUID

import pytest

from barista.api import onboard as ob
from barista.db import db
from barista.kernel import onboard as kernel_onboard
from tests.conftest import owner_val
from tests.test_onboard_load import _names, company


def _to_input(r: dict[str, Any], ids: ob.Ids) -> dict[str, Any]:
    return {"display_name": r["name"], "kind": "person"}


def entity(rows: list[dict[str, Any]], name: str = "person", *, version: str = "", log: list[tuple[Any, ...]] | None = None,
           retire: bool = False) -> ob.Entity:
    """Người giả: đổi tên ở nguồn ⇒ MỘT bước ``parties.update``; nguồn xoá ⇒ đổi tên thành "(đã xoá ở nguồn)"."""
    def adjust(new: dict[str, Any], prev: dict[str, Any], target: UUID | None) -> list[ob.Step]:
        if log is not None:
            log.append(("adjust", prev.get("display_name"), new["display_name"]))
        if prev.get("display_name") == new["display_name"]:
            return []
        return [("parties.update", {"party_id": str(target), "display_name": new["display_name"]})]

    def gone(prev: dict[str, Any], target: UUID | None) -> list[ob.Step]:
        if log is not None:
            log.append(("retire", prev.get("display_name")))
        return [("parties.update", {"party_id": str(target), "display_name": f"{prev['display_name']} (đã xoá ở nguồn)"})]

    return ob.Entity(name, lambda: list(rows), "parties.create", _to_input, "party_id", label=name, version=version, adjust=adjust,
                     retire=gone if retire else None)


async def test_bumping_one_entity_version_touches_only_that_entity() -> None:
    tid, domain = await company()
    a = [{"source_id": "1", "name": "Người Giả Một"}]
    b = [{"source_id": "9", "name": "Người Giả Chín"}]
    first = await ob.load(tid, ob.Converter("hecu", (entity(a, "nhom_a", version="1"), entity(b, "nhom_b", version="1")), mapping_version="x"),
                          by_email=f"admin@{domain}")
    assert first.created == 2
    log: list[tuple[Any, ...]] = []
    r = await ob.load(tid, ob.Converter("hecu", (entity(a, "nhom_a", version="2", log=log), entity(b, "nhom_b", version="1", log=log)),
                                        mapping_version="y"), by_email=f"admin@{domain}")
    assert (r.created, r.updated, r.skipped, r.exceptions) == (0, 1, 1, 0)   # đổi phiên bản bộ chuyển không chạm thực thể đã khai phiên bản riêng
    assert log == [("adjust", "Người Giả Một", "Người Giả Một")]              # cùng đầu vào ⇒ bộ chuyển trả không bước nào, sổ ghi phiên bản mới
    assert r.entities["nhom_a"]["updated"] == 1 and r.entities["nhom_b"]["skipped"] == 1


async def test_a_source_change_runs_the_adjust_steps_against_what_was_last_synced() -> None:
    tid, domain = await company()
    rows = [{"source_id": "1", "name": "Người Giả Một"}, {"source_id": "2", "name": "Người Giả Hai"}]
    log: list[tuple[Any, ...]] = []
    await ob.load(tid, ob.Converter("hecu", (entity(rows, log=log),)), by_email=f"admin@{domain}")
    for name in ("Người Giả Hai B", "Người Giả Hai C"):
        rows[1] = {"source_id": "2", "name": name}
        r = await ob.load(tid, ob.Converter("hecu", (entity(rows, log=log),)), by_email=f"admin@{domain}")
        assert (r.created, r.updated, r.skipped, r.exceptions) == (0, 1, 1, 0)
    assert log == [("adjust", "Người Giả Hai", "Người Giả Hai B"), ("adjust", "Người Giả Hai B", "Người Giả Hai C")]   # prev = lần ĐỒNG BỘ trước, không phải lần tạo
    assert await _names(tid) == ["Người Giả Hai C", "Người Giả Một"]
    assert await owner_val("SELECT input->>'display_name' FROM onboard.source_ids WHERE tenant_id = %s AND source_id = '2'", (tid,)) == "Người Giả Hai C"


async def test_rows_loaded_before_inputs_were_kept_are_remembered_when_the_fingerprint_matches() -> None:
    tid, domain = await company()
    rows = [{"source_id": "1", "name": "Người Giả Một"}]
    await ob.load(tid, ob.Converter("hecu", (entity(rows),)), by_email=f"admin@{domain}")
    async with db.owner.connection() as c:   # giả bản ghi nạp trước khi sổ có cột đầu vào
        await c.execute("UPDATE onboard.source_ids SET input = NULL WHERE tenant_id = %s", (tid,))
    rows[0] = {"source_id": "1", "name": "Người Giả Một (đổi)"}
    blind = await ob.load(tid, ob.Converter("hecu", (entity(rows),)), by_email=f"admin@{domain}")
    assert (blind.updated, blind.exceptions) == (0, 1)   # chưa nhớ thứ đã gửi ⇒ không đoán bước, thành ngoại lệ
    assert await owner_val("SELECT reason FROM onboard.exceptions WHERE run_id = %s", (blind.run_id,)) == "changed_after_load"
    rows[0] = {"source_id": "1", "name": "Người Giả Một"}   # chạy lại với ĐÚNG nguồn đã nạp ⇒ dấu khớp ⇒ sổ nhớ đầu vào
    same = await ob.load(tid, ob.Converter("hecu", (entity(rows),)), by_email=f"admin@{domain}")
    assert (same.skipped, same.exceptions) == (1, 0)
    assert await owner_val("SELECT input->>'display_name' FROM onboard.source_ids WHERE tenant_id = %s", (tid,)) == "Người Giả Một"
    rows[0] = {"source_id": "1", "name": "Người Giả Một (đổi)"}
    r = await ob.load(tid, ob.Converter("hecu", (entity(rows),)), by_email=f"admin@{domain}")
    assert (r.updated, r.exceptions) == (1, 0)
    assert await _names(tid) == ["Người Giả Một (đổi)"]


async def test_a_record_deleted_at_the_source_retires_once_and_a_return_adjusts_from_nothing() -> None:
    tid, domain = await company()
    rows = [{"source_id": "1", "name": "Người Giả Một"}, {"source_id": "2", "name": "Người Giả Hai"}]
    log: list[tuple[Any, ...]] = []
    await ob.load(tid, ob.Converter("hecu", (entity(rows, retire=True, log=log),)), by_email=f"admin@{domain}")
    gone = await ob.load(tid, ob.Converter("hecu", (entity(rows[:1], retire=True, log=log),)), by_email=f"admin@{domain}")
    assert (gone.retired, gone.exceptions, gone.skipped) == (1, 0, 1)
    assert await _names(tid) == ["Người Giả Hai (đã xoá ở nguồn)", "Người Giả Một"]
    quiet = await ob.load(tid, ob.Converter("hecu", (entity(rows[:1], retire=True, log=log),)), by_email=f"admin@{domain}")
    assert (quiet.retired, quiet.exceptions) == (0, 0)   # đã gỡ ⇒ lượt sau im lặng, không gỡ lần hai
    back = await ob.load(tid, ob.Converter("hecu", (entity(rows, retire=True, log=log),)), by_email=f"admin@{domain}")
    assert (back.updated, back.exceptions) == (1, 0)
    assert log == [("retire", "Người Giả Hai"), ("adjust", None, "Người Giả Hai")]   # prev == {} = đã gỡ rồi xuất hiện lại
    assert await _names(tid) == ["Người Giả Hai", "Người Giả Một"]


async def test_a_failed_step_keeps_the_last_synced_input_so_the_next_run_retries() -> None:
    tid, domain = await company()
    rows = [{"source_id": "1", "name": "Người Giả Một"}]
    await ob.load(tid, ob.Converter("hecu", (entity(rows),)), by_email=f"admin@{domain}")
    rows[0] = {"source_id": "1", "name": "  "}   # lệnh sửa từ chối tên trống ⇒ bước lỗi
    bad = await ob.load(tid, ob.Converter("hecu", (entity(rows),)), by_email=f"admin@{domain}")
    assert (bad.updated, bad.exceptions) == (0, 1)
    assert await owner_val("SELECT reason FROM onboard.exceptions WHERE run_id = %s", (bad.run_id,)) == "rejected"
    assert await owner_val("SELECT input->>'display_name' FROM onboard.source_ids WHERE tenant_id = %s", (tid,)) == "Người Giả Một"
    rows[0] = {"source_id": "1", "name": "Người Giả Một (sửa)"}
    r = await ob.load(tid, ob.Converter("hecu", (entity(rows),)), by_email=f"admin@{domain}")
    assert (r.updated, r.exceptions) == (1, 0)
    assert await _names(tid) == ["Người Giả Một (sửa)"]


def test_update_and_adjust_are_one_path() -> None:
    e = ob.Entity("person", list, "parties.create", _to_input, "party_id", update="parties.update", adjust=lambda n, p, t: [])
    with pytest.raises(ValueError, match="update HOẶC adjust"):
        kernel_onboard._check(ob.Converter("hecu", (e,)), {})


def moving(rows: list[dict[str, Any]], log: list[tuple[Any, ...]], *, declare: bool = True) -> ob.Entity:
    """Người giả đổi tên qua HAI bước: bước 1 đặt tên tạm, bước 2 đặt tên mới (tên trống ⇒ bước 2 bị lệnh từ chối). ``declare`` = bước 1 khai trạng thái sau bước."""
    def adjust(new: dict[str, Any], prev: dict[str, Any], target: UUID | None) -> list[ob.Step]:
        log.append((prev.get("display_name"), new["display_name"]))
        if prev.get("display_name") == new["display_name"]:
            return []
        mid = {"party_id": str(target), "display_name": f"{prev['display_name']} (đang đổi)"}
        return [("parties.update", mid, {"display_name": mid["display_name"], "kind": "person"}) if declare else ("parties.update", mid),
                ("parties.update", {"party_id": str(target), "display_name": new["display_name"]})]

    return ob.Entity("person", lambda: list(rows), "parties.create", _to_input, "party_id", label="person", adjust=adjust)


async def test_a_change_that_stops_halfway_leaves_the_registry_telling_what_is_really_there() -> None:
    tid, domain = await company()
    rows = [{"source_id": "1", "name": "Người Giả Một"}]
    log: list[tuple[Any, ...]] = []
    await ob.load(tid, ob.Converter("hecu", (moving(rows, log),)), by_email=f"admin@{domain}")
    rows[0] = {"source_id": "1", "name": "  "}   # bước 1 chạy, bước 2 bị từ chối
    bad = await ob.load(tid, ob.Converter("hecu", (moving(rows, log),)), by_email=f"admin@{domain}")
    assert (bad.updated, bad.exceptions) == (0, 1) and await _names(tid) == ["Người Giả Một (đang đổi)"]
    assert await owner_val("SELECT input->>'display_name' FROM onboard.source_ids WHERE tenant_id = %s", (tid,)) == "Người Giả Một (đang đổi)"
    rows[0] = {"source_id": "1", "name": "Người Giả Một"}   # nguồn QUAY VỀ như lần nạp đầu: không được "khớp dấu, bỏ qua" — Barista đang mang tên tạm
    back = await ob.load(tid, ob.Converter("hecu", (moving(rows, log),)), by_email=f"admin@{domain}")
    assert (back.updated, back.skipped, back.exceptions) == (1, 0, 0)
    assert log[-1] == ("Người Giả Một (đang đổi)", "Người Giả Một")   # bước tính từ thứ Barista ĐANG có, không từ lần nạp đầu
    assert await _names(tid) == ["Người Giả Một"]
    quiet = await ob.load(tid, ob.Converter("hecu", (moving(rows, log),)), by_email=f"admin@{domain}")
    assert (quiet.updated, quiet.skipped) == (0, 1)


async def test_every_step_but_the_last_must_say_what_it_leaves_behind() -> None:
    tid, domain = await company()
    rows = [{"source_id": "1", "name": "Người Giả Một"}]
    await ob.load(tid, ob.Converter("hecu", (moving(rows, [], declare=False),)), by_email=f"admin@{domain}")
    rows[0] = {"source_id": "1", "name": "Người Giả Một B"}
    with pytest.raises(ob.ConverterError, match="sau bước"):
        await ob.load(tid, ob.Converter("hecu", (moving(rows, [], declare=False),)), by_email=f"admin@{domain}")
    assert await _names(tid) == ["Người Giả Một"]   # chưa bước nào chạy


async def test_inputs_are_kept_only_for_entities_that_adjust_or_retire_and_old_copies_are_dropped_on_the_next_run() -> None:
    """Đầu vào lệnh có thể mang dữ liệu cá nhân (giấy tờ, ngày sinh): sổ mã gốc nhớ nó CHỈ khi ``adjust`` / ``retire`` cần làm ``prev``; thực thể khác giữ
    dấu vân tay thôi, bản nhớ cũ (nạp trước quy tắc này) xoá ở lượt chạy lại kế tiếp — dấu khớp, không chạy lệnh nào."""
    tid, domain = await company()
    rows = [{"source_id": "1", "name": "Người Giả Giấy Tờ"}]
    plain = ob.Entity("giay_to", lambda: list(rows), "parties.create", _to_input, "party_id", label="giấy tờ")   # không adjust / retire
    first = await ob.load(tid, ob.Converter("hecu", (plain, entity([{"source_id": "2", "name": "Người Giả Có Prev"}]))), by_email=f"admin@{domain}")
    assert (first.created, first.exceptions) == (2, 0)
    kept = "SELECT entity, input IS NOT NULL AS kept FROM onboard.source_ids WHERE tenant_id = %s ORDER BY entity"
    async with db.owner.connection() as c:
        assert [(r["entity"], r["kept"]) for r in await (await c.execute(kept, (tid,))).fetchall()] == [("giay_to", False), ("person", True)]
        await c.execute("UPDATE onboard.source_ids SET input = '{\"display_name\": \"bản sao cũ\"}' WHERE tenant_id = %s AND entity = 'giay_to'", (tid,))
    again = await ob.load(tid, ob.Converter("hecu", (plain, entity([{"source_id": "2", "name": "Người Giả Có Prev"}]))), by_email=f"admin@{domain}")
    assert (again.created, again.updated, again.skipped, again.exceptions) == (0, 0, 2, 0)
    async with db.owner.connection() as c:   # bản sao cũ đã xoá, bản cần cho prev còn
        assert [(r["entity"], r["kept"]) for r in await (await c.execute(kept, (tid,))).fetchall()] == [("giay_to", False), ("person", True)]
