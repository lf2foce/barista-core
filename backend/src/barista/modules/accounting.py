"""KẾ TOÁN (31/12/2026) — ứng dụng BẬT THÊM cho công ty làm sổ kế toán ngay trên Barista. Đây là MỘT chỗ đứng chung: lõi góp số dư, phiếu kế toán, thuế GTGT, so với
phần mềm cũ; gói lập báo cáo tài chính theo quy định khai ``requires=(…, "accounting")`` rồi góp màn bằng ``m.screens("accounting", …)`` — thành thẻ của "Sổ kế toán"
(``tab_of="balances"``) hay một mục riêng, KHÔNG dựng ứng dụng kế toán thứ hai.

Vì sao tách khỏi "Giao dịch" (gói ``finance``, phân hệ ``transactions``): phần lớn công ty giữ sổ ở phần mềm kế toán riêng và chỉ cần tiền của giao dịch (phải thu,
tiền về, đối soát, lệnh chi, khoá kỳ, xuất sang phần mềm kia). Họ không phải thấy sổ cái. Bút toán vẫn ghi như nhau ở cả hai trường hợp; bật gói sau thì sổ đã có
sẵn từ đầu.

Module này không có bảng, không có thao tác riêng: truy vấn / lệnh thuộc ``acct``, quyền theo ``acct`` / ``ledger``."""

from barista.api import Module, Pack, Workspace

Pack("accounting", "Kế toán",
     "Dành cho công ty làm sổ kế toán ngay trên Barista: sổ kế toán, phiếu kế toán, thuế GTGT, so số dư với phần mềm cũ. "
     "Đang giữ sổ ở phần mềm khác thì không cần bật",
     tagline="Sổ kế toán, thuế GTGT, báo cáo tài chính",
     kind="capability", requires=("finance",),
     rail={"accountant": ("transactions", "accounting")})   # bật là để dùng: kế toán thấy ngay trên thanh bên
m = Module("accounting", "Kế toán", pack="accounting")
m.workspace(Workspace("accounting", "Kế toán", "book.closed.fill", (), order=16, page=True))
