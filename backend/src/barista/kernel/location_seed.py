"""Dữ liệu cố định của base/014. Bản cập nhật phải có migration riêng."""

import csv
import hashlib
import io
from pathlib import Path
from typing import Any

from psycopg import AsyncConnection

from barista.kernel.location_names import name_key

_DATA = Path(__file__).resolve().parents[1] / "locations" / "vn-20260920"
_FILES = {
    "tinh.csv": ("2bda02d41f3dd0613fd59b906480f03ad72797f684c25bb97497a980db82a506", 34),
    "xa.csv": ("33f8810314511fd0996a569fd3a21c1cbdc668dcbebdec63c038f188cce1e618", 3321),
    "xa-cu-moi.csv": ("039640e635bb3151ca4ea927cfce9a6a6baf8cdce9614e00fb096a2154e488ae", 10618),
}


def _read(name: str) -> list[dict[str, str]]:
    digest, count = _FILES[name]
    raw = (_DATA / name).read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError(f"Sai dấu kiểm tra danh mục địa giới {name}")
    rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))
    if len(rows) != count:
        raise ValueError(f"Sai số dòng trong {name}")
    return rows


async def stage_vn_20260920(conn: AsyncConnection[Any]) -> None:
    """COPY vào bảng tạm của giao dịch migration. Dữ liệu nguồn không được chạy dưới dạng SQL."""
    provinces, wards, changes = (_read("tinh.csv"), _read("xa.csv"), _read("xa-cu-moi.csv"))
    await conn.execute("""
        CREATE TEMP TABLE vn_units (
            code text, parent_code text, kind text, name text, name_key text, resolution text
        ) ON COMMIT DROP;
        CREATE TEMP TABLE vn_changes (
            old_code text, old_name text, old_alias text, old_district text, old_province text,
            name_key text, alias_key text, district_key text, province_key text, new_code text, scope text
        ) ON COMMIT DROP
    """)
    async with conn.cursor() as cur:
        async with cur.copy("COPY pg_temp.vn_units FROM STDIN") as copy:
            for p in provinces:
                await copy.write_row((p["ma_tinh"], None, p["loai"], p["ten_day_du"], name_key(p["ten_day_du"]), None))
            for w in wards:
                await copy.write_row((w["ma_xa"], w["ma_tinh"], w["loai"], w["ten"], name_key(w["ten"]), w["nghi_quyet"]))
        targets = {w["ma_xa"]: (w["ma_tinh"], w["ten"]) for w in wards}
        async with cur.copy("COPY pg_temp.vn_changes FROM STDIN") as copy:
            for r in changes:
                if targets.get(r["ma_xa_moi"]) != (r["ma_tinh"], r["ten_xa_moi"]):
                    raise ValueError(f"Sai đích địa giới {r['ma_xa_moi']}")
                name, alias = r["ten_xa_cu"], r["ten_danh_muc_cu"]
                district, province = r["quan_huyen_cu"], r["tinh_cu"]
                await copy.write_row((r["ma_xa_cu"] or None, name, alias or None, district or None, province or None,
                                      name_key(name) or None, name_key(alias) or None, name_key(district) or None,
                                      name_key(province) or None, r["ma_xa_moi"], r["pham_vi"]))
