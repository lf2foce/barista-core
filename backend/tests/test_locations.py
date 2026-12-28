"""Danh mục dùng chung qua executor và PostgreSQL thật."""

from barista.kernel import executor
from tests.conftest import Who, owner_val, q


async def test_reference_tables_are_complete_and_read_only() -> None:
    assert await owner_val("SELECT count(*) FROM core.locations WHERE as_of='2026-09-20' AND parent_code IS NULL") == 34
    assert await owner_val("SELECT count(*) FROM core.locations WHERE as_of='2026-09-20' AND parent_code IS NOT NULL") == 3321
    assert await owner_val("SELECT count(*) FROM core.location_changes WHERE previous_date IS NULL") == 10618
    assert await owner_val("SELECT count(*) FROM core.location_changes WHERE previous_date IS NULL AND old_code IS NULL") == 32
    assert await owner_val("SELECT count(DISTINCT new_code) FROM core.location_changes WHERE previous_date IS NULL") == 3321
    for table in ("core.locations", "core.location_changes", "core.location_editions"):
        assert await owner_val("SELECT has_table_privilege('barista_app', %s, 'SELECT')", (table,))
        assert not await owner_val("SELECT has_table_privilege('barista_app', %s, 'INSERT,UPDATE,DELETE,TRUNCATE')", (table,))


async def test_locations_shared_across_tenants_and_paginated(who: Who) -> None:
    a, b = await who("admin"), await who("sale1", other=True)
    provinces = await q(a, "core.locations", as_of="2026-09-20")
    assert len(provinces["items"]) == 34 and not provinces["has_more"]
    assert provinces == await q(b, "core.locations", as_of="2026-09-20")
    assert provinces["items"][0]["code"] == "01"
    first = await q(a, "core.locations", as_of="2026-09-20", level="ward", province_code="01", limit=100)
    last = await q(b, "core.locations", as_of="2026-09-20", level="ward", province_code="01", offset=100)
    assert first["has_more"] and not last["has_more"]
    assert len({r["code"] for r in first["items"] + last["items"]}) == 126
    by_name = await q(b, "core.locations", as_of="2026-09-20", level="ward", province_code="01", q="phuong HOAN kiem")
    assert by_name["items"][0]["code"] == "00070"
    assert by_name["items"][0]["name"] == "Phường Hoàn Kiếm"
    assert str(by_name["items"][0]["as_of"]) == "2026-09-20"
    updated = await q(b, "core.locations", as_of="2026-09-20", level="ward", code="26248")
    assert updated["items"][0]["name"] == "Phường Trảng Bom"


async def test_verified_spellings_belong_to_the_exact_ward_and_edition(who: Who) -> None:
    from datetime import date

    from barista.kernel.location_names import alternate_name

    user = await who("admin")
    day = "2026-09-20"
    for province, code, name, variant in (
        ("24", "07330", "Xã Phúc Hoà", "Xã Phúc Hòa"),
        ("66", "24184", "Xã Ea H'Leo", "Xã Ea H’Leo"),
        ("86", "29254", "Phường Nguyệt Hoá", "Phường Nguyệt Hóa"),
        ("96", "32041", "Phường Hoà Thành", "Phường Hòa Thành"),
    ):
        row, = (await q(user, "core.locations", as_of=day, level="ward", province_code=province, code=code))["items"]
        assert (row["name"], row["alternate_names"], row["ref"]) == (name, [variant], f"{day}/{code}")
        assert alternate_name(date(2095, 1, 1), province, code, name) is None
        assert alternate_name(date.fromisoformat(day), "01", code, name) is None
        assert alternate_name(date.fromisoformat(day), province, code, "Xã khác") is None
    row, = (await q(user, "core.locations", as_of=day, level="ward", code="00070"))["items"]
    assert "alternate_names" not in row


async def test_legacy_code_and_names(who: Who) -> None:
    user = await who("sale1", other=True)
    found = await q(user, "core.location_changes", as_of="2026-09-20", old_code="00061")
    assert found["status"] == "matched"
    row, = found["items"]
    assert (row["name"], row["code"], row["scope"]) == ("Phường Hoàn Kiếm", "00070", "toàn bộ")
    assert "1656/NQ-UBTVQH15" in row["reorg_resolution"]
    assert found == await q(user, "core.location_changes", as_of="2026-09-20", old_name="  Phường HÀNG  BẠC ", old_district="quan Hoan Kiem",
                            old_province="TP. Ha Noi")
    assert (await q(user, "core.location_changes", as_of="2026-09-20", old_name="hang bac"))["status"] == "needs_detail"
    assert (await q(user, "core.location_changes", as_of="2026-09-20", old_name="hang bac", old_province="Đồng Nai"))["status"] == "not_found"
    assert (await q(user, "core.location_changes", as_of="2026-09-20", old_code="00061", old_name="Hàng Bông"))["status"] == "not_found"


async def test_splits_and_missing_codes_are_never_chosen(who: Who) -> None:
    user = await who("admin")
    split = await q(user, "core.location_changes", as_of="2026-09-20", old_code="00076")
    assert split["status"] == "needs_detail"
    assert {r["name"] for r in split["items"]} == {"Phường Hoàn Kiếm", "Phường Cửa Nam"}
    # 00025 được dùng lại, tra mã cũ phải trả về cả ba đích.
    former = await q(user, "core.location_changes", as_of="2026-09-20", old_code="00025")
    assert former["status"] == "needs_detail" and len(former["items"]) == 3
    assert {r["old_name"] for r in former["items"]} == {"Phường Ngọc Khánh"}
    current = await q(user, "core.locations", as_of="2026-09-20", level="ward", code="00025")
    assert current["items"][0]["name"] == "Phường Giảng Võ"
    island = await q(user, "core.location_changes", as_of="2026-09-20", old_name="Huyện Côn Đảo")
    assert island["status"] == "needs_detail" and any(r["old_code"] is None for r in island["items"])


async def test_invalid_keys_and_unfiltered_legacy_search(who: Who) -> None:
    user = await who("admin")
    for inp in ({}, {"old_name": "%_"}, {"old_code": "61"}, {"old_code": "000_1"}, {"old_district": "Ba Đình"}):
        assert (await executor.query(user, "core.location_changes", inp)).status == "invalid"
    for inp in ({"level": "ward", "code": "01"}, {"province_code": "01"}, {"q": "%"}, {"limit": 101}):
        assert (await executor.query(user, "core.locations", inp)).status == "invalid"


async def test_prefixes_and_conflicting_unit_types(who: Who) -> None:
    user = await who("admin")
    result = await q(user, "core.locations", as_of="2026-09-20", level="ward", q="Phuong Liet", province_code="01")
    assert "Phường Phương Liệt" in {r["name"] for r in result["items"]}
    result = await q(user, "core.location_changes", as_of="2026-09-20", old_name="P. Ben Nghe", old_district="Q.1", old_province="TP.HCM")
    assert result["status"] == "matched" and result["items"][0]["code"] == "26740"
    for name, district in (("Xã Hàng Bạc", "Quận Hoàn Kiếm"), ("Hàng Bạc", "Huyện Hoàn Kiếm")):
        result = await q(user, "core.location_changes", as_of="2026-09-20", old_name=name, old_district=district, old_province="Hà Nội")
        assert result["status"] == "needs_detail"


async def test_shared_http_queries_serialize_dates_and_codes(who: Who) -> None:
    from tests.test_entry import _client, _h

    headers = _h(await who("sale1", other=True))
    async with _client() as client:
        for op, data in (("locations", {"level": "ward", "code": "00070"}), ("location_changes", {"old_code": "00061"})):
            response = await client.post(f"/v1/queries/core.{op}", headers=headers, json={**data, "as_of": "2026-09-20"})
            assert response.status_code == 200
            assert len(response.json()["output"]["edition"]["digest"]) == 64
            item, = response.json()["output"]["items"]
            assert (item["code"], item["province_code"], item["as_of"]) == ("00070", "01", "2026-09-20")


async def test_current_location_picker_is_scoped_and_searches_all_wards(who: Who) -> None:
    from tests.test_entry import _client, _h

    headers = _h(await who("admin"))
    async with _client() as client:
        provinces = (await client.get("/v1/options/core.province_options", headers=headers)).json()["output"]
        assert len(provinces) == 34 and any(p["value"] == "01" for p in provinces)
        url = "/v1/options/core.ward_options"
        assert (await client.get(url, headers=headers)).json()["output"] == []
        wards = (await client.get(url + "?province_code=01", headers=headers)).json()["output"]
        assert len(wards) == 126
        options = (await client.get(url + "?province_code=01&q=hoan+kiem&limit=5", headers=headers)).json()["output"]
        assert any(o["label"] == "Phường Hoàn Kiếm" and o["value"].endswith("/00070") for o in options)
        assert not any(w["value"].endswith("/26248") for w in wards)


async def test_editions_reuse_code_split_and_rejoin_without_rewriting_history(who: Who) -> None:
    import hashlib
    import json
    from datetime import date

    import pytest

    from barista.db import db
    from barista.kernel import core_ops
    from barista.kernel.location_editions import append_edition

    user = await who("admin")
    assert (await q(user, "core.locations", as_of="2025-01-01"))["status"] == "unavailable"
    assert (await q(user, "core.location_changes", old_code="00061", from_date="2025-01-01"))["status"] == "unavailable"
    async with db.owner_tx() as conn, conn.transaction(force_rollback=True):
        ctx = executor.core_ctx(conn, user, module="core")

        async def change(code: str, start: str | None, end: str | None):
            return await core_ops.location_changes(ctx, core_ops.LocationChangesIn.model_validate(
                {"old_code": code, "from_date": start, "as_of": end}))

        async def publish(prev: str, day: str, units: list[tuple[str, str]], links: dict[str, list[str]]) -> None:
            raw = json.dumps({"previous_date": prev, "as_of": day, "source": "Dữ liệu giả định",
                              "units": [{"code": k, "parent_code": "01", "kind": "Phường", "name": "Phường " + name,
                                         "resolution": "Ví dụ"} for k, name in units],
                              "changes": [{"old_code": k, "targets": v} for k, v in links.items()]}).encode()
            await append_edition(conn, raw, hashlib.sha256(raw).hexdigest())

        base, one, two, three = "2026-09-20", "2090-01-01", "2091-01-01", "2092-01-01"
        with pytest.raises(ValueError, match="dấu kiểm tra"):
            await append_edition(conn, b"{}", "bad")
        with pytest.raises(ValueError, match="Đích"):
            await publish(base, one, [], {"00070": ["99999"]})
        with pytest.raises(ValueError, match="tỉnh cha"):
            await publish(base, one, [], {"01": ["04"]})
        with pytest.raises(ValueError, match="dùng lại"):
            await publish(base, one, [("00070", "Mới")], {"00082": ["00070"]})
        for _ in range(2):
            await publish(base, one, [("00070", "Dùng lại"), ("99991", "Đổi mã")], {"00070": ["99991"], "00082": ["00070"]})
        with pytest.raises(ValueError, match="Mốc gốc"):
            await publish(base, two, [], {"99991": ["00070"]})
        await publish(one, two, [("99992", "Bắc"), ("99993", "Nam")], {"99991": ["99992", "99993"]})
        await publish(two, three, [("99994", "Nhập lại")], {"99992": ["99994"], "99993": ["99994"]})
        assert (await change("00070", base, "2089-12-31"))["items"][0]["name"] == "Phường Hoàn Kiếm"
        assert (await change("00070", one, three))["items"][0]["name"] == "Phường Dùng lại"
        moved = await change("00070", base, one)
        assert moved["status"] == "matched" and moved["items"][0]["code"] == "99991"
        assert (await change("00061", None, one))["items"][0]["code"] == "99991"
        split = await change("00061", None, two)
        assert {r["code"] for r in split["items"]} == {"99992", "99993"} and split["status"] == "needs_detail"
        merged = await change("00070", base, three)
        assert len(merged["items"]) == 1 and merged["items"][0]["code"] == "99994" and merged["status"] == "needs_detail"
        assert (await change("01", one, three))["items"][0]["name"] == "Thành phố Hà Nội"
        now = await core_ops.locations(ctx, core_ops.LocationsIn(level="ward", code="00070"))
        assert now["items"][0]["as_of"] == date.fromisoformat(base)
        assert not (await core_ops.locations(ctx, core_ops.LocationsIn(level="ward", code="99991", as_of=date.fromisoformat(two))))["items"]


async def test_prepare_edition_and_migrate_offline_files(tmp_path) -> None:
    import json

    import pytest

    from barista.db import db
    from barista.kernel.location_editions import migration_steps, prepare

    raw = json.dumps({"previous_date": "2026-09-20", "as_of": "2095-01-01", "source": "Kiểm thử",
                      "units": [], "changes": [{"old_code": "00070", "targets": ["00082"]}]}).encode()
    assert prepare(tmp_path, tmp_path, raw) == {"units": 3354, "changes": 1, "splits": 0}
    assert not list(tmp_path.iterdir())
    prepare(tmp_path, tmp_path, raw, 16)
    name = "016_location_vn_20950101.sql"
    load = migration_steps(tmp_path, tmp_path)["base/" + name]
    payload = tmp_path / "vn-20950101.json"
    async with db.owner_tx() as conn, conn.transaction(force_rollback=True):
        payload.write_bytes(raw + b" ")
        with pytest.raises(ValueError, match="Sai dấu"):
            await load(conn)
        payload.write_bytes(raw)
        await load(conn)
        await conn.execute((tmp_path / name).read_text().encode())
        cursor = await conn.execute("SELECT count(*) AS n FROM core.locations WHERE as_of='2095-01-01'")
        row = await cursor.fetchone()
        assert row and row["n"] == 3354
