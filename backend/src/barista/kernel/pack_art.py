"""Hình của gói ở màn Ứng dụng (ADR 0305): ``<package gốc của gói>/store/<khoá gói>/icon.webp`` (ô vuông bo góc nền trắng, 512px) và ảnh màn hình
``1.webp``, ``2.webp``… (chụp trên công ty mẫu). Như migration, hình đi cùng mã gói; lõi không giữ hình của gói ngoài. Chưa có icon ⇒ app vẽ biểu tượng của
phân hệ; chưa có ảnh màn hình ⇒ trang của gói không có mục đó."""

import hashlib
from functools import lru_cache

from barista.kernel import loader
from barista.kernel.home import MESSAGES
from barista.kernel.screens import WORKSPACES

SHOTS = ("1", "2", "3", "4")


@lru_cache(maxsize=512)
def content(pack: str, name: str) -> bytes | None:
    entry = next((e for e in loader.LOADED if e.key == pack), None)
    if entry is None or name not in ("icon", MESSAGES, *SHOTS, *WORKSPACES):
        return None
    path = entry.root / "store" / pack / f"{name}.webp"
    return path.read_bytes() if path.is_file() else None


def image(pack: str, name: str = "icon") -> dict[str, str]:
    """``{"image": đường ảnh}`` để ghép vào ô ``ui.b_tiles``; mã nội dung nằm trong đường ⇒ trình duyệt giữ được lâu, đổi ảnh là đổi đường."""
    data = content(pack, name)
    return {"image": f"/v1/pack-art/{pack}/{name}?v={hashlib.sha256(data).hexdigest()[:12]}"} if data else {}


def workspace(key: str) -> dict[str, str]:
    """Hình của một phân hệ: hình riêng (``store/<gói>/<khoá phân hệ>.webp``, cho phân hệ của lõi vốn không phải một ứng dụng), không thì icon của gói."""
    pack = WORKSPACES[key].pack
    return image(pack, key) or (image(pack) if pack != "base" else {})


def shots(pack: str) -> list[dict[str, str]]:
    return [i for n in SHOTS if (i := image(pack, n))]
