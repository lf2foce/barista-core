"""MẪU WORD (ADR 0279 lát 3) — phiên bản mẫu có thân là FILE WORD của công ty (``template_versions.body_file_id``, tải lên có ô ``{{khoá}}``).

* File là nguồn cấu trúc: dàn bài (đoạn, bảng) đọc từ file (``kernel/docx_fill.outline``, nhớ theo mã tệp — tệp trong kho không đổi) ⇒ khối mẫu cùng hình
  với mẫu chữ ⇒ điền, ô thiếu, ô người nhập, căn cứ phát hành, tờ giấy trên màn: đúng một đường với mẫu chữ (``compose.py``).
* Giấy lập từ đó mang khuôn ``word``: khung trang (quốc hiệu, số, khối ký) là của chính file. File in = file gốc điền TẠI CHỖ bằng chữ đã in của từng ô
  (``content.fills`` — một nguồn với tờ giấy trên màn); phần còn lại của file giữ nguyên từng byte.
* Ô ``{{paper_number}}`` chỉ có ở mẫu Word: số ký hiệu, điền lúc cấp số (trước đó "……").
* ``body`` của phiên bản Word là CHỮ TRÍCH viết đúng cú pháp mẫu chữ (``text``) — bản lõi cũ lúc chuyển / sau quay lui đọc được như mẫu chữ.
"""

import re
from collections.abc import Iterable
from typing import Any
from uuid import UUID

from barista.kernel import docx_fill, files
from barista.kernel.errors import Invalid
from barista.kernel.executor import Ctx
from barista.modules.papers.template import GAP, TOKEN, Block, Field, used, validate

WORD = "word"
PAPER_NUMBER = "paper_number"
NUMBER_FIELD = Field(PAPER_NUMBER, "Số văn bản (điền lúc cấp số)")
WORD_ONLY = "ô bảng chỉ có ở mẫu soạn trong app"

_OUTLINES: dict[UUID, list[dict[str, Any]]] = {}


async def outline(ctx: Ctx, file_id: UUID) -> list[dict[str, Any]]:
    got = _OUTLINES.get(file_id)
    if got is None:
        got = docx_fill.outline(await files.read(ctx, file_id))
        if len(_OUTLINES) >= 256:
            _OUTLINES.clear()
        _OUTLINES[file_id] = got
    return got


def blocks(items: list[dict[str, Any]]) -> list[Block]:
    """Dàn bài của file ⇒ khối mẫu: đoạn (chữ nguyên, dáng đoạn của file) và bảng (dòng đầu làm tiêu đề cột trên màn xem)."""
    out: list[Block] = []
    for n, x in enumerate(items, 1):
        if x["type"] == "table":
            cells = tuple(tuple(r) for r in x["rows"])
            out.append(Block("grid", "", n, cells=cells, align=("l",) * len(cells[0]), plain=True))
        else:
            out.append(Block("para", x["text"], n, plain=True, bold=bool(x.get("bold")), place=str(x.get("align") or "")))
    return out


def text(name: str, items: list[dict[str, Any]]) -> str:
    """CHỮ TRÍCH của file — ``body`` của phiên bản Word: xem mẫu, tìm, so phiên bản, trợ lý đọc. Đúng cú pháp mẫu chữ (dòng tên, mỗi đoạn một dòng, bảng
    ``| ô |``) để bản lõi CŨ chạy song song lúc chuyển (rolling) / sau quay lui đọc giấy ``word`` như một mẫu chữ — xem, tải được dạng chữ, không lỗi (rà
    Codex 06/12). Thứ bộ đọc mẫu chữ của bản cũ không hiểu thì đổi: ô ``{{paper_number}}`` (bản cũ không có ô này) thành chỗ trống, ``|`` ngoài ô và ``#``
    đầu dòng thành ký tự gần giống."""
    def clean(s: str) -> str:
        s = TOKEN.sub(lambda m: GAP if m[1] == PAPER_NUMBER else m[0].replace("|", "\x00"), " ".join(s.split()))
        return s.replace("|", "¦").replace("\x00", "|")

    lines = [f"# {clean(name)}"]
    prev_table = False
    for x in items:
        if x["type"] == "table":
            if prev_table:
                lines.append("")   # hai bảng liền nhau: dòng trống ngăn để không gộp thành một bảng
            lines += ["| " + " | ".join(clean(c) for c in r) + " |" for r in x["rows"]]
            prev_table = True
        else:
            s = clean(x["text"])
            lines.append("＃" + s[1:] if s.startswith("#") else s)
            prev_table = False
    return "\n".join(lines)


def catalog(fields: dict[str, Field]) -> dict[str, Field]:
    return {**fields, PAPER_NUMBER: NUMBER_FIELD}


def check(fields: dict[str, Field], items: list[dict[str, Any]]) -> list[Block]:
    """Ô của file so với danh mục của loại hồ sơ — như mẫu chữ (ô lạ, bộ lọc sai kiểu), cộng luật riêng của mẫu Word: không ô bảng (file là khung cố định —
    lõi chỉ thay chữ của ô). Ô viết sai dạng / đặt sai chỗ đã bị bộ đọc file chặn lúc tải lên (``docx_fill.problems`` — một nơi kiểm)."""
    out = blocks(items)
    errs: list[str] = []
    cat = catalog(fields)
    if tables := sorted(k for k in used(out) if (f := cat.get(k)) and f.kind == "rows"):
        errs.append("ô bảng " + ", ".join("{{" + k + "}}" for k in tables) + f" chưa dùng được trong mẫu Word ({WORD_ONLY})")
    errs += [e for e in validate(out, cat) if "phải đứng riêng một dòng" not in e]
    if errs:
        raise Invalid("Mẫu Word chưa dùng được: " + "; ".join(dict.fromkeys(errs)))
    return out


def guess(kinds: Iterable[tuple[str, str, Iterable[str]]], items: list[dict[str, Any]], common: Iterable[str]) -> str:
    """Loại hồ sơ của file máy đoán từ ô (0225 — không hỏi thứ máy đoán được): ``kinds`` = (loại, nhãn, khoá ô). Loại có nhiều ô RIÊNG của file nhất thắng
    (ô chung của giấy tờ không tính); không ô riêng nào mà chỉ có một loại ⇒ loại đó; còn lại báo tên các loại để người thêm một ô riêng vào file."""
    keys = set(used(blocks(items))) - set(common) - {PAPER_NUMBER}
    rows = list(kinds)
    if not rows:
        raise Invalid("Chưa có gói nào cung cấp loại hồ sơ để lấy số liệu cho mẫu")
    score = sorted(((len(keys & set(fs)), kind, label) for kind, label, fs in rows), reverse=True)
    best = score[0][0]
    if (best == 0 and len(rows) > 1) or (len(score) > 1 and score[1][0] == best > 0):
        top = [label for n, _, label in score if n == best]
        raise Invalid("Chưa đoán được file lấy số liệu từ loại hồ sơ nào (" + ", ".join(top) + ") — thêm vào file một ô riêng của loại cần dùng")
    return score[0][1]


def name_of(filename: str) -> str:
    """Tên mẫu máy đặt từ tên file: bỏ đường dẫn, đuôi .docx, gạch dưới thành khoảng trắng."""
    base = re.split(r"[\\/]", filename)[-1]
    base = re.sub(r"\.docx$", "", base, flags=re.IGNORECASE)
    return " ".join(base.replace("_", " ").split())[:120] or "Mẫu Word"


async def render(ctx: Ctx, file_id: UUID, content: dict[str, Any], mark: str = "") -> bytes:
    """File in của giấy khuôn ``word``: file gốc của phiên bản mẫu điền TẠI CHỖ bằng ``content.fills`` (chữ đã in của từng ô — ô thiếu "……"), chú thích người
    nhập cuối thân, ``mark`` = dấu bản dự thảo."""
    fills = content.get("fills") or {}
    return docx_fill.fill(await files.read(ctx, file_id), lambda k, f: fills.get(f"{k}|{f}", GAP), content.get("notes") or (), mark)
