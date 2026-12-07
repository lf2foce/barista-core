"""Khung giao diện riêng có hộp cát của gói (ADR 0283, api 2.3):
- ``Module.app_ui`` + ``ui.b_frame`` khai tệp HTML tĩnh của gói;
- ``GET /v1/app-frames/{module}/{key}`` trả HTML với CSP ``connect-src 'none'`` (không gọi mạng trực tiếp, không cầm phiên);
- ``POST /v1/app-bridge/{module}/queries|commands/{name}`` chặn cứng mọi thao tác nằm ngoài ``module`` sở hữu khung (403).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from barista.http_api import APP_FRAME_CSP, app
from barista.kernel import registry, ui
from tests.conftest import Who


def test_b_frame_validates_key_and_emits_expected_shape() -> None:
    blk = ui.b_frame("demo_mod.game", title="Game", height=720)
    assert blk == {
        "type": "frame",
        "app": "demo_mod.game",
        "module": "demo_mod",
        "src": "/v1/app-frames/demo_mod/game",
        "title": "Game",
        "height": 720,
    }
    with pytest.raises(ValueError):
        ui.b_frame("bad-key")


async def test_app_frame_csp_and_bridge_blocks_cross_module_calls(who: Who, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    html = tmp_path / "sample.html"
    html.write_text("<!doctype html><h1>Hello Sandbox</h1>", encoding="utf-8")
    monkeypatch.setitem(
        registry.APP_UIS,
        "flow.demo_frame",
        registry.AppUI("flow.demo_frame", "flow", "base", html, "Demo", "flow"),
    )

    gd = await who("giamdoc")
    headers = {"X-Dev-User": gd.email, "X-Tenant-Id": str(gd.tenant_id)}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # 1. Tải HTML khung: trả đúng nội dung kèm CSP connect-src 'none'
        r = await client.get("/v1/app-frames/flow/demo_frame", headers=headers)
        assert r.status_code == 200
        assert "Hello Sandbox" in r.text
        assert r.headers.get("content-security-policy") == APP_FRAME_CSP
        assert "connect-src 'none'" in (r.headers.get("content-security-policy") or "")

        # 2. Cầu nối cho phép gọi truy vấn của CHÍNH module flow
        ok_q = await client.post("/v1/app-bridge/flow/queries/flow.tasks", headers=headers, json={})
        assert ok_q.status_code == 200
        assert ok_q.json()["status"] == "ok"

        # 3. Cầu nối CHẶN CỨNG gọi truy vấn hoặc lệnh của module KHÁC (vd admin / acct / core)
        bad_q = await client.post("/v1/app-bridge/flow/queries/admin.users", headers=headers, json={})
        assert bad_q.status_code == 403

        bad_c = await client.post("/v1/app-bridge/flow/commands/admin.set_grant", headers=headers, json={})
        assert bad_c.status_code == 403

        # 4. Gọi thao tác nội bộ (internal=True) bị chặn 404
        bad_int = await client.post("/v1/app-bridge/flow/commands/flow.module_task", headers=headers, json={})
        assert bad_int.status_code == 404
