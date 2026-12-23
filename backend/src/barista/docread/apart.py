"""``read_free`` ở một TIẾN TRÌNH RIÊNG có hạn giờ — cho việc chạy nền đọc hàng loạt tệp do người khác đưa vào (gói nối kho tệp ngoài).

Có tệp làm bộ đọc tính mãi không xong. Một luồng đang chạy thì không ngắt được, mà luồng của ``asyncio.to_thread`` là của chung cả máy chủ: vài tệp như thế là mọi việc
khác cũng hết chỗ chạy. Tiến trình riêng thì dừng hẳn được, tệp ngốn hết bộ nhớ cũng chỉ làm chết chính nó. Đo 23/12/2026: thêm khoảng 0,3–0,5 giây và 65 MB mỗi tệp."""

import asyncio
import json
import os
import sys
from typing import Any

from barista.docread.core import doc_from_json, doc_to_json, read_free
from barista.docread.types import Doc, kind_of
from barista.kernel.errors import Invalid


async def read_free_apart(filename: str, data: bytes, *, tables: str = "text", limit_s: float = 60.0) -> Doc:
    """Như ``read_free``, trừ ảnh trong tài liệu (chỉ còn cỡ và mã băm). Quá ``limit_s`` giây ⇒ ``TimeoutError``; bộ đọc hỏng vì tệp này ⇒ ``ValueError``."""
    child = await asyncio.create_subprocess_exec(sys.executable, "-I", "-c", f"from {__name__} import child; child()", stdin=asyncio.subprocess.PIPE,
                                                 stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)   # stderr có thể mang chữ trong tệp: bỏ
    try:
        async with asyncio.timeout(limit_s):
            said, _ = await child.communicate(json.dumps({"filename": filename, "tables": tables}).encode() + b"\n" + data)
    finally:
        if child.returncode is None:   # quá giờ, hoặc chính bên gọi bị dừng
            child.kill()
            await child.wait()
    if child.returncode:
        raise ValueError(f"bộ đọc dừng với mã {child.returncode}")
    got: dict[str, Any] = json.loads(said)
    if "invalid" in got:
        raise Invalid(got["invalid"])
    doc = doc_from_json(filename, kind_of(filename), got["doc"])
    doc.cached, doc.sha256 = False, got["sha256"]
    return doc


def child() -> None:
    """Phía tiến trình con: dòng đầu là câu hỏi (JSON), phần còn lại là tệp; trả JSON."""
    os.nice(10)   # nhường CPU cho người đang dùng app
    head, _, data = sys.stdin.buffer.read().partition(b"\n")
    ask = json.loads(head)
    try:
        doc = read_free(ask["filename"], data, tables=ask["tables"])
        said: dict[str, Any] = {"doc": doc_to_json(doc), "sha256": doc.sha256}
    except Invalid as e:
        said = {"invalid": str(e)}
    sys.stdout.write(json.dumps(said))
