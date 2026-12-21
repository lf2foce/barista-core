"""Danh mục dùng chung qua executor và PostgreSQL thật."""

from barista.kernel import executor
from tests.conftest import Who, owner_val, q


async def test_reference_tables_are_complete_and_read_only() -> None:
    assert await owner_val("SELECT count(*) FROM core.locations WHERE parent_code IS NULL") == 34
    assert await owner_val("SELECT count(*) FROM core.locations WHERE parent_code IS NOT NULL") == 3321
    assert await owner_val("SELECT count(*) FROM core.location_changes") == 10618
    assert await owner_val("SELECT count(*) FROM core.location_changes WHERE old_code IS NULL") == 32
    assert await owner_val("SELECT count(DISTINCT new_code) FROM core.location_changes") == 3321
    for table in ("core.locations", "core.location_changes"):
        assert await owner_val("SELECT has_table_privilege('barista_app', %s, 'SELECT')", (table,))
        assert not await owner_val("SELECT has_table_privilege('barista_app', %s, 'INSERT,UPDATE,DELETE,TRUNCATE')", (table,))


async def test_locations_shared_across_tenants_and_paginated(who: Who) -> None:
    a, b = await who("admin"), await who("sale1", other=True)
    provinces = await q(a, "core.locations")
    assert len(provinces["items"]) == 34 and not provinces["has_more"]
    assert provinces == await q(b, "core.locations")
    assert provinces["items"][0]["code"] == "01"
    first = await q(a, "core.locations", level="ward", province_code="01", limit=100)
    last = await q(b, "core.locations", level="ward", province_code="01", offset=100)
    assert first["has_more"] and not last["has_more"]
    assert len({r["code"] for r in first["items"] + last["items"]}) == 126
    by_name = await q(b, "core.locations", level="ward", province_code="01", q="phuong HOAN kiem")
    assert by_name["items"][0]["code"] == "00070"
    assert by_name["items"][0]["name"] == "Phường Hoàn Kiếm"
    assert str(by_name["items"][0]["as_of"]) == "2026-09-20"
    updated = await q(b, "core.locations", level="ward", code="26248")
    assert updated["items"][0]["name"] == "Phường Trảng Bom"


async def test_legacy_code_and_names(who: Who) -> None:
    user = await who("sale1", other=True)
    found = await q(user, "core.location_changes", old_code="00061")
    assert found["status"] == "matched"
    row, = found["items"]
    assert (row["name"], row["code"], row["scope"]) == ("Phường Hoàn Kiếm", "00070", "toàn bộ")
    assert "1656/NQ-UBTVQH15" in row["reorg_resolution"]
    assert found == await q(user, "core.location_changes", old_name="  Phường HÀNG  BẠC ", old_district="quan Hoan Kiem",
                            old_province="TP. Ha Noi")
    assert (await q(user, "core.location_changes", old_name="hang bac"))["status"] == "needs_detail"
    assert (await q(user, "core.location_changes", old_name="hang bac", old_province="Đồng Nai"))["status"] == "not_found"
    assert (await q(user, "core.location_changes", old_code="00061", old_name="Hàng Bông"))["status"] == "not_found"


async def test_splits_and_missing_codes_are_never_chosen(who: Who) -> None:
    user = await who("admin")
    split = await q(user, "core.location_changes", old_code="00076")
    assert split["status"] == "needs_detail"
    assert {r["name"] for r in split["items"]} == {"Phường Hoàn Kiếm", "Phường Cửa Nam"}
    # 00025 được dùng lại, tra mã cũ phải trả về cả ba đích.
    former = await q(user, "core.location_changes", old_code="00025")
    assert former["status"] == "needs_detail" and len(former["items"]) == 3
    assert {r["old_name"] for r in former["items"]} == {"Phường Ngọc Khánh"}
    current = await q(user, "core.locations", level="ward", code="00025")
    assert current["items"][0]["name"] == "Phường Giảng Võ"
    island = await q(user, "core.location_changes", old_name="Huyện Côn Đảo")
    assert island["status"] == "needs_detail" and any(r["old_code"] is None for r in island["items"])


async def test_invalid_keys_and_unfiltered_legacy_search(who: Who) -> None:
    user = await who("admin")
    for inp in ({}, {"old_name": "%_"}, {"old_code": "61"}, {"old_code": "000_1"}, {"old_district": "Ba Đình"}):
        assert (await executor.query(user, "core.location_changes", inp)).status == "invalid"
    for inp in ({"level": "ward", "code": "01"}, {"province_code": "01"}, {"q": "%"}, {"limit": 101}):
        assert (await executor.query(user, "core.locations", inp)).status == "invalid"


async def test_prefixes_and_conflicting_unit_types(who: Who) -> None:
    user = await who("admin")
    result = await q(user, "core.locations", level="ward", q="Phuong Liet", province_code="01")
    assert "Phường Phương Liệt" in {r["name"] for r in result["items"]}
    result = await q(user, "core.location_changes", old_name="P. Ben Nghe", old_district="Q.1", old_province="TP.HCM")
    assert result["status"] == "matched" and result["items"][0]["code"] == "26740"
    for name, district in (("Xã Hàng Bạc", "Quận Hoàn Kiếm"), ("Hàng Bạc", "Huyện Hoàn Kiếm")):
        result = await q(user, "core.location_changes", old_name=name, old_district=district, old_province="Hà Nội")
        assert result["status"] == "needs_detail"


async def test_shared_http_queries_serialize_dates_and_codes(who: Who) -> None:
    from tests.test_entry import _client, _h

    headers = _h(await who("sale1", other=True))
    async with _client() as client:
        for op, data in (("locations", {"level": "ward", "code": "00070"}), ("location_changes", {"old_code": "00061"})):
            response = await client.post(f"/v1/queries/core.{op}", headers=headers, json=data)
            assert response.status_code == 200
            item, = response.json()["output"]["items"]
            assert (item["code"], item["province_code"], item["as_of"]) == ("00070", "01", "2026-09-20")
