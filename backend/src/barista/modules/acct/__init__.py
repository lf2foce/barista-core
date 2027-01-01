"""TÀI CHÍNH dùng chung mọi ngành: khoản phải thu (gói ngành lập — 0057 / 0079), tiền vào (một giao dịch ngân hàng = một dòng) ⇒ phân bổ ⇒
ghi sổ theo bản chất tiền, đối soát sao kê, lệnh chi trong công ty + chi trả thu hộ qua duyệt, dòng tiền dự phóng (gói góp dòng), sổ cái,
xuất bút toán theo mẫu nhập MISA. Module này KHÔNG biết ngành nào: phí CĐT, hoa hồng, tiền thuê… là nguồn (``source``) của khoản phải thu /
lệnh chi; gói nguồn nghe ``acct.payment_received`` / ``acct.payout_transferred`` để phản ứng.

Mọi đồng tiền ghi sổ cái kép (kernel/ledger). Tích hợp MISA / ngân hàng: xuất file (bước 1); đẩy qua API khi khách chốt gói MISA (bước 2).

File này CHỈ khai gói / module / tài khoản nền / cò / màn và nạp các file nghiệp vụ (mỗi file một khối của ``docs/MONEY-INVARIANTS.md``):
``common`` (phần dùng chung — không import file nào của package) · ``receivables`` (khoản phải thu) · ``cash_in`` (dòng tiền vào, phân bổ, phiếu
thu, phí thu hộ) · ``reconcile`` (đối soát sao kê) · ``payouts`` (lệnh chi, chi trả thu hộ) · ``reports`` (dòng tiền, số dư, xuất MISA) ·
``integrity`` (bất biến tiền trên dữ liệu thật, chặn tắt gói) · ``ledger_read`` (hợp đồng đọc sổ cho gói) · và các file theo nghiệp vụ còn lại.
"""

from uuid import UUID

from barista.api import Action as A
from barista.api import Desk, EventPayload, Hints, Line, Module, OnboardStep, Open, Pack, Role, Screen, Workspace, field, line
from barista.kernel import ledger

# Gói 'finance' tự khai (0069) — kernel không biết tên gói; vai / đội / mẫu mặc định xem presets, màn & "cần chú ý" khai ngay dưới.
Pack("finance", "Giao dịch",   # tên gói = tên ứng dụng người dùng thấy (31/12/2026; trước là "Tài chính")
     "Tiền vào, tiền ra của từng giao dịch ở một chỗ: nạp sao kê, đối soát tiền về, phải thu, lệnh chi, dòng tiền, khoá kỳ rồi xuất sang MISA",
     roles={
         "accountant": Role("Kế toán", ai_tier="manager",
                            tools=("acct.receivables", "acct.receivable_detail", "acct.cashflow", "acct.reconcile", "acct.unapplied", "acct.cash_brief",
                                   "acct.cash_moves", "acct.payouts", "acct.payout_view", "acct.slips", "acct.remittances", "acct.payout_checks", "acct.out_lines",
                                   "acct.payables",   # payout_view / slips (ADR 0280): trợ lý đọc được lệnh chi kèm chứng từ; tải UNC + xác nhận vẫn do người
                                   "acct.misa_export", "acct.vat_summary", "acct.pnl", "acct.balances", "acct.expenses", "acct.apply_statement",
                                   "acct.apply_line", "acct.record_payment", "acct.confirm_payout", "flow.tasks",
                                   "acct.dossiers", "acct.dossier", "acct.line_answers"),   # 0218; 0223 hồ sơ khoản lệch; 0281 câu trả lời về dòng sao kê
                            home=("transactions", ("receivables", "cashflow", "reconcile", "cash_brief", "payout_checks", "flow_board", "payouts")),
                            picker=("Chức năng", "Khoản phải thu, tiền về & đối soát, lệnh chi, dòng tiền, xuất MISA.", "Dòng tiền 4 tháng tới có tháng nào âm không?"),
                            grants=(("ledger", "all", "read write"), ("acct", "all", "read write manage"),
                                    ("kb.common", "all", "read write"),
                                    # 0251: kế toán ban hành đề nghị thanh toán / đối chiếu / tạm ứng (giấy hành chính do gói lập)
                                    ("papers", "all", "read write"), ("papers.office", "all", "read write manage"), ("work", "all", "read write"),
                                    ("flow", "all", "read write"), ("flow.templates", "all", "read"),
                                    ("talk", "all", "read write"), ("training", "own", "read write"), ("books", "all", "read write"),
                                    ("books.setup", "all", "read write"),
                                    ("asks", "own", "read write"),),   # 0281: hỏi người ngoài về dòng sao kê qua link — xem / nhận yêu cầu của chính mình
                            suggest=(("acct.payouts", "Lệnh chi nào đang chờ chuyển khoản?"),
                                     ("acct.cashflow", "Dòng tiền 4 tháng tới thế nào?"),
                                     ("acct.misa_export", "Xuất bút toán tháng này để nhập MISA"))),
     },
     hints={"director": Hints(suggest=(("acct.cashflow", "Dòng tiền 4 tháng tới có tháng nào âm không?"),))},
     tools={"director": ("acct.cashflow", "acct.receivables", "acct.pnl")},   # 0218
     # xuất thử là việc của NGƯỜI (máy không biết phần mềm kia có nhận không) ⇒ một dòng trong danh sách đưa vào dùng, có bằng chứng
     # việc ngày chuyển của gói (ADR 0263): đầu kỳ cần tổng kiểm của sổ cũ + người ký — không tự chạy được ở ngày chuyển (khoá kỳ thì tự chạy: m.cutover)
     onboard_steps=(OnboardStep("opening_balances", 6, "Ghi số dư đầu kỳ tại ngày cắt (Giao dịch › Khoá kỳ › Số dư đầu kỳ) khớp tổng kiểm của sổ cũ",
                                role="accountant", evidence="Mã lô đầu kỳ đã ghi sổ"),
                    OnboardStep("trial_export", 6, "Xuất thử MISA một tháng (Giao dịch › Khoá kỳ › Xuất MISA), kế toán nhập vào phần mềm đang dùng không lỗi",
                                role="accountant", evidence="Tháng đã xuất thử, tên người nhập"),),
     grants=(("director", "acct", "all", "read"),),   # việc theo dõi ("work") là năng lực nền — quyền của quản trị / giám đốc khai ở gói nền
     teams=(("KT", "Kế toán", "accounting"),),
     chains=(("settlement_payment", "Chi khoản phải trả", ({"kind": "role", "role": "director"},)),
             ("remittance", "Chi trả tiền thu hộ / hoàn cọc", ({"kind": "role", "role": "director"},)),
             ("period_reopen", "Mở lại kỳ kế toán đã khoá", ({"kind": "role", "role": "director"},)),
             ("period_lock_override", "Khoá kỳ khi sổ còn lỗi", ({"kind": "role", "role": "director"},)),   # 0295: gói lập sổ báo lỗi mà vẫn khoá
             # 0156: sửa khoản phải thu / đảo phiếu thu là tiền đi ngược — người khác duyệt (người xin không tự duyệt)
             ("receivable_correction", "Sửa khoản phải thu / đảo phiếu thu", ({"kind": "role", "role": "director"},)),),
     approval_rules=(("acct.credit_receivable", "receivable_correction"), ("acct.debit_receivable", "receivable_correction"),
                    ("acct.reverse_receipt", "receivable_correction"),
                     # 0165 / 0286: huỷ / điều chỉnh giảm hoá đơn cũng là tiền đi ngược — cùng chuỗi
                     ("acct.cancel_invoice", "receivable_correction"), ("acct.adjust_invoice", "receivable_correction"),
                     # 0170: huỷ phiếu chi phí (đảo bút toán chi / phải trả bên bán) — cùng chuỗi sửa tiền
                     ("acct.cancel_expense", "receivable_correction"),
                     # 0183: chuyển pháp nhân của phiếu chi phí = đảo + ghi lại — cùng chuỗi sửa tiền
                     ("acct.transfer_expense_entity", "receivable_correction"),
                     # 0223: xoá phần thiếu của khoản lệch = giảm phải thu qua giấy báo có — cùng chuỗi, người duyệt khác người xin
                     ("acct.write_off_dossier", "receivable_correction"),
                     # ADR 0192: ghi / đảo cặp công nợ giữa hai pháp nhân là tiền ghi tay vào hai sổ — cùng chuỗi, người duyệt khác người xin
                     ("acct.intercompany_record", "receivable_correction"), ("acct.intercompany_reverse", "receivable_correction")),
     tagline="Phải thu, đối soát, lệnh chi, xuất MISA",
     kind="capability", requires=("directory",),
     rules="""- ĐỐI SOÁT TIỀN VỀ: ảnh / PDF SAO KÊ TÀI KHOẢN CỦA CÔNG TY ⇒ ĐỀ XUẤT acct__add_statement_line cho TỪNG dòng tiền VÀO (người xác nhận; source="image"; ngày, số tiền,
  nội dung chuyển khoản, bên chuyển, mã giao dịch chép đúng như ảnh — ô không đọc rõ để trống, KHÔNG đoán), rồi acct__reconcile để code khớp
  với khoản phải thu. Dòng khớp đủ ⇒ đề xuất acct__apply_statement (một lần bấm); dòng trả thiếu / thừa / chưa khớp ⇒ nói số chênh + gợi ý trên
  thẻ, để kế toán chọn từng dòng (acct__apply_line). Ảnh uỷ nhiệm chi / bảng đối soát do BÊN TRẢ gửi KHÔNG phải sao kê của công ty: chỉ đối
  chiếu với khoản phải thu (acct__receivables) và nói khớp / lệch — không nạp, không ghi thu.
- TIỀN THEO BẢN CHẤT: khoản phải thu (acct__receivables) ghi rõ doanh thu / THU HỘ / tiền cọc. Tiền thu hộ (tiền nhà của chủ nhà…) và tiền cọc
  KHÔNG phải doanh thu của công ty — nói doanh thu thì chỉ tính phần phí. Khách hỏi chuyển khoản ⇒ nhắc ghi MÃ THANH TOÁN (TT…) của khoản đó.
""")

# Nhóm màn trên menu Giao dịch (Screen.group) — theo nhịp việc kế toán; gói góp màn dùng đúng các chữ này để màn của gói vào cùng nhóm
G_IN, G_AR, G_OUT = "Tiền về & đối soát", "Phải thu", "Chi & phải trả"
G_BOOK, G_REPORT = "Hoá đơn & khoá kỳ", "Báo cáo & kiểm soát"
ACCOUNTING = "accounting"   # ứng dụng Kế toán (gói bật thêm, ``modules/accounting.py``) — màn chỉ công ty LÀM SỔ trên Barista mới cần
G_SETUP = "Giao dịch"   # nhóm của các màn THIẾT LẬP của Giao dịch trong phân hệ Cài đặt (khai một lần, ít khi mở) — không nằm ở menu làm việc

m = Module("acct", "Giao dịch", pack="finance", resources={"acct": "Giao dịch (khoản phải thu, tiền về, chi, dòng tiền)"})
# VIỆC TỰ CHẠY của module (ADR 0270 mục F) — mặc định TẮT ở mọi công ty, quản trị bật từng việc ở Quản trị › Việc tự chạy
COLLECTIONS = m.background("collections", "Theo dõi khoản phải thu quá hạn và khoản tiền về còn lệch",
                           help="Khoản phải thu quá hạn chưa thu đủ tự mở việc nhắc thu cho trợ lý của người phụ trách; dòng tiền về để mở quá lâu tự "
                                "thành hồ sơ khoản lệch kèm việc theo dõi, đủ điều kiện thì tự đóng.")
DIGESTS = m.background("digests", "Bản tin tiền về hôm qua và báo trước tháng âm tiền",
                       help="Mỗi sáng người đọc được Giao dịch cả công ty nhận một thông báo tiền về hôm qua (bao nhiêu chưa khớp); dự phóng dòng tiền có "
                            "tháng âm thì nhận báo trước (một lần mỗi tuần cho mỗi tháng âm).")
# NGHIỆP VỤ CÔNG TY CÓ DÙNG (api 1.63, ``Screen(feature=)``): công ty không làm việc này thì tắt ⇒ màn không lên menu của vai nào. Mặc định BẬT.
USE_REMITTANCES = m.setting("use_remittances", "Công ty có thu hộ rồi chi trả lại", default=True,
                            help="Bật: Giao dịch có màn Chi trả thu hộ (tiền thu hộ bên khác, chờ chuyển trả). Tắt: ẩn với mọi vai (dữ liệu đã có giữ nguyên, "
                                 "bật lại là thấy).")
USE_COST_OBJECTS = m.setting("use_cost_objects", "Công ty tập hợp chi phí theo công trình / hợp đồng", default=True,
                             help="Bật: Giao dịch có màn Công trình / hợp đồng theo dõi chi phí (gom chi phí theo từng công trình, hợp đồng, đơn hàng). Tắt: ẩn với mọi "
                                  "vai (dữ liệu đã có giữ nguyên, bật lại là thấy).")
m.consumes("plug")   # cảnh báo chi (acct.payout_flags) hỏi gói nguồn bằng quyền hệ thống — không trống vì người xin thiếu quyền đọc nguồn
# Tài khoản của Tài chính dùng chung (mọi ngành). Gói ngành khai tài khoản riêng của mình (vd phải thu CĐT / doanh thu phí môi giới — gói Môi
# giới) và chọn khi lập khoản phải thu. held:<người nhận>, deposit:<khoản cọc> tạo theo đối tượng lúc ghi (ledger.ensure_account).
ledger.declare({
    "cash:bank": ("Tiền gửi ngân hàng", "asset"),
    "payout:clearing": ("Phải trả — chờ chuyển khoản", "liability"),
    "revenue:advance_charge": ("Phí ứng theo chính sách", "revenue"),
    "tax:withheld": ("Thuế đã khấu trừ phải nộp", "liability"),
    "unapplied:bank": ("Tiền về chưa phân bổ", "liability"),
    "receivable:customers": ("Phải thu khách hàng", "asset"),
    "revenue:services": ("Doanh thu dịch vụ", "revenue"),
    "equity:opening": ("Số dư đầu kỳ (đối ứng)", "equity"),
    "revenue:opening_adjustment": ("Điều chỉnh giảm phải thu đầu kỳ", "revenue"),
    # 0156: tài khoản chung cho danh mục khoản thu / chi mặc định (công ty khai danh mục riêng, mỗi mục chọn một tài khoản đã khai)
    "revenue:other_income": ("Thu nhập khác", "revenue"),
    "expense:bonus": ("Chi thưởng", "expense"),
    "expense:marketing": ("Chi phí marketing", "expense"),
    "expense:other": ("Chi phí khác", "expense"),   # 0119: huỷ khoản phải thu đầu kỳ ghi vào kỳ hiện tại   # 0119: đối ứng của mọi dòng đầu kỳ; ánh xạ sang hệ thống tài khoản khách: còn mở
}, mechanism=("revenue:advance_charge", "revenue:opening_adjustment"))   # 0189: tài khoản cơ chế — không vào danh mục khoản thu / chi
m.trigger("acct.receivable_overdue", "Khoản phải thu quá hạn", {"code": "Mã thanh toán", "label": "Nội dung", "rest": "Còn phải thu (đồng)"},
          open=("acct.receivables", {}), owner="owner_id")


# ---- HỢP ĐỒNG SỰ KIỆN TIỀN (ADR 0282): thân bắt buộc, kiểu, nhãn — ``ctx.emit`` kiểm mỗi lần phát; bên nghe ghim ``version=`` + kê ``reads=``.
# Đổi nghĩa / bỏ trường ⇒ tăng version (bên nghe cũ không nạp được tới khi sửa); thêm trường tuỳ chọn (có mặc định) không tăng.
class PaymentReceived(EventPayload):
    """Một PHIẾU THU vừa phân bổ tiền của một dòng sao kê vào một khoản phải thu (``cash_in._allocate``)."""
    receivable_id: UUID = field("Khoản phải thu")
    code: str = field("Mã thanh toán", help="Mã khoản phải thu in trên đề nghị thanh toán — bên trả ghi vào nội dung chuyển khoản")
    source: str = field("Nguồn", help="Module / loại nghiệp vụ lập khoản phải thu (vd <module>.<loại>) — bên nghe lọc khoản của mình theo trường này")
    source_ref: str = field("Mã ở nguồn", help="Mã bản ghi của nguồn (do module nguồn đặt lúc lập khoản)")
    payment_vnd: int = field("Số tiền vừa thu (đồng)", help="Số của RIÊNG phiếu thu này")
    paid_vnd: int = field("Đã thu luỹ kế (đồng)", help="Tổng đã thu của khoản SAU phiếu này")
    amount_vnd: int = field("Phải thu (đồng)", help="Tổng phải thu của khoản")


class PayoutTransferred(EventPayload):
    """Một LỆNH CHI vừa được xác nhận đã chuyển khoản (``payouts.confirm_payout`` — có bút toán ra ngân hàng, kèm chứng từ ADR 0280)."""
    payout_id: UUID = field("Lệnh chi")
    source: str = field("Nguồn", help="Module / loại nghiệp vụ xin chi (rỗng = lệnh chi lập tay)")
    source_ref: str = field("Mã ở nguồn")
    amount_vnd: int = field("Số tiền chuyển (đồng)")


class ReceiptReversed(EventPayload):
    """Một phần / toàn bộ tiền đã thu của một khoản phải thu vừa bị ĐẢO về "chưa phân bổ" (``corrections.release``)."""
    receivable_id: UUID = field("Khoản phải thu")
    code: str = field("Mã thanh toán")
    source: str = field("Nguồn", help="Module / loại nghiệp vụ lập khoản phải thu — bên nghe lọc khoản của mình theo trường này")
    source_ref: str = field("Mã ở nguồn")
    reversed_vnd: int = field("Số tiền vừa đảo (đồng)", help="Số dương, của RIÊNG lần đảo này")
    paid_vnd: int = field("Đã thu luỹ kế (đồng)", help="Tổng còn đã thu của khoản SAU lần đảo này")
    amount_vnd: int = field("Phải thu (đồng)", help="Tổng phải thu của khoản")


class InvoiceRecorded(EventPayload):
    """Một khoản phải thu vừa được ghi lên hoá đơn (``invoices``) — hoá đơn nhiều khoản phát MỖI KHOẢN một sự kiện."""
    receivable_id: UUID = field("Khoản phải thu")
    code: str = field("Mã thanh toán")
    source: str = field("Nguồn", help="Module / loại nghiệp vụ lập khoản phải thu — bên nghe lọc khoản của mình theo trường này")
    source_ref: str = field("Mã ở nguồn")
    invoice_id: UUID = field("Hoá đơn")
    invoice_no: str = field("Số hoá đơn", help="Ký hiệu + số như in trên hoá đơn")


m.event("acct.payment_received", "Có tiền về", PaymentReceived, version=1, trigger=("code", "payment_vnd", "amount_vnd"),
        open=("acct.receivables", {}))
m.event("acct.payout_transferred", "Lệnh chi đã chuyển khoản", PayoutTransferred, version=1)
m.event("acct.receipt_reversed", "Đảo phiếu thu", ReceiptReversed, version=1)
m.event("acct.invoice_recorded", "Ghi hoá đơn cho khoản phải thu", InvoiceRecorded, version=1)

# Khối nghiệp vụ của Tài chính — mỗi file một khối của docs/MONEY-INVARIANTS.md; nạp TRƯỚC khi khai màn (màn trỏ thao tác của chúng)
from barista.modules.acct import cash_in, integrity, payouts, receivables, reconcile, reports  # noqa: E402, F401 — đăng ký thao tác
from barista.modules.acct.reports import _say_cashflow  # noqa: E402


def _say_reconcile(o: dict[str, int]) -> Line | None:
    ready, review = o["ready"], o["review"]
    if review:
        return line("warn", f"{review} dòng tiền về cần đối chiếu",
                    f"Còn {ready} dòng khớp đủ có thể ghi theo lô." if ready else "Xem gợi ý và chọn khoản phải thu phù hợp.")
    return line("accent", f"{ready} dòng tiền về khớp đủ", "Kiểm tra rồi ghi phiếu thu theo lô.") if ready else None


def _say_missing(o: dict[str, int]) -> Line | None:
    n = o["missing"]
    return line("warn", f"{n} hoá đơn đầu ra thiếu số", "Đối chiếu bản gốc rồi bổ sung số hoá đơn.") if n else None


STATEMENT = "acct.add_statement_line"   # lệnh nhận dòng của tệp sao kê thả vào lô (ADR 0285)

# ---- Màn hình (0069): module tự khai phân hệ / góp màn vào phân hệ khác; workspaces.py chỉ ráp và lọc theo quyền
m.workspace(Workspace("transactions", "Giao dịch", "banknote.fill", (
    Screen("reconcile", "Đối soát sao kê", "arrow.left.arrow.right.square.fill", "acct.reconcile", tint="purple", min_scope="all", group=G_IN, tab="Cần khớp",
           desk=Desk("do", say=_say_reconcile, input={"desk_only": True}, menu=True, doers_only=True, rank=31, slow=True),
           about="Ghép từng khoản tiền về trong sao kê ngân hàng với khoản phải thu: dòng khớp đủ ghi một lần, dòng lệch có gợi ý để bạn quyết.",
           # "Ghi các dòng khớp đủ" không còn trên thanh công cụ: màn tự đưa nút vào khối đầu bảng khi có dòng khớp đủ (reconcile.py).
           # ADR 0285: MỘT cửa thả sao kê (Excel, PDF có chữ, Word) ⇒ lô — thẻ đối soát chung của lõi, lịch sử lô ở tab "Lô sao kê"
           actions=(A("core.import_drop", "Thả sao kê", preset={"command": STATEMENT}, style="primary"), A("acct.record_unapplied", "Tiền về chưa có khoản")),
           row_actions=(A("acct.apply_line", "Ghi phiếu thu", bind={"line_id": "id"}, prefill={"code": "code"},
                          when={"state": ["full", "suggested", "short", "over", "amount_only", "unmatched"]}, style="primary"),
                        # ADR 0192: tiền một pháp nhân khác của công ty chuyển trả công nợ nội bộ ⇒ ghép với dòng tiền ra của bên trả
                        A("acct.intercompany_settle", "Thanh toán nội bộ", bind={"in_line_id": "id"}, when={"state": ["unmatched", "amount_only", "parked"]}),
                        A("acct.ignore_line", "Bỏ qua", bind={"line_id": "id"}))),
    Screen("receivables", "Khoản phải thu", "list.bullet.rectangle.portrait.fill", "acct.receivables", tint="teal", min_scope="all", group=G_AR, tab="Tất cả khoản",
           open=Open("acct.receivable_pay", {"code": "code"}, "Mã QR chuyển khoản"),
           row_actions=(A("acct.record_payment", "Ghi thu", bind={"code": "code"}, when={"status": ["open", "partial"]}, style="primary"),
                        A("acct.credit_receivable", "Giảm phải thu", bind={"code": "code"}, when={"status": ["open", "partial", "paid"]}),
                        A("acct.debit_receivable", "Tăng phải thu", bind={"code": "code"}, when={"status": ["open", "partial", "paid"]}),
                        A("acct.reverse_receipt", "Đảo phiếu thu", bind={"code": "code"}, when={"status": ["partial", "paid"]}),
                        A("acct.record_invoice", "Ghi hoá đơn", bind={"code": "code"}, when={"status": ["open", "partial", "paid"]}),   # 0286
                        A("acct.share_pay_link", "Gửi link thu", bind={"code": "code"}, when={"status": ["open", "partial"]})),
           about="Mọi khoản người khác đang nợ công ty: ai nợ, bao nhiêu, hạn ngày nào."),   # 0281
), order=15, page=True))   # kế toán cần nhìn hết bảng ⇒ màn trọn ngăn, không khung tra nhanh
# Menu Giao dịch theo nhịp việc (rà vai kế toán 18/11/2026): tiền về & đối soát → phải thu → chi & phải trả → sổ sách & thuế → báo cáo → thiết lập.
# Thứ tự nhóm trên menu = thứ tự màn ĐẦU TIÊN của nhóm (app vẽ theo thứ tự xuất hiện) ⇒ màn thiết lập / báo cáo khai ở hạng cao (90 / 70).
m.screens("transactions", (
    # ADR 0285 lát 1: lô sao kê đã thả — bấm một lô = THẺ ĐỐI SOÁT CHUNG của lõi (ngoại lệ trước, "Ghi các dòng chắc"); không màn riêng cho sao kê
    Screen("statement_batches", "Lô sao kê", "tray.full", "core.import_batches", tint="purple", group=G_IN, tab_of="reconcile", tab="Lô sao kê",
           input={"command": STATEMENT}, needs="acct:all",   # truy vấn lô là của lõi (mọi thành viên) — màn này là việc của người xem tiền cả công ty
           about="Mỗi lần thả tệp sao kê là một lô: máy đọc, chạy thử từng dòng, ngoại lệ lên trước; bạn ghi cả lô một lần.",
           actions=(A("core.import_drop", "Thả sao kê", preset={"command": STATEMENT}, style="primary"),),
           open=Open("core.import_batch", {"run_id": "id"}, "Lô sao kê"), row_click="open"),
    Screen("unapplied", "Tiền về chưa phân bổ", "tray.and.arrow.down", "acct.unapplied", tint="orange", min_scope="all", group=G_IN,
           tab_of="cash_moves", tab="Chưa phân bổ",
           about="Tiền đã vào sổ nhưng chưa biết trả cho khoản nào."),
    Screen("payables", "Phải trả & ứng", "banknote", "acct.payables", tint="orange", min_scope="all", group=G_OUT, tab="Tất cả khoản",
           row_actions=(A("acct.request_payment", "Đề nghị chi", bind={"payable_id": "id"}, when={"kind": ["payable"], "open": ["yes"]}, style="primary"),
                        A("acct.recover_payment", "Ghi nhận hoàn tiền", bind={"payable_id": "id"}, when={"kind": ["advance", "recovery"], "open": ["yes"]}),
                        # tài khoản nhận tiền ghi MỘT lần ở người nhận; đề nghị chi để trống "Tài khoản nhận" thì chụp tài khoản này (ADR 0280)
                        A("parties.save_bank_account", "Ghi tài khoản nhận", bind={"party_id": "party_id"}, when={"kind": ["payable"]})),
           about="Các khoản công ty phải trả và tiền đã ứng cho từng người, từng bên."),
    Screen("payouts", "Lệnh chi", "arrow.up.right.square.fill", "acct.payouts", tint="orange", group=G_OUT, tab="Danh sách",
           # thả ảnh / PDF uỷ nhiệm chi: máy đọc, ghép với lệnh chi đang chờ; bấm MỘT dòng = trang lệnh chi: chứng từ + nút "Đã chuyển khoản" điền sẵn, tra soát /
           # huỷ cũng ở đó (ADR 0280; rà UI 07/12 — không còn hàng bốn nút "Dòng đang chọn" trên danh sách)
           actions=(A("acct.upload_slip", "Tải uỷ nhiệm chi"),), open=Open("acct.payout_view", {"payout_id": "id"}, "Lệnh chi"), row_click="open",
           about="Các lệnh chuyển tiền: đang soạn, chờ duyệt, đã chuyển."),
    Screen("transfer_slips", "Uỷ nhiệm chi đã tải", "doc.text.viewfinder", "acct.slips", tint="orange", min_scope="all", group=G_OUT,
           tab_of="payouts", tab="Uỷ nhiệm chi",
           about="Thả ảnh / PDF uỷ nhiệm chi: máy đọc số tiền, mã giao dịch và ghép với lệnh chi đang chờ; bạn liếc ảnh rồi xác nhận đã chuyển.",
           actions=(A("acct.upload_slip", "Tải uỷ nhiệm chi", style="primary"),), open=Open("acct.slip", {"slip_id": "id"}, "Uỷ nhiệm chi"), row_click="open"),
    Screen("remittances", "Chi trả thu hộ", "arrow.uturn.up.square", "acct.remittances", group=G_OUT, feature=USE_REMITTANCES,
           tab_of="payouts", tab="Chi trả thu hộ",
           open=Open("acct.payout_view", {"payout_id": "id"}, "Lệnh chi"),
           row_actions=(A("acct.confirm_remittance", "Đã chuyển khoản", bind={"remittance_id": "id"}, when={"status": ["pending_transfer"]},
                          style="primary"),),
           about="Tiền thu hộ phải trả lại cho bên khác."),
), rank=20)
m.screens("transactions", (
    Screen("cashflow", "Dòng tiền dự phóng", "chart.line.uptrend.xyaxis.circle.fill", "acct.cashflow", tint="green", group=G_REPORT,
           desk=Desk("decide", say=_say_cashflow, menu=True, rank=35),
           about="Đoán vài tháng tới còn bao nhiêu tiền, từ các khoản sắp thu và sắp trả đã có trong hệ thống."),
), rank=70)
m.screens(ACCOUNTING, (
    Screen("balances", "Sổ kế toán", "books.vertical", "acct.balances", tab="Số dư hiện tại",
           about="Số dư từng tài khoản kế toán. Dùng khi đối chiếu sổ hoặc khoá kỳ."),
), rank=10)
m.screens("transactions", (
    Screen("misa", "Xuất MISA", "square.and.arrow.up", "acct.misa_export", group=G_BOOK, tab_of="periods", tab="Xuất MISA",
           about="Xuất bút toán ra tệp Excel để nhập vào MISA. Chỉ cần khi công ty dùng MISA song song."),
), rank=40)
m.screens("settings", (
    Screen("account_map", "Khớp số hiệu tài khoản", "arrow.left.arrow.right", "acct.account_map", group=G_SETUP, pinnable=False,
           actions=(A("acct.set_account_map", style="primary"),),
           about="Mỗi loại tiền trong hệ thống ứng với số hiệu tài khoản kế toán nào. Khai một lần rồi ít đụng."),
    Screen("categories", "Danh mục khoản thu / chi", "list.bullet.indent", "acct.category_list", group=G_SETUP, pinnable=False,
           actions=(A("acct.set_category", style="primary"),),
           about="Các mục thu, chi dùng khi ghi tiền và làm báo cáo."),
    Screen("tax_categories", "Loại thuế GTGT", "tag", "acct.tax_category_list", min_scope="all", pinnable=False, group=G_SETUP,
           actions=(A("acct.set_tax_category", style="primary"),),
           about="Các mức thuế GTGT công ty dùng khi xuất hoá đơn."),
), rank=90)
# 0286: hoá đơn đã xuất — MỘT nguồn cho mọi công ty (chưa bật thuế: chỉ có số để đối soát; bật acct.vat_enabled: ghi sổ thuế đầu ra — 0165)
m.screens("transactions", (
    Screen("invoices", "Hoá đơn", "doc.text", "acct.invoices", min_scope="all", pinnable=False, group=G_BOOK,
           desk=Desk("do", say=_say_missing, input={"desk_only": True}, menu=True, doers_only=True, rank=34),
           actions=(A("acct.record_invoice", "Ghi hoá đơn", style="primary"),),
           row_actions=(A("acct.set_invoice_number", "Điền / sửa số", bind={"invoice": "id"}, when={"state": ["missing"]}, style="primary"),
                        A("acct.adjust_invoice", "Điều chỉnh giảm", bind={"invoice": "id"}, when={"state": ["active"], "taxed": [True]}),
                        A("acct.cancel_invoice", "Huỷ hoá đơn", bind={"invoice": "id"}, when={"state": ["active", "missing"]}, style="destructive")),
           about="Hoá đơn đã xuất và số thuế ghi theo hoá đơn. Bản hoá đơn thật vẫn nằm ở phần mềm hoá đơn điện tử."),
), rank=45)
m.screens(ACCOUNTING, (
    Screen("vat_summary", "Thuế GTGT", "percent", "acct.vat_summary", min_scope="all", pinnable=False,
           about="Thuế GTGT đầu ra của một kỳ, dùng khi lập tờ khai 01/GTGT."),
), rank=30)



from barista.modules.acct import (  # noqa: E402, F401 — registers bank accounts / cash in-out, payables, period locks, corrections, VAT, expenses, money placed with counterparties (0182), goods books (0217), money assurance over discrepancy dossiers (0228 §D), one-tap links (0281), intercompany pairs (0192), own accounts and manual vouchers
    asklinks,
    assurance,
    bank,
    corrections,
    dossier,
    entries,
    expenses,
    find,
    goods,
    intercompany,
    invoices,
    ledger_detail,
    ledger_read,
    old_books,
    periods,
    placements,
    readiness,
    settlements,
    vat,
    vouchers,
)
