"""Cập nhật BẢN CÀI từ trong app (ADR 0278). Lõi không cầm quyền gì của máy chủ: chỉ ĐỌC ``status.json`` do máy chủ ghi và GHI ``request.json`` — một lá
cờ "người có quyền đồng ý cài ngay ĐÚNG bản này" (mã bản và cách cài họ vừa xem; không kênh, không nguồn, không lệnh — máy chủ chỉ dùng mã để TỪ CHỐI khi kênh
đã sang bản khác, và bỏ yêu cầu quá 30 phút). Bộ hẹn giờ trên máy chủ (``deploy.py pull --apply``) đọc cờ,
tự kiểm chữ ký / số thứ tự như mọi lượt, rồi xoá cờ. Thư mục trao đổi: ``settings.updates_dir`` (rỗng = bản cài không có nút)."""

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

from barista.config import settings

LIMIT = 64 * 1024


def _folder() -> Path | None:
    return Path(settings.updates_dir) if settings.updates_dir else None


def status() -> dict[str, Any] | None:
    """Trạng thái máy chủ ghi gần nhất; None khi bản cài không có thư mục trao đổi, chưa có lượt kiểm nào, hoặc tệp không đọc được."""
    folder = _folder()
    if folder is None:
        return None
    try:
        raw = (folder / "status.json").read_bytes()[:LIMIT + 1]
        data = json.loads(raw) if len(raw) <= LIMIT else None
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("v") == 1 else None


def pending() -> bool:
    folder = _folder()
    return folder is not None and (folder / "request.json").is_file()


def request(by: str, tenant: str, at: datetime, release: str, mode: str) -> None:
    """Ghi cờ xin cập nhật lên đúng bản ``release`` (ghi đè cờ cũ — bấm hai lần vẫn là một yêu cầu). Chỉ năm trường chữ; máy chủ không đọc gì khác."""
    folder = _folder()
    if folder is None:
        raise RuntimeError("bản cài không có thư mục trao đổi cập nhật")
    tmp = folder / f".request.{os.getpid()}.tmp"
    tmp.write_text(json.dumps({"by": by[:200], "tenant": tenant[:200], "at": at.isoformat(timespec="seconds"), "release": release, "mode": mode}, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, folder / "request.json")
