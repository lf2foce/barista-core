"""Trang tài liệu ⇒ ẢNH: màn xem của app và link gửi người ngoài cùng hiện ảnh từng trang, nên điện thoại nào cũng xem được và người chỉ được xem thì không cầm tệp nào.

Tệp là thứ không tin được (người dùng tải lên) ⇒ đọc trong TIẾN TRÌNH RIÊNG có hạn giờ, như ``docread.apart``: tệp làm hỏng bộ đọc thì chỉ hỏng lượt đó."""

import asyncio
import io
import json
import os
import sys
from dataclasses import dataclass

WIDTH = 1500          # đủ nét trên điện thoại 3x và khi phóng to trên máy tính
MAX_PAGES = 400
LIMIT_S = 60.0
_slots = asyncio.Semaphore(2)


class Unreadable(Exception):
    """Tệp hỏng, có mật khẩu, hoặc quá lâu."""


@dataclass(frozen=True)
class Shots:
    count: int                          # số trang của cả tài liệu
    size: tuple[int, int]               # cỡ trang đầu (ngang, dọc) — chỗ trống đúng tỉ lệ trong lúc chờ ảnh
    pages: dict[int, bytes]             # trang (từ 1) ⇒ ảnh WebP


async def shoot(data: bytes, content_type: str, pages: list[int], *, width: int = WIDTH) -> Shots:
    ask = json.dumps({"image": content_type.startswith("image/"), "pages": pages, "width": width}).encode()
    async with _slots:
        child = await asyncio.create_subprocess_exec(sys.executable, "-I", "-c", "from barista.pageshot import child; child()", stdin=asyncio.subprocess.PIPE,
                                                     stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        try:
            async with asyncio.timeout(LIMIT_S):
                said, _ = await child.communicate(ask + b"\n" + data)
        except TimeoutError:
            raise Unreadable("Tài liệu quá nặng nên chưa dựng được trang xem") from None
        finally:
            if child.returncode is None:
                child.kill()
                await child.wait()
    if child.returncode:
        raise Unreadable("Không mở được tài liệu này (tệp hỏng hoặc có mật khẩu)")
    head, _, body = said.partition(b"\n")
    got, at, out = json.loads(head), 0, {}
    for n, size in got["pages"]:
        out[n], at = body[at:at + size], at + size
    return Shots(got["count"], (got["w"], got["h"]), out)


def child() -> None:
    """Phía tiến trình con: dòng đầu là câu hỏi (JSON), phần còn lại là tệp; trả một dòng JSON rồi thân các ảnh nối nhau."""
    from PIL import Image

    os.nice(5)
    Image.MAX_IMAGE_PIXELS = 80_000_000
    raw, _, data = sys.stdin.buffer.read().partition(b"\n")
    ask = json.loads(raw)
    shots: list[tuple[int, bytes]] = []

    def keep(n: int, img: Image.Image) -> None:
        if img.width > ask["width"]:
            img = img.resize((ask["width"], max(1, round(img.height * ask["width"] / img.width))), Image.Resampling.LANCZOS)
        if img.mode in ("RGBA", "LA", "P"):
            img = img.convert("RGBA")
            img = Image.alpha_composite(Image.new("RGBA", img.size, "white"), img)
        out = io.BytesIO()
        img.convert("RGB").save(out, "WEBP", quality=84, method=4)
        shots.append((n, out.getvalue()))

    if ask["image"]:
        from PIL import ImageOps
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))
        count, w, h = 1, img.width, img.height
        if 1 in ask["pages"]:
            keep(1, img)
    else:
        import pypdfium2 as pdfium
        doc = pdfium.PdfDocument(data)
        count = min(len(doc), MAX_PAGES)
        w, h = (round(x) for x in doc[0].get_size())
        for n in ask["pages"]:
            if 1 <= n <= count:
                page = doc[n - 1]
                keep(n, page.render(scale=min(6.0, ask["width"] / max(1.0, page.get_width()))).to_pil())
    sys.stdout.buffer.write(json.dumps({"count": count, "w": w, "h": h, "pages": [(n, len(b)) for n, b in shots]}).encode() + b"\n" + b"".join(b for _, b in shots))
