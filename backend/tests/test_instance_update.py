"""NÚT CẬP NHẬT BẢN CÀI (ADR 0278): app chỉ đọc trạng thái máy chủ ghi và ghi MỘT lá cờ xin cập nhật — không cầm quyền gì của máy chủ."""

import json
from pathlib import Path
from typing import Any

import pytest

from barista.config import settings
from barista.kernel import executor
from tests.conftest import Who

SHA = "c" * 40


def _status(folder: Path, **over: Any) -> None:
    base = {"v": 1, "checked_at": "2026-12-05T09:00:00+00:00", "channel": "stable", "button": True, "running": "a" * 40, "attention": False,
            "available": {"release": SHA, "mode": "rolling", "notes": "Sửa lỗi nhỏ", "published_at": ""}, "message": "", "last": None, "requested": None}
    (folder / "status.json").write_text(json.dumps({**base, **over}))


async def _row(p: Any) -> dict[str, Any]:
    r = await executor.query(p, "admin.instance_update", {})
    assert r.status == "ok", r.error
    return r.output["rows"][0]


async def test_admin_requests_update_and_only_a_flag_is_written(who: Who, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    admin = await who("admin")
    monkeypatch.setattr(settings, "updates_dir", "")
    assert (await _row(admin))["state"] == "managed"                                              # không có thư mục trao đổi ⇒ chỉ xem
    assert (await executor.run(admin, "admin.request_update", {})).status != "ok"
    monkeypatch.setattr(settings, "updates_dir", str(tmp_path))
    assert (await _row(admin))["state"] == "managed"                                              # máy chủ chưa ghi trạng thái
    _status(tmp_path)
    row = await _row(admin)
    assert row["state"] == "available" and row["new"].startswith(SHA[:8])
    assert (await executor.run(admin.as_agent(), "admin.request_update", {})).status != "ok"      # trợ lý không bấm thay
    assert not (tmp_path / "request.json").exists()
    r = await executor.run(admin, "admin.request_update", {})
    assert r.status == "ok", (r.status, r.error)
    flag = json.loads((tmp_path / "request.json").read_text())
    assert set(flag) == {"by", "tenant", "at", "release"} and flag["by"] and flag["release"] == SHA   # đúng bản đang hiện; không kênh, không lệnh
    assert (await _row(admin))["state"] == "requested"
    assert (await executor.run(admin, "admin.request_update", {})).status != "ok"                 # đã có yêu cầu chờ


@pytest.mark.parametrize("over, state", [({"button": False}, "managed"), ({"available": None}, "current"), ({"attention": True}, "attention")])
async def test_no_request_when_server_says_nothing_to_install(who: Who, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                              over: dict[str, Any], state: str) -> None:
    admin = await who("admin")
    monkeypatch.setattr(settings, "updates_dir", str(tmp_path))
    _status(tmp_path, **over)
    assert (await _row(admin))["state"] == state
    assert (await executor.run(admin, "admin.request_update", {})).status != "ok"
    assert not (tmp_path / "request.json").exists()


async def test_only_admins_see_or_request(who: Who, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "updates_dir", str(tmp_path))
    _status(tmp_path)
    sale = await who("sale1")
    assert (await executor.run(sale, "admin.request_update", {})).status == "denied"
    assert not (tmp_path / "request.json").exists()


async def test_maintenance_update_says_service_will_stop(who: Who, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    admin = await who("admin")
    monkeypatch.setattr(settings, "updates_dir", str(tmp_path))
    _status(tmp_path, available={"release": SHA, "mode": "maintenance", "notes": "", "published_at": ""})
    assert "gián đoạn" in (await _row(admin))["new"]
    r = await executor.run(admin, "admin.request_update", {})
    assert r.status == "ok" and "DỪNG" in r.output["summary"] and any(c["label"] == "Gián đoạn" for c in r.output["changes"])


def test_update_button_always_asks_first() -> None:
    """Đổi phiên bản cả máy chủ không được "chạm là chạy" (đã gặp 06/12: bấm đúp vào dòng là ghi yêu cầu luôn) — nút phải mang hộp nói hệ quả."""
    from barista.kernel import preview, registry

    rule = preview.action_rule(registry.OPS["admin.request_update"], set())
    assert "instant" not in rule and "MỌI người dùng" in rule["confirm"]
