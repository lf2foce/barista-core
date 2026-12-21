"""Địa chỉ chuyển từ nhiều hệ thống qua cùng một hàng chờ theo công ty."""

from uuid import uuid4

from barista.kernel import executor
from tests.conftest import Who, ok, owner_val, q


def _source() -> dict[str, str]:
    return dict(source="erp" + uuid4().hex[:10], entity="party", source_id="0007", kind="contact",
                original_address="Số 3 phố Mẫu, Hàng Bạc, Hoàn Kiếm, Hà Nội", address_detail="Số 3 phố Mẫu",
                layout="legacy", ward_code="00061")


async def test_original_is_immutable_and_current_requires_confirmation(who: Who) -> None:
    admin, other, sale = await who("admin"), await who("admin", other=True), await who("sale1")
    data = _source()
    out = await ok(admin, "onboard.stage_address", **data)
    key = {"address_id": out["address_id"]}
    assert out["state"] == "matched"
    assert (await ok(admin, "onboard.stage_address", **data))["skipped"]
    assert (await executor.run(admin, "onboard.stage_address", {**data, "original_address": "Khác"})).status == "conflict"
    assert (await executor.query(admin, "onboard.confirmed_address", key)).status != "ok"
    assert (await executor.query(sale, "onboard.addresses", {})).status != "ok"
    assert not (await q(other, "onboard.addresses", source=data["source"]))["rows"]
    assert (await ok(other, "onboard.stage_address", **data))["address_id"] != out["address_id"]
    row, = (await q(admin, "onboard.addresses", source=data["source"]))["rows"]
    assert row["ward_ref"].endswith("/00070") and row["province_code"] == "01"
    confirm = dict(**key, address_detail=data["address_detail"], province_code="01", ward_ref=row["ward_ref"])
    assert (await executor.run(other, "onboard.confirm_address", confirm)).status != "ok"
    for bad in ({"ward_ref": "2020-01-01/00070"}, {"province_code": "79"}, {"ward_ref": row["ward_ref"][:-5] + "00025"}):
        assert (await executor.run(admin, "onboard.confirm_address", {**confirm, **bad})).status == "invalid"
    await ok(admin, "onboard.confirm_address", **confirm)
    await ok(admin, "onboard.confirm_address", **confirm)
    assert (await executor.run(admin, "onboard.confirm_address", {**confirm, "address_detail": "Số 4"})).status == "conflict"
    assert not (await q(admin, "onboard.addresses", source=data["source"]))["rows"]
    result = await q(admin, "onboard.confirmed_address", **key)
    assert result["original_address"] == data["original_address"]
    logs = await owner_val("""SELECT jsonb_agg(input) FROM core.audit_log WHERE tenant_id=%s AND subject_kind='onboard.address'
                             AND subject_id=%s AND status='ok'""", (admin.tenant_id, out["address_id"]))
    assert logs and len(logs) >= 2 and "phố Mẫu" not in str(logs)
    confirmed, = (await q(admin, "onboard.addresses", pending=False, **key))["rows"]
    assert confirmed["state"] == "confirmed"
    assert result["normalized_address"] == "Số 3 phố Mẫu, Phường Hoàn Kiếm, Thành phố Hà Nội"
    assert (await executor.query(other, "onboard.confirmed_address", key)).status != "ok"


async def test_splits_unknown_and_reused_code(who: Who) -> None:
    admin = await who("admin")
    data = {**_source(), "ward_code": "00025", "original_address": "Số 3 phố Mẫu, Hà Nội"}
    for kind, extra, state in [
        ("legacy", {}, "needs_detail"), ("unknown", {"layout": "unknown"}, "needs_detail"),
        ("current", {"layout": "current", "province_code": "01"}, "matched"),
        ("dated", {"layout": "dated", "from_date": "2026-09-20", "province_code": "01"}, "matched"),
        ("wrong", {"layout": "current", "province_code": "79"}, "needs_detail"),
        ("name", {"ward_code": "", "ward_name": "Hàng Bạc", "district": "Hoàn Kiếm", "province": "Hà Nội"}, "matched"),
    ]:
        assert (await ok(admin, "onboard.stage_address", **{**data, "kind": kind, **extra}))["state"] == state
    rows = {r["kind"]: r for r in (await q(admin, "onboard.addresses", source=data["source"]))["rows"]}
    assert rows["current"]["ward_ref"].endswith("/00025")
    assert all("ward_ref" not in rows[k] for k in ("unknown", "legacy", "wrong"))
    assert rows["name"]["ward_ref"].endswith("/00070")
    ref = (await q(admin, "core.location_changes", old_code="00025"))["items"][0]["ref"]
    confirm = dict(address_id=rows["legacy"]["id"], address_detail="Số 3 phố Mẫu", province_code="01", ward_ref=ref)
    assert (await executor.run(admin, "onboard.confirm_address", confirm)).status == "invalid"
    confirm["evidence"] = "Đã đối chiếu hồ sơ gốc và địa giới tại số nhà"
    assert (await executor.run(admin, "onboard.confirm_address", {**confirm, "ward_ref": rows["name"]["ward_ref"]})).status == "invalid"
    await ok(admin, "onboard.confirm_address", **confirm)


async def test_adopt_only_into_mapped_party_without_overwriting_manual_changes() -> None:
    from barista import seed
    from barista.api import onboard as ob
    from tests.test_onboard_load import company, people_entity

    tid, domain = await company()
    admin = await seed.who(tid, "admin", domain)
    data = {**_source(), "entity": "person"}
    out = await ok(admin, "onboard.stage_address", **data)
    row, = (await q(admin, "onboard.addresses"))["rows"]
    pair = {"province_code": row["province_code"], "ward_ref": row["ward_ref"]}
    await ok(admin, "onboard.confirm_address", address_id=out["address_id"], address_detail=data["address_detail"], **pair)
    people = people_entity([{"source_id": data["source_id"], "name": "Người Mẫu"}, {"source_id": "8", "name": "Người Khác"}])
    run = await ob.load(tid, ob.Converter(data["source"], (people,)), by_email=f"admin@{domain}")
    assert run.created == 2
    party = await owner_val("SELECT target_id FROM onboard.source_ids WHERE tenant_id=%s AND source_id='0007'", (tid,))
    other = await owner_val("SELECT target_id FROM onboard.source_ids WHERE tenant_id=%s AND source_id='8'", (tid,))
    cmd = {"party_id": party, "address_id": out["address_id"]}
    assert (await executor.run(admin, "parties.adopt_address", {**cmd, "party_id": other})).status == "invalid"
    await ok(admin, "parties.adopt_address", **cmd)
    assert (await ok(admin, "parties.adopt_address", **cmd))["skipped"]
    assert await owner_val("SELECT original_address FROM parties.addresses WHERE party_id=%s", (party,)) == data["original_address"]
    await ok(admin, "parties.save_address", party_id=party, kind="contact", address="Số 9", **pair)
    assert (await executor.run(admin, "parties.adopt_address", cmd)).status == "conflict"
    assert await owner_val("SELECT address_detail FROM parties.addresses WHERE party_id=%s", (party,)) == "Số 9"


async def test_adopt_matches_existing_address_despite_spreadsheet_whitespace() -> None:
    from barista import seed
    from barista.api import onboard as ob
    from tests.test_onboard_load import company, people_entity

    tid, domain = await company()
    admin = await seed.who(tid, "admin", domain)
    raw = "  Số 3  phố Mẫu,\nHàng Bạc, Hoàn Kiếm, Hà Nội "
    data = {**_source(), "entity": "person", "original_address": raw}
    out = await ok(admin, "onboard.stage_address", **data)
    row, = (await q(admin, "onboard.addresses"))["rows"]
    assert row["original_address"] == raw
    await ok(admin, "onboard.confirm_address", address_id=out["address_id"], address_detail=data["address_detail"],
             province_code=row["province_code"], ward_ref=row["ward_ref"])
    await ob.load(tid, ob.Converter(data["source"], (people_entity([{"source_id": data["source_id"], "name": "Người Mẫu"}]),)),
                  by_email=f"admin@{domain}")
    party = await owner_val("SELECT target_id FROM onboard.source_ids WHERE tenant_id=%s AND source_id='0007'", (tid,))
    # Hồ sơ đã có đúng địa chỉ đó, ghi theo cách của danh bạ (gộp khoảng trắng).
    await owner_val("INSERT INTO parties.addresses (tenant_id, party_id, kind, address, source) VALUES (%s,%s,'contact',%s,'giấy tờ') RETURNING id",
                    (tid, party, " ".join(raw.split())))
    cmd = {"party_id": party, "address_id": out["address_id"]}
    await ok(admin, "parties.adopt_address", **cmd)
    assert (await ok(admin, "parties.adopt_address", **cmd))["skipped"]
    assert await owner_val("SELECT original_address FROM parties.addresses WHERE party_id=%s", (party,)) == " ".join(raw.split())


async def test_spreadsheet_dry_run_preserves_leading_zero_and_never_invents_missing_digits(who: Who) -> None:
    from barista.kernel import imports
    from tests.test_import_auto import _xlsx

    admin = await who("admin")
    source = _source()["source"]
    fields = ["source", "entity", "source_id", "kind", "original_address", "layout", "ward_code"]
    file = _xlsx({"DiaChi": [fields, [source, "project", "007", "site", "Địa chỉ một", "legacy", "00061"],
                             [source, "project", "008", "site", "Địa chỉ hai", "legacy", 61]]})
    plan = {"sheet": "DiaChi", "header_line": 1, "mapping": {k: i for i, k in enumerate(fields)}, "resolutions": {}}
    for dry in (True, False):
        result = await imports.run_plan(admin, "onboard.stage_address", imports.read_all(file), plan, dry_run=dry,
                                        file_name="diachi.xlsx", file_sha256="b" * 64)
        assert result.status == "ok", result.error
        assert result.output["summary"]["create"] == 2, result.output["rows"]
        rows = (await q(admin, "onboard.addresses", source=source))["rows"]
        if dry:
            assert not rows
        else:
            assert {r["source_id"]: r["state"] for r in rows} == {"007": "matched", "008": "needs_detail"}


async def test_next_edition_does_not_reinterpret_current_code_or_reuse_confirmation(who: Who) -> None:
    import hashlib
    import json

    import pytest

    from barista.api import NotFound
    from barista.db import db, set_session
    from barista.kernel.location_editions import append_edition

    admin = await who("admin")
    data = {**_source(), "layout": "current", "province_code": "01", "ward_code": "00070"}
    staged = await ok(admin, "onboard.stage_address", **data)
    key = {"address_id": staged["address_id"]}
    row, = (await q(admin, "onboard.addresses", source=data["source"]))["rows"]
    await ok(admin, "onboard.confirm_address", **key, province_code="01", ward_ref=row["ward_ref"], address_detail=data["address_detail"])
    raw = json.dumps({"previous_date": "2026-09-20", "as_of": "2026-09-21", "source": "Dữ liệu giả định",
                      "units": [{"code": k, "parent_code": "01", "kind": "Phường", "name": "Phường " + name, "resolution": "Ví dụ"}
                                for k, name in [("00070", "Dùng lại"), ("99991", "Đổi mã")]],
                      "changes": [{"old_code": "00070", "targets": ["99991"]}, {"old_code": "00082", "targets": ["00070"]}]}).encode()
    async with db.owner_tx() as conn, conn.transaction(force_rollback=True):
        await append_edition(conn, raw, hashlib.sha256(raw).hexdigest())
        await set_session(conn, admin)
        ctx = executor.core_ctx(conn, admin, module="onboard")
        with pytest.raises(NotFound):
            await ctx.call("onboard.confirmed_address", **key)
        pending, = (await ctx.call("onboard.addresses", source=data["source"]))["rows"]
        assert pending["ward_ref"] == "2026-09-21/99991"
        assert (await ctx.call("onboard.stage_address", **data))["skipped"]
    assert (await q(admin, "onboard.confirmed_address", **key))["ward_code"] == "00070"
