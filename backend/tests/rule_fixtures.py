"""Dữ liệu thử xác minh luật, dùng chung cho các sổ và báo cáo liên quan."""

import json
import shutil
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest
import pytest_asyncio

from barista.kernel import regulations
from tests.conftest import Who, ok

SHIPPED = regulations.ROOT


@pytest.fixture
def all_verified(tmp_path: Path) -> Iterator[None]:
    root = tmp_path / "regulations"
    shutil.copytree(regulations.ROOT, root)
    shipped = regulations.ROOT
    for f in (root / "vn-payroll").glob("*.json"):
        d = json.loads(f.read_text(encoding="utf-8"))
        for p in d["params"].values():
            p |= {"status": "verified", "verified_by": "Kế toán thử (test), 10/11/2026"}
        f.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    regulations.reload(root)
    yield
    regulations.reload(shipped)


@pytest.fixture
def verified_law(tmp_path: Path) -> Iterator[None]:
    """Bản sao bộ quy định đang phát hành, riêng vn-vat ghi "đã xác minh" (như sau khi kế toán soát — runbook 13) ⇒ lần ghi thật chạy được."""
    root = tmp_path / "regulations"
    shutil.copytree(SHIPPED, root)
    f = root / "vn-vat" / "2025-07-01.json"
    raw = json.loads(f.read_text(encoding="utf-8"))
    raw["status"], raw["verified_by"] = "verified", "Kế toán thử — 11/11/2026"
    for p in raw["params"].values():
        p["status"], p["verified_by"] = "verified", "Kế toán thử — 11/11/2026"
    f.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    regulations.reload(root)
    yield
    regulations.reload(SHIPPED)


@pytest_asyncio.fixture
async def vat_on(who: Who) -> AsyncIterator[None]:
    admin = await who("admin")
    await ok(admin, "admin.set_setting", key="acct.vat_enabled", enabled=True)
    yield
    await ok(admin, "admin.set_setting", key="acct.vat_enabled", enabled=False)
