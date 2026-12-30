"""PHẦN MẶC ĐỊNH CỦA GÓI Ở TỪNG CÔNG TY SAU MỘT LẦN NÂNG CẤP (ADR 0304, runbook 11). Bản mới có thể thêm vai, quyền, luật duyệt, mẫu quy trình… cho gói công ty
đang dùng; ba mức (``presets.tier``): hệ thống tự bổ sung · quản trị duyệt · chủ tài khoản quyết.

  uv run python -m barista.defaults_report                    # CHỈ ĐỌC: mọi công ty, in báo cáo (cùng truy vấn màn Quản trị › Phần mặc định chưa cài)
  uv run python -m barista.defaults_report --tenant "Sàn mẫu" # một công ty
  uv run python -m barista.defaults_report --json             # in JSON (máy đọc)
  uv run python -m barista.defaults_report --fill             # bước cuối của phát hành: tự bổ sung phần vô hại, báo người phải quyết, rồi in báo cáo

``deploy/ops/deploy.py`` chạy ``--fill`` từ ẢNH MỚI sau khi bản mới đã khoẻ. Phần còn lại do người của công ty bấm trên màn, hoặc nhà vận hành
(``python -m barista.operator --tenant <id> install-defaults``)."""

import argparse
import asyncio
import json
import sys
from typing import Any

import barista.modules  # noqa: F401 — nạp mọi module + gói đã cài để registry đủ (như seed)
from barista.config import settings
from barista.db import db
from barista.kernel import executor
from barista.kernel.principal import system_principal

LABEL = {"auto": "hệ thống tự bổ sung", "missing": "chờ quản trị duyệt", "held": "chờ chủ tài khoản", "changed": "công ty đổi khác"}
SHOW = 40   # mỗi loại in tối đa ngần ấy dòng / công ty (JSON in đủ)


async def _companies(tenant: str) -> list[dict[str, Any]]:
    async with db.owner_tx() as c:
        cur = await c.execute("SELECT id, name FROM core.tenants WHERE %s = '' OR id::text = %s OR name ILIKE %s ORDER BY created_at",
                              (tenant, tenant, f"%{tenant}%"))
        return await cur.fetchall()


async def collect(tenant: str = "") -> list[dict[str, Any]]:
    out = []
    for t in await _companies(tenant):
        r = await executor.query(system_principal(t["id"]), "admin.defaults_drift", {}, quiet=True)
        if r.status != "ok":
            out.append({"tenant": t["name"], "id": str(t["id"]), "error": f"{r.status}: {r.error}", "rows": []})
            continue
        rows = [{k: row[k] for k in ("kind", "key", "item", "pack", "status", "detail", "waiting")} for row in r.output["rows"]]
        out.append({"tenant": t["name"], "id": str(t["id"]), "rows": rows})
    return out


async def fill(tenant: str = "") -> list[str]:
    """``admin.fill_defaults`` cho từng công ty; một công ty lỗi không chặn công ty khác. Trả dòng để in."""
    lines = []
    for t in await _companies(tenant):
        r = await executor.run(system_principal(t["id"]), "admin.fill_defaults", {})
        lines.append(f"{t['name']}: " + ((r.output["summary"] or "không có gì để bổ sung") if r.status == "ok" else f"KHÔNG BỔ SUNG ĐƯỢC — {r.status}: {r.error}"))
    return lines


def waiting(companies: list[dict[str, Any]]) -> int:
    return sum(1 for c in companies for r in c["rows"] if r["waiting"])


def render(companies: list[dict[str, Any]]) -> str:
    lines = []
    for c in companies:
        if c.get("error"):
            lines.append(f"{c['tenant']}: KHÔNG KIỂM ĐƯỢC — {c['error']}")
            continue
        if not c["rows"]:
            lines.append(f"{c['tenant']}: khớp mặc định của các gói đang bật")
            continue
        by = {s: [r for r in c["rows"] if r["status"] == s] for s in LABEL}
        lines.append(f"{c['tenant']}: {', '.join(f'{len(v)} {LABEL[s]}' for s, v in by.items() if v)}")
        for s, rows in by.items():
            for r in rows[:SHOW]:
                lines.append(f"  {'!' if r['waiting'] else ' '} [{LABEL[s]}] {r['kind']} {r['key']} ({r['pack']})" + (f" — {r['detail']}" if r["detail"] else ""))
            if len(rows) > SHOW:
                lines.append(f"    … và {len(rows) - SHOW} mục {LABEL[s]} nữa (--json để xem đủ)")
    n = waiting(companies)
    lines.append(f"Chờ người của công ty quyết (dấu !): {n} — Quản trị › Phần mặc định chưa cài" if n else "Không có mục nào chờ duyệt")
    return "\n".join(lines)


async def amain(a: argparse.Namespace) -> int:
    await db.open(settings.database_url, settings.owner_database_url)
    try:
        filled = await fill(a.tenant) if a.fill else []
        companies = await collect(a.tenant)
    finally:
        await db.close()
    print(json.dumps(companies, ensure_ascii=False, indent=1) if a.json else "\n".join([*filled, render(companies)]), flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m barista.defaults_report", description="Phần mặc định của gói ở từng công ty sau nâng cấp")
    ap.add_argument("--tenant", default="", help="tên (một phần) hoặc id công ty; trống = mọi công ty")
    ap.add_argument("--fill", action="store_true", help="tự bổ sung phần vô hại và báo người phải quyết phần còn lại (bước cuối của phát hành)")
    ap.add_argument("--json", action="store_true", help="in JSON")
    return asyncio.run(amain(ap.parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main())
