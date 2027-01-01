"""NÚT CẬP NHẬT BẢN CÀI (ADR 0278): app chỉ đọc trạng thái máy chủ ghi và ghi MỘT lá cờ xin cập nhật — không cầm quyền gì của máy chủ."""

import json
from pathlib import Path
from typing import Any

import pytest

from barista.config import settings
from barista.kernel import executor, loader, registry
from barista.retired_screens import off_menu
from tests.conftest import Who

SHA = "c" * 40 + "-p" + "1" * 12   # mã bản: commit lõi + dấu phiên bản các gói
TARGET = {"release": SHA, "mode": "rolling"}


def _status(folder: Path, **over: Any) -> None:
    base = {"v": 1, "checked_at": "2026-12-05T09:00:00+00:00", "channel": "stable", "button": True, "running": "a" * 40, "attention": False,
            "available": {"release": SHA, "version": "99.0.0", "packs": {"finance": "v9.1.0", "crm": "v1.0.0"}, "mode": "rolling", "notes": "Sửa lỗi nhỏ", "published_at": ""}, "message": "", "last": None, "requested": None}
    (folder / "status.json").write_text(json.dumps({**base, **over}))


async def _page(p: Any) -> tuple[str, dict[str, Any]]:
    """Tiêu đề khối trạng thái + cả trang."""
    r = await executor.query(p, "admin.instance_update", {})
    assert r.status == "ok", r.error
    return r.output["header"][0]["title"], r.output


@pytest.fixture(autouse=True)
def _installed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Hai gói "ngoài lõi" đang cài ở 1.0.0 (lõi chạy một mình khi test ⇒ mượn tên gói có sẵn) + một gói công ty này chưa bật."""
    monkeypatch.setattr(loader, "outside_versions", lambda: {"crm": "1.0.0", "finance": "9.0.0", "goi_khac": "1.0.0"})


async def test_admin_requests_update_and_only_a_flag_is_written(who: Who, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    admin = await who("admin")
    monkeypatch.setattr(settings, "updates_dir", "")
    assert (await _page(admin))[0] == "Nhà vận hành cập nhật"                                     # không có thư mục trao đổi ⇒ chỉ xem
    assert (await executor.run(admin, "admin.request_update", TARGET)).status != "ok"
    monkeypatch.setattr(settings, "updates_dir", str(tmp_path))
    assert (await _page(admin))[0] == "Nhà vận hành cập nhật"                                     # máy chủ chưa ghi trạng thái
    _status(tmp_path)
    title, page = await _page(admin)
    rows = {r["id"]: r for r in page["rows"]}
    assert title == "Có bản mới cho 2 phần" and page["header"][0]["actions"][0]["command"] == "admin.request_update"   # một nút cho cả bộ
    assert rows["barista"]["new"] == "99.0.0" and (rows["finance"]["current"], rows["finance"]["new"]) == ("9.0.0", "9.1.0") and rows["crm"]["new"] == ""
    assert "goi_khac" not in rows and page["rows"][-1]["id"] == "crm"                              # gói công ty chưa bật: không hiện; phần có bản mới lên trước
    assert (await executor.run(admin.as_agent(), "admin.request_update", TARGET)).status != "ok"      # trợ lý không bấm thay
    assert not (tmp_path / "request.json").exists()
    r = await executor.run(admin, "admin.request_update", page["header"][0]["actions"][0]["preset"])
    assert r.status == "ok", (r.status, r.error)
    flag = json.loads((tmp_path / "request.json").read_text())
    assert set(flag) == {"by", "tenant", "at", "release", "mode"} and flag["by"] and flag["release"] == SHA and flag["mode"] == "rolling"   # đúng bản đang hiện; không kênh, không lệnh
    assert {c["label"]: c["after"] for c in r.output["changes"]} == {"Barista": "99.0.0", registry.pack_title("finance"): "9.1.0"}
    assert (await _page(admin))[0] == "Đã yêu cầu cập nhật"
    assert (await executor.run(admin, "admin.request_update", TARGET)).status != "ok"                 # đã có yêu cầu chờ


@pytest.mark.parametrize("over, title", [({"button": False}, "Nhà vận hành cập nhật"), ({"available": None, "current": True}, "Đang dùng bản mới nhất"),
                                         ({"available": None}, "Chưa xác nhận được phiên bản mới nhất"),
                                         ({"available": None, "deferred": "held"}, "Đang giữ phiên bản hiện tại"),
                                         ({"available": None, "deferred": "skipped"}, "Đã bỏ qua bản cập nhật"),
                                         ({"attention": True}, "Cần người vận hành xem")])
async def test_no_request_when_server_says_nothing_to_install(who: Who, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                              over: dict[str, Any], title: str) -> None:
    admin = await who("admin")
    monkeypatch.setattr(settings, "updates_dir", str(tmp_path))
    _status(tmp_path, **over)
    got, page = await _page(admin)
    assert got == title and not page["header"][0]["actions"]
    assert (await executor.run(admin, "admin.request_update", TARGET)).status != "ok"
    assert not (tmp_path / "request.json").exists()


@pytest.mark.parametrize("change", [{"release": "f" * 40}, {"mode": "maintenance"}])
async def test_confirmation_is_bound_to_the_displayed_offer(who: Who, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: dict[str, str]) -> None:
    admin = await who("admin")
    monkeypatch.setattr(settings, "updates_dir", str(tmp_path))
    _status(tmp_path, window="02:00-04:00")
    _, page = await _page(admin)
    head, defaults = page["header"]
    assert "02:00-04:00" in head["text"] and defaults["items"][0]["open"]["query"] == "admin.defaults_drift"
    action = head["actions"][0]
    assert action["preset"] == TARGET and "99.0.0" in action["confirm"]
    assert (await executor.run(admin, action["command"], {})).status != "ok"
    _status(tmp_path, available={**TARGET, **change})
    r = await executor.run(admin, action["command"], action["preset"])
    assert r.status != "ok" and "đã thay đổi" in str(r.error)
    assert not (tmp_path / "request.json").exists()


async def test_only_admins_see_or_request(who: Who, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "updates_dir", str(tmp_path))
    _status(tmp_path)
    sale = await who("sale1")
    assert (await executor.run(sale, "admin.request_update", TARGET)).status == "denied"
    assert not (tmp_path / "request.json").exists()


async def test_maintenance_update_says_service_will_stop(who: Who, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    admin = await who("admin")
    monkeypatch.setattr(settings, "updates_dir", str(tmp_path))
    _status(tmp_path, available={"release": SHA, "version": "99.0.0", "packs": {}, "mode": "maintenance", "notes": "", "published_at": ""})
    _, page = await _page(admin)
    assert "dừng vài phút" in page["header"][0]["text"]
    assert "dừng vài phút" in page["header"][0]["actions"][0]["confirm"]
    r = await executor.run(admin, "admin.request_update", page["header"][0]["actions"][0]["preset"])
    assert r.status == "ok" and "DỪNG" in r.output["summary"] and any(c["label"] == "Gián đoạn" for c in r.output["changes"])


def test_update_button_always_asks_first() -> None:
    """Đổi phiên bản cả máy chủ không được "chạm là chạy" (đã gặp 06/12: bấm đúp vào dòng là ghi yêu cầu luôn) — nút phải mang hộp nói hệ quả."""
    from barista.kernel import preview, registry

    rule = preview.action_rule(registry.OPS["admin.request_update"], set())
    assert "instant" not in rule and "MỌI người dùng" in rule["confirm"]


def test_the_screen_is_on_the_menu_only_where_the_app_can_update(monkeypatch: pytest.MonkeyPatch) -> None:
    """Cloud chung không nối đường cập nhật: khách không thấy một màn họ không bấm được gì (ADR 0304)."""
    monkeypatch.setattr(settings, "retire_screens", True)
    for folder, hidden in (("", True), ("/updates", False)):
        monkeypatch.setattr(settings, "updates_dir", folder)
        assert ("admin.instance_update" in off_menu()) is hidden
