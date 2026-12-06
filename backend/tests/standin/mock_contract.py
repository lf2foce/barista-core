"""HỢP ĐỒNG MẪU (giả) dạng Word cho test mẫu Word (ADR 0279 lát 3) — dựng bằng python-docx với đúng những thứ file thật của công ty hay có: quốc hiệu căn
giữa, số văn bản trong thân, ô bị Word cắt thành nhiều lượt chữ, bảng thông tin hai bên có ô gộp, số tiền bằng chữ, ô ở đầu trang, bảng ký hai cột."""

import io
import zipfile

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt


def contract(extra: str = "") -> bytes:
    """Hợp đồng dịch vụ của gói thế vai. ``extra``: thêm một đoạn cuối thân (test ô sai)."""
    doc = Document()
    doc.sections[0].header.paragraphs[0].text = "Hợp đồng dịch vụ — đơn {{order_code}}"
    for line, size in (("CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM", 12), ("Độc lập - Tự do - Hạnh phúc", 13)):
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = p.add_run(line)
        r.bold = True
        r.font.size = Pt(size)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.add_run("HỢP ĐỒNG DỊCH VỤ").bold = True
    p = doc.add_paragraph("Số: {{paper_number}}")
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    # Word hay cắt một ô thành nhiều lượt chữ (kiểm chính tả, sửa dở) — lượt đầu đậm: giá trị điền phải giữ đậm
    p = doc.add_paragraph("Hôm nay, {{draft_date|dai}}, tại {{entity_address}}, hai bên gồm ")
    p.add_run("{{cust").bold = True
    p.add_run("omer_")
    p.add_run("name}}")
    p.add_run(" và {{entity_name}} ký hợp đồng này.")
    t = doc.add_table(rows=3, cols=2)
    t.style = "Table Grid"
    head = t.cell(0, 0).merge(t.cell(0, 1))   # ô gộp ngang — bộ dựng thân của lõi không có, file của công ty thì có
    head.text = "THÔNG TIN HAI BÊN"
    t.cell(1, 0).text = "Bên A (bên cung cấp): {{entity_name}}"
    t.cell(1, 1).text = "Mã số thuế: {{entity_tax_code}}"
    t.cell(2, 0).text = "Bên B (khách hàng): {{customer_name}}"
    t.cell(2, 1).text = "Địa chỉ: {{customer_address}}"
    doc.add_paragraph("Điều 1. Nội dung: {{order_title}}.")
    doc.add_paragraph("Điều 2. Giá trị hợp đồng: {{amount_vnd}} (bằng chữ: {{amount_vnd|chu}}).")
    doc.add_paragraph("Điều 3. Người phụ trách phía bên A: {{owner_name}}.")
    if extra:
        doc.add_paragraph(extra)
    s = doc.add_table(rows=2, cols=2)
    s.cell(0, 0).text = "ĐẠI DIỆN BÊN A"
    s.cell(0, 1).text = "ĐẠI DIỆN BÊN B"
    s.cell(1, 0).text = "{{signer_name}}"
    s.cell(1, 1).text = "{{customer_name}}"
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def patched(data: bytes, part: str, old: str, new: str) -> bytes:
    """Sửa thẳng XML một phần của file (thứ python-docx không dựng được: chữ đã xoá khi theo dõi thay đổi, hộp chữ, tab giữa ô)."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            raw = src.read(info)
            if info.filename == part:
                text = raw.decode("utf-8")
                assert old in text, old
                raw = text.replace(old, new, 1).encode("utf-8")
            dst.writestr(info, raw)
    return out.getvalue()


def part(data: bytes, name: str) -> bytes:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return z.read(name)
