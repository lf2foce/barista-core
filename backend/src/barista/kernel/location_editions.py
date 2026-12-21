"""Nối một đợt địa giới trong giao dịch migration của lõi. Không có lệnh ghi dành cho ứng dụng."""

import hashlib
from collections.abc import Awaitable, Callable
from datetime import date
from pathlib import Path
from typing import Any, Literal

from psycopg import AsyncConnection
from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, Field, model_validator

from barista.kernel.location_names import name_key


class Unit(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    code: str = Field(pattern=r"^(?:[0-9]{2}|[0-9]{5})$")
    name: str = Field(min_length=1, max_length=160)
    kind: Literal["Tỉnh", "Thành phố", "Xã", "Phường", "Đặc khu"]
    parent_code: str | None = Field(None, pattern=r"^[0-9]{2}$")
    resolution: str = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def valid_unit(self) -> Unit:
        province = self.kind in ("Tỉnh", "Thành phố")
        if province != (self.parent_code is None) or province != (len(self.code) == 2):
            raise ValueError(f"Sai cấp địa giới {self.code}")
        if not self.name.startswith(self.kind + " ") or not name_key(self.name):
            raise ValueError(f"Thiếu tên đầy đủ cho {self.code}")
        return self


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid")
    old_code: str
    targets: list[str] = Field(min_length=1)
    partial: bool = False  # một đích nhưng chưa đủ bằng chứng chuyển toàn bộ


class Edition(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    previous_date: date
    as_of: date
    source: str = Field(min_length=1, max_length=1000)
    units: list[Unit]
    changes: list[Change] = Field(min_length=1)

    def expand(self, previous: dict[str, dict[str, Any]]) -> tuple[dict[str, dict[str, Any]], dict[str, Change]]:
        """Chỉ khai phần đổi. Mã cũ bị rút trừ khi khai lại hoặc tiếp tục là đích của chính nó."""
        if self.previous_date >= self.as_of:
            raise ValueError("Ngày mới phải sau mốc trước")
        changes = {c.old_code: c for c in self.changes}
        updates = {u.code: u.model_dump() for u in self.units}
        if len(changes) != len(self.changes) or len(updates) != len(self.units):
            raise ValueError("Trùng mã nguồn hoặc đơn vị mới")
        if changes.keys() - previous.keys():
            raise ValueError("Mã nguồn không có trong bản trước")
        if (updates.keys() & previous.keys()) - changes.keys():
            raise ValueError("Phải khai hướng chuyển của từng mã bị sửa hoặc dùng lại")
        current = {k: u for k, u in previous.items() if k not in changes or k in changes[k].targets}
        current.update(updates)
        for code, unit in current.items():
            if unit["parent_code"] and unit["parent_code"] not in current:
                raise ValueError(f"Đơn vị {code} không còn tỉnh cha")
            parent = unit["parent_code"]
            if code not in updates and parent in changes and changes[parent].targets != [parent]:
                raise ValueError(f"Cần xác nhận lại tỉnh cha của {code} sau khi chia hoặc dùng lại mã")
        for code, c in changes.items():
            if len(set(c.targets)) != len(c.targets) or any(k not in current or len(k) != len(code) for k in c.targets):
                raise ValueError(f"Đích thiếu, trùng hoặc sai cấp cho {code}")
        return current, changes


async def append_edition(conn: AsyncConnection[Any], raw: bytes, sha256: str) -> None:
    """Bước dữ liệu của một migration mới. Kiểm file trước khi ghi, khoá và công bố nguyên đợt."""
    if hashlib.sha256(raw).hexdigest() != sha256:
        raise ValueError("Sai dấu kiểm tra đợt địa giới")
    edition = Edition.model_validate_json(raw)
    async with conn.transaction(), conn.cursor(row_factory=dict_row) as cur:
        await cur.execute("LOCK TABLE core.location_editions IN SHARE ROW EXCLUSIVE MODE")
        await cur.execute("SELECT as_of, digest FROM core.location_editions WHERE country='VN' ORDER BY as_of DESC LIMIT 1")
        last = await cur.fetchone()
        if last and last["as_of"] == edition.as_of and last["digest"] == sha256:
            return
        if not last or last["as_of"] != edition.previous_date:
            raise ValueError("Mốc gốc không khớp danh mục mới nhất")
        await cur.execute("""SELECT code, parent_code, kind, name, resolution FROM core.locations
                             WHERE country='VN' AND as_of=%s""", (edition.previous_date,))
        old = {r["code"]: r for r in await cur.fetchall()}
        current, changes = edition.expand(old)
        await cur.execute("""INSERT INTO core.location_editions (country, as_of, previous_date, source, digest)
                             VALUES ('VN', %s, %s, %s, %s)""", (edition.as_of, edition.previous_date, edition.source, sha256))
        # Ghi cha trước con. RLS vẫn bật nên dùng INSERT qua giao thức pipeline của psycopg.
        await cur.executemany("""INSERT INTO core.locations (country, as_of, code, parent_code, kind, name, name_key, resolution)
                                 VALUES ('VN', %s, %s, %s, %s, %s, %s, %s)""",
                              [(edition.as_of, u["code"], u["parent_code"], u["kind"], u["name"], name_key(u["name"]), u["resolution"])
                               for u in sorted(current.values(), key=lambda v: len(v["code"]))])
        # Mỗi mã có cạnh đi tiếp. Giữ cả đổi cùng mã và tách rồi nhập lại.
        edges = []
        for code, u in old.items():
            change = changes.get(code)
            targets = change.targets if change else [code]
            partial = len(targets) > 1 or (change and change.partial)
            for target in targets:
                edges.append((edition.previous_date, edition.as_of, code, u["name"], target, "một phần" if partial else "toàn bộ"))
        await cur.executemany("""INSERT INTO core.location_changes
            (country, previous_date, as_of, old_code, old_name, new_code, scope)
            VALUES ('VN', %s, %s, %s, %s, %s, %s)""", edges)


def prepare(data: Path, migrations: Path, raw: bytes, number: int | None = None) -> dict[str, int]:
    """Kiểm ngoại tuyến từ bản gốc qua từng mốc. Chỉ ghi tệp mới khi có số migration."""
    from barista.kernel.location_seed import _read

    base = date(2026, 9, 20)
    units: dict[str, dict[str, Any]] = {r["ma_tinh"]: {"parent_code": None} for r in _read("tinh.csv")}
    units.update({r["ma_xa"]: {"parent_code": r["ma_tinh"]} for r in _read("xa.csv")})
    for path in sorted(data.glob("vn-????????.json")):
        old = Edition.model_validate_json(path.read_bytes())
        if old.previous_date != base:
            raise ValueError(f"Đứt chuỗi dữ liệu ở {path.name}")
        units, _ = old.expand(units)
        base = old.as_of
    edition = Edition.model_validate_json(raw)
    if edition.previous_date != base:
        raise ValueError(f"Cần dùng mốc gốc {base}")
    updated, changes = edition.expand(units)
    if number is not None:
        if not 16 <= number <= 999 or any(migrations.glob(f"{number:03d}_*.sql")):
            raise ValueError("Số migration không hợp lệ hoặc đã dùng")
        digest = hashlib.sha256(raw).hexdigest()
        day = edition.as_of.strftime("%Y%m%d")
        script = migrations / f"{number:03d}_location_vn_{day}.sql"
        payload = data / f"vn-{day}.json"
        sql = f"""-- module: core
-- location-sha256: {digest}
DO $$ BEGIN
    IF NOT EXISTS (SELECT FROM core.location_editions
                   WHERE country = 'VN' AND as_of = DATE '{edition.as_of}' AND digest = '{digest}') THEN
        RAISE EXCEPTION 'Missing location edition {day}';
    END IF;
END $$;
"""
        with payload.open("xb") as f:
            f.write(raw)
        try:
            with script.open("x", encoding="utf-8") as out:
                out.write(sql)
        except Exception:
            payload.unlink()
            raise
    return {"units": len(updated), "changes": len(changes), "splits": sum(len(c.targets) > 1 for c in changes.values())}


def migration_steps(data: Path, migrations: Path) -> dict[str, Callable[[AsyncConnection[Any]], Awaitable[None]]]:
    """Tệp SQL ghim dấu dữ liệu. Đổi JSON hoặc bỏ bước nạp đều làm giao dịch dừng."""
    def step(script: Path, day: str) -> Callable[[AsyncConnection[Any]], Awaitable[None]]:
        digest = script.read_text(encoding="utf-8").splitlines()[1].removeprefix("-- location-sha256: ")

        async def load(conn: AsyncConnection[Any]) -> None:
            await append_edition(conn, (data / f"vn-{day}.json").read_bytes(), digest)
        return load

    return {f"base/{p.name}": step(p, p.stem[-8:]) for p in migrations.glob("???_location_vn_????????.sql")}
