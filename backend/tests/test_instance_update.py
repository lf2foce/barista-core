"""NÚT CẬP NHẬT BẢN CÀI (ADR 0278): app chỉ đọc trạng thái máy chủ ghi và ghi MỘT lá cờ xin cập nhật — không cầm quyền gì của máy chủ."""

import json
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from barista.config import settings
from barista.kernel import clock, executor, loader, registry
from barista.retired_screens import off_menu
from tests.conftest import Who

SHA = "c" * 40 + "-p" + "1" * 12   # mã bản: commit lõi + dấu phiên bản các gói
TARGET = {"release": SHA, "mode": "rolling"}
MANAGED = "Nhà vận hành cập nhật Barista và các ứng dụng."


def _status(folder: Path, **over: Any) -> None:
    base = {"v": 1, "checked_at": clock.now().isoformat(), "channel": "stable", "button": True, "running": "a" * 40, "attention": False,
            "available": {"release": SHA, "version": "99.0.0", "packs": {"finance": "v9.1.0", "crm": "v1.0.0"}, "mode": "rolling", "notes": "Sửa lỗi nhỏ", "published_at": ""}, "message": "", "last": None, "requested": None}
    (folder / "status.json").write_text(json.dumps({**base, **over}))


async def _page(p: Any) -> tuple[str, dict[str, Any]]:
    """Câu trạng thái cạnh icon Barista + cả trang."""
    r = await executor.query(p, "admin.instance_update", {})
    assert r.status == "ok", r.error
    return r.output["blocks"][0]["items"][0]["subtitle"], r.output


def _rows(page: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {t["pack"]: t for b in page["blocks"] if b["type"] == "tiles" for t in b["items"] if "pack" in t}


def _callouts(page: dict[str, Any]) -> str:
    return " ".join(f"{b['title']} {b['text']}" for b in page["blocks"] if b["type"] == "callout")


@pytest.fixture(autouse=True)
def _installed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Hai gói "ngoài lõi" đang cài ở 1.0.0 (lõi chạy một mình khi test ⇒ mượn tên gói có sẵn) + một gói công ty này chưa bật."""
    monkeypatch.setattr(loader, "outside_versions", lambda: {"crm": "1.0.0", "finance": "9.0.0", "goi_khac": "1.0.0"})


async def test_admin_requests_update_and_only_a_flag_is_written(who: Who, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    admin = await who("admin")
    monkeypatch.setattr(settings, "updates_dir", "")
    assert (await _page(admin))[0] == MANAGED                                     # không có thư mục trao đổi ⇒ chỉ xem
    assert (await executor.run(admin, "admin.request_update", TARGET)).status != "ok"
    monkeypatch.setattr(settings, "updates_dir", str(tmp_path))
    assert (await _page(admin))[0] == MANAGED                                     # máy chủ chưa ghi trạng thái
    _status(tmp_path)
    title, page = await _page(admin)
    rows = _rows(page)
    assert title.startswith("Có bản mới. Không cần dừng") and [a["command"] for a in page["actions"]] == ["admin.request_update"]   # một nút cho cả bộ
    assert page["blocks"][0]["items"][0]["title"] == "Barista 99.0.0" and page["blocks"][1]["markdown"] == "Sửa lỗi nhỏ"
    assert rows["finance"]["subtitle"] == "9.0.0 → 9.1.0" and rows["finance"]["dot"] and "dot" not in rows["crm"]
    assert list(rows) == ["finance", "crm"]                                                       # phần có bản mới lên trước; gói công ty chưa bật: không hiện
    hub = await executor.query(admin, "core.plugin_apps", {})
    assert {t["pack"] for t in hub.output["blocks"][0]["items"] if t.get("dot")} == {"finance"}    # chấm đỏ ở lưới ứng dụng theo đúng màn này
    assert (await executor.run(admin.as_agent(), "admin.request_update", TARGET)).status != "ok"      # trợ lý không bấm thay
    assert not (tmp_path / "request.json").exists()
    r = await executor.run(admin, "admin.request_update", page["actions"][0]["preset"])
    assert r.status == "ok", (r.status, r.error)
    flag = json.loads((tmp_path / "request.json").read_text())
    assert set(flag) == {"by", "tenant", "at", "release", "mode"} and flag["by"] and flag["release"] == SHA and flag["mode"] == "rolling"   # đúng bản đang hiện; không kênh, không lệnh
    assert {c["label"]: c["after"] for c in r.output["changes"]} == {"Barista": "99.0.0", registry.pack_title("finance"): "9.1.0"}
    title, page = await _page(admin)
    assert title.startswith("Đang chờ máy chủ") and not page["actions"] and page["refresh_s"]
    assert (await executor.run(admin, "admin.request_update", TARGET)).status != "ok"                 # đã có yêu cầu chờ


@pytest.mark.parametrize("over, title", [({"button": False}, MANAGED), ({"available": None, "current": True}, "Đang dùng bản mới nhất."),
                                         ({"available": None}, "Chưa xác nhận được phiên bản mới nhất."),
                                         ({"available": None, "deferred": "held"}, "Máy chủ đang giữ phiên bản này, tạm dừng nhận bản mới."),
                                         ({"available": None, "deferred": "skipped"}, "Bản mới cài chưa được nên đã bỏ qua. Mọi người vẫn dùng bản cũ bình thường, máy chủ chờ bản tiếp theo."),
                                         ({"installing": True}, "Đang cài. Mọi người cứ làm việc bình thường."),
                                         ({"available": None, "attention": True}, "Cần người vận hành xem.")])
async def test_no_request_when_server_says_nothing_to_install(who: Who, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                              over: dict[str, Any], title: str) -> None:
    admin = await who("admin")
    monkeypatch.setattr(settings, "updates_dir", str(tmp_path))
    _status(tmp_path, **over)
    got, page = await _page(admin)
    assert got == title and not page["actions"]
    assert (await executor.run(admin, "admin.request_update", TARGET)).status != "ok"
    assert not (tmp_path / "request.json").exists()


@pytest.mark.parametrize("change", [{"release": "f" * 40}, {"mode": "maintenance"}])
async def test_confirmation_is_bound_to_the_displayed_offer(who: Who, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: dict[str, str]) -> None:
    admin = await who("admin")
    monkeypatch.setattr(settings, "updates_dir", str(tmp_path))
    _status(tmp_path, window="02:00-04:00")
    title, page = await _page(admin)
    assert "02:00-04:00" in title
    action = page["actions"][0]
    assert action["preset"] == TARGET and "99.0.0" in action["confirm"]
    assert (await executor.run(admin, action["command"], {})).status != "ok"
    _status(tmp_path, available={**TARGET, **change})
    r = await executor.run(admin, action["command"], action["preset"])
    assert r.status != "ok" and "đã thay đổi" in str(r.error)
    assert not (tmp_path / "request.json").exists()


async def test_a_failed_install_stays_on_the_screen_until_it_works(who: Who, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Lượt kiểm sau đó vài phút ghi trạng thái mới, lời báo hỏng không được mất theo (đã gặp ở bản cài thử 02/01/2027)."""
    admin = await who("admin")
    monkeypatch.setattr(settings, "updates_dir", str(tmp_path))
    last = {"at": "2026-12-05T08:30:00+00:00", "release": SHA, "ok": False, "error": "Swarm từ chối"}
    for over in ({"attention": True}, {}):                                                            # ngay lúc hỏng, rồi lượt kiểm kế tiếp
        _status(tmp_path, last=last, **over)
        _, page = await _page(admin)
        assert "chưa thành công" in _callouts(page) and "Swarm" not in _callouts(page) and page["actions"][0]["title"] == "Thử lại"
    _status(tmp_path, last={**last, "release": "d" * 40})                                             # hỏng ở bản khác, nay đã có bản vá
    _, page = await _page(admin)
    assert "chưa thành công" not in _callouts(page) and page["actions"][0]["title"] == "Cập nhật ngay"


async def test_a_server_that_stopped_checking_is_called_out(who: Who, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    admin = await who("admin")
    monkeypatch.setattr(settings, "updates_dir", str(tmp_path))
    for age, said in ((timedelta(minutes=5), False), (timedelta(days=2), True)):
        _status(tmp_path, available=None, current=True, checked_at=(clock.now() - age).isoformat())
        _, page = await _page(admin)
        assert ("chưa kiểm bản mới" in _callouts(page)) is said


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
    title, page = await _page(admin)
    assert "dừng vài phút" in title and "dừng vài phút" in page["actions"][0]["confirm"]
    r = await executor.run(admin, "admin.request_update", page["actions"][0]["preset"])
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
