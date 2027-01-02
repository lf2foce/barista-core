"""BỀ MẶT CÔNG BỐ CHO GÓI (0130) — mọi thứ một gói cần để khai và chạy nghiệp vụ, không hơn. Gói (trong repo hay bản phân phối riêng) import
từ ĐÂY; ``barista.kernel.*`` là nội bộ lõi, đổi được bất kỳ lúc nào (``tests/test_pack_surface.py`` chặn gói import nội bộ, trừ danh sách miễn
có lý do).

Gồm: khai gói / module (``Module``, ``Pack``, ``Role``, ``Flow``, đầu vào của các họ thao tác), form (``Input``, ``field``, kiểu ô), ngữ cảnh
lệnh ``Ctx`` (mọi lời gọi được phép là phương thức của nó: ``ctx.call`` / ``call_optional`` / ``call_system`` / ``call_as`` / ``emit`` /
``plugs``…), lỗi, giờ (múi giờ công ty — 0169), màn do server mô tả (``ui``, ``Screen``, ``Workspace``…), mục cần chú ý, chữ / tiền, và vài dịch vụ của lõi
dưới dạng module con CHỈ mang phần gói dùng (``files``, ``entities``, ``links``, ``notify``, ``regulations``, ``business_calendar``,
``company_settings``, ``metrics``, ``ratelimit``, ``ledger.declare``, ``ai`` — một lượt model qua công tắc AI của công ty, 1.2; ``tenancy`` — công ty khách của
công ty dịch vụ, 1.8) và ``web`` — HTTP cho route module tự khai (``Module.route``, 1.1).

PHIÊN BẢN (semver, ``__version__``) — hợp đồng giữa lõi và gói:
* bỏ / đổi tên / đổi chữ ký một tên đã công bố ⇒ tăng số LỚN (gói khai ``requires-core`` cũ không nạp được nữa — phải sửa gói);
* thêm tên mới / thêm tham số có mặc định ⇒ tăng số GIỮA;
* sửa lỗi không đổi bề mặt ⇒ tăng số CUỐI.
Danh sách tên chốt ở ``tests/api_surface.json`` — đổi bề mặt mà không đổi phiên bản ở cả hai nơi thì test đỏ.
"""

from barista.api import (
    ai,
    brochure,
    business_calendar,
    company_settings,
    connectors,
    convert,
    docread,
    docx_fill,
    entities,
    extra_fields,
    files,
    findings,
    history,
    inbound,
    lead_labels,
    ledger,
    links,
    metrics,
    notify,
    onboard,
    one_time_code,
    paper_body,
    print_layout,
    ratelimit,
    record_files,
    regulations,
    story,
    tenancy,
    web,
)
from barista.kernel import ui
from barista.kernel.attention import Line, flagged, kpi, line, num
from barista.kernel.clock import VN, add_months, day_of, day_start, month_of, shown, today, zone, zone_label
from barista.kernel.datasets import Dim, DrillTo, Measure, Ratio, SourceRows
from barista.kernel.errors import Conflict, Denied, Invalid, NotFound, OpError
from barista.kernel.executor import Ctx as _Ctx
from barista.kernel.executor import NeedsConfirmation, basis_token, can_run
from barista.kernel.executor import Prep as _Prep
from barista.kernel.extract import DocType, F
from barista.kernel.fields import (
    Day,
    Input,
    MetricIn,
    Money,
    NoInput,
    OptionalPhone,
    OptionsIn,
    Percent,
    PeriodInput,
    Phone,
    field,
    parse_money,
    parse_phone,
    phone_display,
    phone_search,
)
from barista.kernel.principal import Principal as _Principal
from barista.kernel.registry import (
    CheckIn,
    CutoverIn,
    DateIn,
    DocumentFind,
    Event,
    EventPayload,
    Flow,
    Hints,
    ImportKey,
    ImportTable,
    InfoGroup,
    Module,
    OnboardStep,
    Pack,
    Question,
    Role,
    SearchIn,
    StoryIn,
    SubjectRef,
    WorkIn,
)
from barista.kernel.screens import Action, Ask, Desk, Open, Screen, Workspace, menu_pages
from barista.kernel.search import SearchTerms
from barista.kernel.skill_specs import declare as skill
from barista.kernel.skill_specs import skill_workflow
from barista.kernel.text import code_from_name, dong, fold, like, money, name_key, reflow, snake_from_name, vnd_text, vnd_words
from barista.kernel.workhours import Hours, add_working_minutes

# KIỂU người gọi chỉ để chú thích (``viewer: Principal``) — không dựng được (bí danh kiểu, không phải lớp): người gọi do lõi cấp (``ctx.p``,
# ``ctx.principal_of``); ``ctx.call_as`` từ chối người gọi tự dựng.
type Principal = _Principal
# NGỮ CẢNH lệnh: cũng chỉ là KIỂU — lõi dựng ``Ctx`` cho thao tác / bên nghe / route đang chạy; gói không dựng (giả module trong ``callers=``,
# giả quyền hệ thống) — 1.1.1, review 08/11. Lõi còn kiểm lúc dựng (chỉ ``executor.core_ctx``) và mỗi lần gọi lồng.
type Ctx = _Ctx
# BƯỚC CHUẨN BỊ của lệnh (``Module.command(prepare=…)``, 1.22 — ADR 0200): chỉ là KIỂU, lõi dựng; ``prep.query`` đọc bằng quyền người gọi, ``ai.run(prep, …)``
# gọi model NGOÀI giao dịch. 2.4 (ADR 0284): ``prep.for_seat(mã ghế)`` — vòng quét / việc nền của gói mở lượt của một GHẾ AGENT (quyền người ủy quyền ∩ năng
# lực ghế, ``via="agent"``); ``prep.seats()`` ghế của module; ``prep.run(lệnh, key=…, **đầu vào)`` chạy lệnh bằng quyền ghế qua executor (hạn mức tiền: lệnh
# khai ``Module.command(spend="<ô tiền>")``; vượt ⇒ ``proposed``); ``ai.run(prep_của_ghế, …)`` tính lượt cho người ủy quyền + ngân sách model của ghế.
# 2.45: ``ctx.follow_up(việc)`` — việc dài chạy SAU commit cũng nhận ``Prep``; ở đó ``prep.run`` ghi kết quả bằng lệnh nội bộ của chính module.
type Prep = _Prep

__version__ = "2.57.0"   # 2.57: field(span=) + PeriodInput — khoảng ngày là một phần của ô Kỳ; DrillTo.dates: ô cuối tính cả ngày đó. 2.56: ui.card(refresh_s=). 2.55: ui.b_headline, ui.b_flow, ui.fold_row, ui.b_list(style="decide"), tabs.unused, tab của thẻ lên đầu thẻ. 2.54: ui.col(sort=) — khoá trong dòng dùng để sắp khi chữ hiện ra không sắp được ("Còn 12 / 300 căn"); mọi bảng sắp được theo cột ở server; ô lọc khai agent=False vẫn chỉnh được khi màn đó đang mở (trợ lý lọc tại chỗ); ui.chart_of(value=) — cột số muốn vẽ; ui.col(total=) — cột cộng được qua các dòng. 2.53: bỏ Screen(filters_side=) — bộ lọc của màn do khung chung bày. 2.52: ai.run(on_preview=) — bản xem tạm khi model đang viết. 2.51: entities.scope — pháp nhân đang lọc xem (trống = gộp); ui.b_text(folded=), ui.b_image(cover=); Screen(multi_entity=) — màn chỉ lên menu khi công ty có từ hai pháp nhân. 2.50: phân hệ tiền của giao dịch là ``transactions`` (gói góp màn giao dịch đổi từ ``accounting``); ``accounting`` là ứng dụng Kế toán bật thêm, gói lập sổ / báo cáo khai requires nó. 2.48: Pack(tagline=) và store/<khoá>/icon.webp + ảnh màn hình trong package của gói — mỗi gói là một ứng dụng (ADR 0305); ui.b_tiles(style=) thay rows=; ui.b_list(folded=). 2.47: Module(ordinary=) và m.command(auto_default=) — ai quyết phần mặc định bản mới thêm vào công ty đang chạy (ADR 0304). 2.46: bỏ ``Module.on(replaces=)`` (đổi tên bên nghe thì để bản cũ giao hết trước, barista.pending_work kiểm). 2.45: Ctx.follow_up — việc dài sau commit nhận Prep, ghi bằng lệnh nội bộ của chính module; ai.run(check=) + ai.ModelError, ai.catalog / ai.digest. 2.44: hợp đồng v1 cho acct.receipt_reversed, acct.invoice_recorded (0282). 2.43: đổi tên, chuyển, xoá thư mục mở cho khung gói (0303). 2.42: quyền thư mục và bản xem (0303). 2.41: Module.document(managed=), vòng đời và thư mục nhóm, files.put(upload_part=). 2.40: connectors.house_secret — khoá dùng chung của bản cài; print_layout.nation — quốc hiệu giữa trang; khung của gói biết góc trên trái đã có nút tới đâu (barista.theme › corner). 2.38: flow.source_tasks (họ follow_up) — việc gói sinh ra đang ở tay ai; Module.checker(sees=) — ai thấy con số của bộ kiểm. 2.37: opt-in historical preview. 2.36: dated settings and company_settings.timeline. 2.35: skill_workflow — hỏi đáp, xem thử và duyệt cách xử lý theo loại (ADR 0300)
#                         2.34: chia sẻ tài liệu một cửa (ADR 0299) — Module.document(loại, nhãn, copy=) + DocumentFind; Module.app_ui(uses=) cho khung gọi thao tác chia sẻ của lõi; ui.b_frame(start=) dữ liệu mở đầu của khung, khung nhờ mở hộp Chia sẻ chung bằng barista.share; sự kiện core.document_opened (người ngoài mở lần đầu; tài liệu khai customer= thì kèm khách); DocumentFind.where / order / args lọc loại tệp, kệ và trang tiếp ngay ở câu SQL; hàng tài liệu trả thêm group (kệ), state (nhãn hiệu lực), hold (vì sao chưa ra ngoài được); Screen(replaces=) màn này thay màn cũ trên Web; Pack(starter=True) công ty mới có sẵn. 2.33: họ identity thêm parties.family_by_contact — tra chỉ đọc một liên hệ đã xác minh là ai, đang giám hộ ai (ADR 0298). 2.32: barista.api.one_time_code — mã đăng nhập một lần qua email cho người ngoài công ty (phụ huynh, học viên, khách); files.put / read / signed_url / release chạy được trong phiên link (ADR 0298). 2.31: gói "project" (Dự án) — các thao tác dự án của flow chỉ có khi công ty bật gói; ui.tl_group nhận done (số việc đã xong của nhóm); khối thẻ "project"; flow.plan nhận tệp — ADR 0297. 2.30: flow.create_task và flow.propose_plan nhận milestone (mốc nghiệm thu, chỉ xong khi có người ký) và side (bên thực hiện của kế hoạch làm cùng đối tác) — ADR 0296. 2.29: hợp đồng đọc sổ cái thêm detail=True (khách + hạn của dòng phải thu, tài khoản ngân hàng của dòng tiền gửi — 0295); điểm cắm acct.period_lock_guard: gói lập sổ báo lỗi trước khi khoá kỳ; acct.place nhận bank_account. 2.28: flow.subject_task trả thêm due_on — nơi sinh ra việc hiện đúng hạn đang có của việc, không chép. 2.27: ui.table(open=ui.row_open(truy vấn, {ô: cột})) — bấm một dòng mở trang khác; truy vấn acct.entry: bút toán và hồ sơ đã sinh ra nó. 2.26: ui.card(export=True) — thẻ nhiều bảng xuất MỘT tệp Excel, mỗi bảng một trang tính. 2.25: Module.dataset(rows=SourceRows(…)) — truy vấn <module>.ds_<tên>_rows mở đúng các dòng gốc tạo nên một con số, lọc kiểu gì cũng mở được. 2.24: ai.image — một ảnh AI vẽ cho gói (công tắc AI, hạn mức, sổ lượt dùng như ai.run); ai.run(timeout_s=) — hạn một lần gọi model, trước đây không có; khung giao diện riêng của gói được phóng toàn màn hình và được báo sáng / tối (barista.theme). 2.23: điểm cắm schedule.day_notes — gói góp chữ nhỏ dưới mỗi ngày của màn Lịch (vd ngày âm). 2.22: kết nối CÁ NHÂN (ADR 0293) — Connector.personal / page / about / logo, Delivery.person_id, connectors.take / drop; links.issue(renew=True) + links.current; bước chuẩn bị (prepare=) tính zone() / today() theo múi giờ công ty; họ external_docs (ADR 0291): kb.sync_external nhận source / url và body trống = giữ chữ đang có, kb.drop_external, admin.sync_groups; Ctx.job_on(việc nền); Connector.remove_command — gói phải dọn thứ đã chép về thì tự giữ nút gỡ kết nối; field(secret=True) — khoá dán vào form không vào nhật ký, không qua phiếu duyệt; connectors.human_errors() — lỗi hệ ngoài ở bước chuẩn bị chỉ đọc thành câu cho người bấm; docread.read_free_apart — đọc tệp ở tiến trình riêng có hạn giờ. 2.21: ai.run(tools=, max_requests=) — gói đưa hàm công cụ cho model tự gọi (chạy bằng quyền người gọi), lõi giới hạn số lượt và đo cả lượt; vượt ⇒ Invalid. 2.20: ai.run(thinking="low" | "medium" | "high") — mức nghĩ của model cho lượt của gói (trống = mặc định nhà cung cấp, như cũ). 2.19: pydantic-ai 2.82 — Agent dựng qua barista.agent.llm.make_agent (thử lại / chuyển dự phòng là capability: RetryOnModelErrors + ModelFallback; Agent dựng tay mất thử lại, test_meta chặn cả trong gói); trợ lý nạp nhóm / thiết lập / kỹ năng bằng load_capability (nhom_<module> / thiet_lap / ky_nang_<khoá>) thay core.open_group / core.open_setup / core.use_skill. 2.18: onboard.Converter(review_groups). 2.17: onboard.Converter(required_settings, review_actions). 2.16: acct.payable_states(include_requests=), kiểm mức và phiên bản payment_limit của nguồn khi trình và lập chi. 2.15: onboard.load(before_finish=) kiểm tra sau khi ghi dữ liệu, trước khi đóng lượt. 2.14: onboard.load(scope=) + onboard.Metric(required=) — chỉ lượt toàn bộ đủ chỉ số bắt buộc tính vào điều kiện chuyển. 2.13: Ctx.historical_subjects cho bên nhận sự kiện. 2.12: acct.payable_states trả khấu trừ, cấn ứng, căn cứ hóa đơn và thu hồi khi giảm nghĩa vụ. acct.defer_complex_void kiểm tra trước khi hủy. 2.11: acct.match_payable_invoice tìm nghĩa vụ của gói nguồn theo MST hai bên và tiền gốc. 2.10: acct.attach_payable_invoice và phần GTGT tách khỏi quyền hưởng ở acct.payable_states. 2.9: acct.receipt_months trả biến động thực thu chưa thuế theo tháng. 2.8: Ctx.request_approval(preview=) — thẻ phiếu do module xin có tiêu đề / người nhận / mọi cảnh báo; acct.payable_states trả no_account; papers.field_extra trả blocked cho một phần của hồ sơ (ADR 0289). 2.7: acct.receivables_for trả invoiced — từng dòng hoá đơn còn hiệu lực {on, base_vnd} (ADR 0286, báo cáo "đã xuất hoá đơn" theo ngày từng hoá đơn). 2.6: hoá đơn một nguồn (ADR 0286) — acct.record_invoice gom nhiều khoản / ghi thuế theo chứng từ; acct.receivables_for + acct.receipt_facts trả vat_vnd / paid_net_vnd, invoice_no là các số còn hiệu lực; issue_vat_invoice / cancel_vat_invoice / adjust_vat_invoice ⇒ record_invoice / cancel_invoice / adjust_invoice. 2.5: Module.query(prepare=…) nhận Prep khi hàm khai kiểu Prep. 2.4: ghế agent thay mặt người ủy quyền (ADR 0284 lát 1) — Module.seat (mẫu ghế), Module.command(spend=, outcome=), Prep.for_seat / seats / run; ai.run nhận Prep của ghế · 2.3: khung giao diện riêng có hộp cát của gói — Module.app_ui + ui.b_frame + /v1/app-frames + /v1/app-bridge (ADR 0283) · 2.2: hợp đồng sự kiện — EventPayload + Module.event(version=, trigger=) + Module.on(version=, reads=) (ADR 0282) · 2.1: Screen(tab_of=, tab=) gộp màn thành tab (rà màn 06/12) · 1.4: Module.command(import_rows=…) (0151) · 1.5: business_calendar.holidays; Hours(off=…) ngày nghỉ trong đồng hồ giờ làm việc (0152)
#                         1.7: gộp ba nhánh cùng mang 1.6 — regulations.declare / compare / known_codes (0154) · Module.inbound (webhook VÀO từ nhà cung cấp) · Pack(records=…) cấu hình mặc định qua lệnh của module sở hữu (0153)
#                              · Module.consumes nhận thêm họ outreach / doc_read / paper_draft — dịch vụ lõi mở cho gói ngoài (0155)
#                         1.8: NeedsConfirmation — lệnh tự biết việc trợ lý định làm chạm lịch / dữ liệu của NGƯỜI KHÁC ⇒ cả lệnh thành thẻ đề xuất (0158)
#                         1.9: tenancy (công ty khách của công ty dịch vụ) · họ receivable / remittance / follow_up mở cho gói ngoài (doc_read thêm kb.mentions)
#                              · Role(suggest=, showcase=) câu gợi ý của vai do gói khai — ba gói rời lõi (0155)
#                         1.10: Pack(hints=) + Hints — gói góp câu gợi ý / câu xuyên module cho vai của gói KHÁC (lõi không viết cứng câu của ngành)
#                         1.11: Module.titles — gói cung cấp chức danh hiện tại theo người (nhãn màn chọn vai; lõi không đọc bảng của gói)
#                         1.12: zone / zone_label / day_start / day_of — MÚI GIỜ CÔNG TY (0169). ``VN`` còn giữ nhưng chỉ nghĩa là múi của LUẬT Việt Nam;
#                              ngày / giờ / hiển thị của công ty dùng ``zone()``
#                         1.13: inbound.verify_inbound — một cách kiểm chữ ký / khoá / giờ ký cho cửa webhook VÀO (0172) · metrics.run(at=…) mốc
#                              timestamptz lọc kỳ bằng khoảng trên cột (dùng được chỉ mục)
#                         1.14: Ctx.historical — lệnh / bên nghe đang chạy trong một lần nạp lịch sử từ hệ khác (0185); gói chỉ đọc, lõi đặt
#                         1.15: họ thao tác mở identity / consent / booking / work_log / call_log (gói khai m.consumes) · regulations.declare(root=…)
#                              bộ quy định đi cùng gói — hai gói nữa rời lõi (0155 đợt ba)
#                         1.16: họ thao tác mở settlement / placement / ledger_ref / structure / lead_conversion / company_figures; họ receivable / identity /
#                              follow_up / paper_draft nhận thêm thao tác — lõi thôi nêu tên module của gói ngành trong callers= (0186)
#                         1.17: ledger.declare(mechanism=…) — gói tự đánh dấu tài khoản cơ chế của mình (không vào danh mục khoản thu / chi), 0189
#                         1.18: lead_labels (SOURCES / CONTACT_KIND) — bộ mã của form thêm lead cho gói ngành có form chuyển dòng cho crm.create_lead; · 1.21: parse_phone (0197) nhận số quốc tế khi nói rõ (+ / 00) ⇒ dạng E.164, đổi đầu số di động cũ 11 chữ số sang mới, thêm số 0 đầu cho 9 chữ số di động;
#                              Bất động sản + Hoa hồng rời lõi (0191)
#                         1.19: Role(ai_tier=…) — hạng trợ lý AI mặc định của vai do gói khai (model, hạn mức theo người, giọng nói — ADR 0193)
#                         1.22: Module.command(prepare=…) + Prep — bước gọi mạng / model NGOÀI giao dịch trước handler; ai.run nhận Prep (ADR 0200)
#                         1.20: skill(…) — KỸ NĂNG TRỢ LÝ mặc định của gói (dòng cho ``Pack(records=…)``; nội dung kiểm lúc nạp, cài qua install_defaults — 0198)
#                         1.23: parse_phone trả E.164 cho MỌI số (số Việt Nam ``+84…``, không còn ``0…``) + phone_display (chữ theo quốc gia công ty) + phone_search
#                         1.26: Screen(row_click=…) — bấm MỘT lần vào dòng mở chi tiết ("open") / nút mặc định của dòng (12/11/2026)
#                              (chữ số để tìm, người gõ ``09…``) — 0199. Gói lưu SĐT phải đổi khoá đã lưu bằng migration của gói.
#                         1.24: plug ``crm.offering`` có thể trả ``lead_routing`` (bool) — tắt ⇒ leadflow không tự chia lead của [[offering|l]] đó, lead vẫn vào và
#                              nằm Lead chờ chia (lý do ``paused``); không trả ⇒ coi là bật.
#                         1.25: chia lead theo KẾ HOẠCH chiến dịch (0204, migration bảo trì crm/084): leadflow.set_rule / set_member nhận ``plan_code``;
#                              plug ``crm.campaign`` trả ``plan_code``. Gói diễn tập nâng cấp phải kê crm/084.
#                         1.27: họ company_figures nhận thêm ``mkt.ad_results`` — kết quả quảng cáo của một kỳ tuỳ ý (chiến dịch + quảng cáo, độ tin cậy, kết quả bán
#                              qua ``crm.lead_outcome``); ``mkt.export_campaigns`` thêm ``budget_vnd`` (gói kết nối Meta — ADR 0208)
#                         1.28: lead nhớ MẪU quảng cáo (0210, migration crm/085 — không bảo trì): plug ``crm.campaign`` nhận thêm ``ad_code`` (gói tự cài
#                              điểm cắm này phải thêm trường — Input cấm trường lạ) và trả thêm ``ad_id``; ``leadflow.intake`` / ``crm.create_lead`` nhận
#                              ``ad_code``; ``crm.leads.ad_id``. Gói diễn tập nâng cấp phải kê crm/085.
#                         1.29: ĐIỀU KHIỂN QUẢNG CÁO không phụ thuộc kênh ở lõi (0209, migration marketing/084 — không bảo trì): ``Prep.plugs`` (hỏi điểm cắm
#                              của chính module NGOÀI giao dịch của lệnh); điểm cắm ``mkt.ad_objects`` / ``mkt.ad_apply`` / ``mkt.ad_convert`` cho gói kênh
#                              quảng cáo; họ company_figures nhận ``mkt.fx_rates``; họ lead_conversion nhận ``crm.record_lead_outcome`` (gói ghi kết quả bán
#                              báo lead đã ký ⇒ sự kiện ``crm.lead_outcome_recorded``); ``mkt.ad_results`` thêm trường theo quảng cáo (lead / lead chất lượng /
#                              kết quả bán của lead biết mẫu) + tên / trạng thái / ``with_ad`` theo chiến dịch; sự kiện ``mkt.ad_changed`` sau mỗi lần đổi trên kênh.
#                         1.30: họ settlement — ``acct.recognize_payable`` nhận ``due_on`` tuỳ chọn (ngày đến hạn chi, chỉ để Dòng tiền dự phóng xếp
#                              tháng; không đổi số, không vào khoá chống lặp khi trống — 0211, migration finance/074 không bảo trì); dòng của
#                              ``<module>.cashflow_lines`` trả thêm ``note`` tuỳ chọn. Gói diễn tập nâng cấp phải kê finance/074.
#                         1.31: nhận form lead quảng cáo thẳng từ kênh (0216, 0208 §0.3.0 — không migration): ``Module.inbound(verify=)`` cửa GET kiểm địa chỉ
#                              webhook (Meta ``hub.challenge``, chữ trơn); ``prepare=`` cho lệnh nội bộ là VÒNG QUÉT (gọi nhà cung cấp ngoài giao dịch);
#                              ``Ctx.call_record_only`` (gọi lồng ở chế độ chỉ ghi nhận — 0185 / 0207); họ company_figures nhận ``leadflow.external_lead_days``.
#                         1.33: ``menu_pages(phân hệ)`` — trang khai tĩnh của một phân hệ theo thứ tự menu (chốt tháng của Báo cáo quản trị chụp từng trang — 0213,
#                              migration mgmt/001 không bảo trì). (1.32 do phiên khác giữ chỗ.)
#                         1.35: ``Module.command(consistent=True)`` — cả lệnh đọc MỘT ảnh dữ liệu (REPEATABLE READ, đặt ở câu đầu giao dịch); xung đột ghi
#                              (SerializationFailure) ⇒ ``conflict`` "thử lại". Cho lệnh đọc nhiều ghi ít bản ghi MỚI (chốt tháng 0213).
#                         1.36: gói hàng hoá (0217, migration finance/075 — không bảo trì): họ thao tác mở ``journal`` — ``acct.post_entry`` bút toán KHÔNG
#                              dùng tiền giữa các tài khoản cố định do CHÍNH gói gọi khai (tiền tố inventory / expense / revenue / payable; đảo = ``reverses_ref`` + ``reverses_source`` cùng module);
#                              ``acct.settle_line`` — MỘT dòng sao kê = nhiều khoản phải thu − khấu trừ của bên trả (phí, tiền đã hoàn khách) vào tài khoản chi phí /
#                              phải trả của gói của bảng kê, chạy bằng QUYỀN NGƯỜI BẤM (``ctx.call`` / ``call_as``), không mở cho quyền hệ thống. Gói diễn tập nâng
#                              cấp phải kê finance/075.
#                         1.37: ``Module.plug(prepare=)`` — phần cắm gọi nhà cung cấp NGOÀI mọi giao dịch (không giữ kết nối) khi module chủ hỏi qua
#                              ``Prep.plugs``; vòng gửi quảng cáo ``mkt.dispatch_ad_changes`` / ``send_ad_conversions`` gọi kênh ở bước chuẩn bị (0209).
#                         1.38: ngân sách so với thực tế (0219 — không migration): họ company_figures nhận ``acct.ledger_month_totals`` (phát sinh SỔ CÁI theo
#                              pháp nhân × tháng ngày hạch toán × tài khoản doanh thu / chi phí × đối tượng chi phí — phần chi phí của phiếu chia theo dòng phiếu, còn
#                              lại là đối tượng trống, cộng lại = sổ cái); họ ledger_ref nhận ``acct.pnl_account`` (mã tài khoản / mục khoản thu chi ⇒ tài khoản) và
#                              ``acct.cost_object`` (một đối tượng tập hợp chi phí). (1.38 do phiên khác giữ chỗ.)
#                         1.40: ``Ratio(nhãn, tử, mẫu, fmt)`` — chỉ số TỶ LỆ của tập dữ liệu (0220): tổng tử ÷ tổng mẫu ở mỗi nhóm và ô tổng, mẫu 0 ⇒ trống.
#                         1.42: ``Module.dataset(coverage=)`` — độ phủ của tập (``complete_through`` / ``reliable_from``); trang tập dữ liệu + mọi khối
#                              dashboard thêm trường ``source`` (nguồn, phạm vi, số đủ tới ngày, cảnh báo — 0220). (1.41 bỏ.)
#                         1.43: bộ công cụ trợ lý theo vai (0218, migration base/088 — không bảo trì): ``Role(tools=…)`` — nhóm (khoá module) / thao tác
#                              trợ lý của vai mang sẵn mỗi lượt; ``Pack(tools={vai: …})`` — gói góp nhóm / thao tác CỦA MÌNH vào bộ của vai gói khác.
#                              Cài qua ``admin.install_defaults`` (chỉ thêm), công ty sửa trong app. Không cấp quyền.
#                         1.44: ``business_calendar.non_working(lịch, từ, đến)`` — ngày nghỉ (cuối tuần / lễ) để tô bóng dòng thời gian kế hoạch (0222; khối ``timeline`` +
#                              ``ui.views(timeline=)`` ở kernel.ui, không phải bề mặt gói). Migration base/089 — thêm cột, không bảo trì.
#                         1.45: ``brochure`` — công thức tờ giới thiệu soạn từ dữ liệu cho điểm cắm ``compose.brochure`` của Soạn với AI (0224); ``web.public_url`` — địa chỉ công khai của core cho link gửi khách; không migration bảo trì
#                         1.46: ``ImportKey`` + ``Module.command(import_key=)`` — khoá tự nhiên của lệnh nhập Excel: màn nhập tự khớp cột (0226) báo dòng "thêm mới / cập nhật / trùng"; migration base/091 (core.import_mappings — ánh xạ cột nhớ theo công ty), không bảo trì
#                         1.47: ``convert`` (``to_pdf`` / ``Unavailable``) — đổi file văn phòng sang PDF để xem, cho gói ngoài nền (gói Văn bản Word — 0227).
#                         1.48: ``ImportTable`` + ``Module.command(import_table=)`` — lệnh nhập Excel nhận CẢ BẢNG làm một lần gọi (nhập kế hoạch vào Gantt — 0222); migration base/092
#                         1.49: ``field(kind="time" | "month")`` — ô giờ "HH:MM" / tháng "YYYY-MM": app vẽ ô chọn giờ / tháng (không gõ chữ); giá trị vẫn là chuỗi, không migration. App chưa biết kiểu ⇒ ô chữ
#                         1.50: trường tuỳ biến theo công ty (0060 lát 1) — ``Module.extensible(đối tượng, nhãn)`` + ``Module.command(extra=đối tượng)`` (input có ô
#                               ``extra: dict``; lõi gộp ô phẳng ``x_<khoá>`` và kiểm kiểu ở executor), ``extra_fields.shown`` (chữ hiện trên thẻ).
#                         1.51: ``findings`` — gói / module góp phát hiện cho Báo cáo chạy song song (0230): ``finding`` / ``unmeasured`` (chưa đo được ⇒ không số, không 0) / ``metric`` /
#                              ``impact_money`` / ``impact_count`` + chữ số kiểu Việt; truy vấn nội bộ ``<module>.findings_report``. Chỉ đọc, không migration.
#                         1.52: ``docread`` — đọc tài liệu / OCR (0232): ``read`` → ``Doc`` (chữ, bảng, ảnh, phương pháp từng trang, số đo, thông báo), ``read_images``, ``extract_images``, ``read_free``.
#                              Model, trần trang / token, công tắc là hồ sơ của công ty do nhà vận hành đặt — gói chỉ nêu mục đích.
#                         1.53: ``Pack(kind="company")`` — gói RIÊNG của một công ty (ADR 0233 D): không là mặc định của bản cài, không lên chợ / danh mục gói,
#                               công ty không được cấp quyền thì không thấy / không bật được; còn lại như mọi gói (chỉ thêm, chỉ dùng ``barista.api``).
#                         1.54: họ ``receivable`` (chỉ thêm, không migration): ``acct.receipt_facts`` nhận ``before`` (đã thu tính tới trước một ngày — mốc
#                               cắt kỳ chi) và trả thêm ``category`` / ``last_received_on``; ``acct.receivables_for`` trả thêm ``category`` (mục khoản thu).
#                         1.55: ``ui.b_later(query, input, title=)`` — khối TẢI SAU: thẻ về trước với phần nhanh, app đỡ được tự tải phần nặng theo thứ tự khối;
#                              bên gọi khác nhận thẻ đã ghép đủ (executor mở khối). Chỉ thêm, không migration.
#                         1.56: nạp lịch sử ghi đúng ngày (0185): họ ``settlement`` — ``acct.recognize_recovery`` / ``release_recovery`` / ``void_payables``
#                              nhận ``on`` (ngày hạch toán, không sau hôm nay); họ ``receivable`` — ``acct.void_receivables`` nhận ``on`` (ngày huỷ),
#                              ``acct.receipt_facts`` trả thêm ``last_reversed_on`` (ngày đảo phiếu thu gần nhất). Chỉ thêm, không migration.
#                         1.57: ``InfoGroup`` + ``Pack(info_groups=…)`` — gói khai NHÓM THÔNG TIN NHẠY CẢM (nhãn, tài nguyên quyền, nơi quyền được thực thi,
#                               phạm vi hỗ trợ) cho màn "Ai thấy thông tin gì" (ADR 0239 phần 3); ``Question`` + ``Pack(questions=…)`` — câu hỏi cấu hình khi đưa
#                               công ty vào dùng (câu nghiệp vụ, lựa chọn, mặc định + lý do, ai quyết, lệnh ghi) cho người và agent cấu hình cùng đọc. Màn đọc / ghi ``core.grants`` — không bảng quyền thứ hai.
#                               Gói khai nhóm cần lõi ≥ 1.57 (lõi cũ không nhận tham số) ⇒ ``requires-core`` của gói nâng theo.
#                         1.58: ``SearchTerms`` — khớp có dấu / không dấu theo từng từ + xếp hạng (đúng mã → đầu chuỗi → đầu từ → chứa) cho nguồn tìm ⌘K
#                              và ô lọc danh sách; ``Module.search(more=)`` dòng "xem tất cả" mở màn danh sách đã lọc (0087, base/097 ``core.vn_fold``)
#                         1.59: QUYỀN THEO KHỐI (lớp 3, ADR 0239 bổ sung): ``ui.col / kpi / field / section / line / b_*(…, needs=)`` + ``ui.gated`` / ``ui.need`` —
#                               khối / ô số / cột / chuỗi / mục khai nhóm thông tin (khoá ``InfoGroup`` hoặc tài nguyên, ``:phạm vi`` tuỳ chọn); cửa ra của executor
#                               bỏ phần người xem thiếu quyền + giá trị cột trong từng dòng (web, app, trợ lý, Excel, bản chốt). ``Ctx.sees(needs)`` (khỏi tính phần
#                               sẽ bị bỏ). ``Module.query(info=…)``: nhóm thông tin truy vấn có thể chứa — màn "Ai thấy thông tin gì" liệt kê màn theo đó.
#                               Gói dùng ``needs=`` cần lõi ≥ 1.59 (lõi cũ báo lỗi tham số lạ lúc nạp, không lặng lẽ hiện hết) ⇒ ``requires-core`` nâng theo.
#                         1.60: ``ui.part(khoá, hàm, title=)`` — phần tải sau trong CÙNG truy vấn (web tải từng phần theo thứ tự khối, ``?part=``); trang phía server
#                              ``ui.paging()`` / ``ui.table(paged_total=)`` / ``ui.slice_page`` (``?limit=&offset=``, ``paging`` {offset, limit, total, complete}). Chỉ thêm.
#                         1.61: LỚP VẼ FORM (agent form D): ``field(options_args={tham_số: trường})`` — ô chọn phụ thuộc ô khác (tải lại + xoá khi ô kia đổi); truy vấn chọn nhận
#                              ``q`` / ``limit`` (``OptionsIn``) và trả thêm ``hint`` (``ui.options(hint=)``) cho ô chọn có tìm. Chỉ thêm — truy vấn chọn cũ chạy như trước.
#                         1.62: ``code_from_name`` / ``snake_from_name`` — mã máy đặt từ TÊN (0225: form không bắt gõ mã / khoá; rà form nhóm A 18/11/2026) — chỉ thêm
#                         1.63: ``Screen(feature=<khoá Module.setting>)`` — NGHIỆP VỤ CÔNG TY CÓ DÙNG: công ty tắt công tắc ⇒ màn không lên menu / bàn việc của vai nào
#                         1.64: họ mở ``sale_source`` — gói ngành báo một lần bán cho gói năng lực trả theo doanh số (hoa hồng) mà hai gói không nêu tên nhau — chỉ thêm
#                              (19/11/2026; lõi ``acct`` / ``mkt`` + gói ngành dùng). Chỉ thêm — màn không khai ``feature`` như trước.
#                         1.65: ``barista.api.connectors`` + ``Module.connector`` — KHUNG KẾT NỐI CHUNG (ADR 0244): bộ nối (``Connector``: check / pull / webhook), lệnh nhận
#                              từng mục, lưu / mở kết nối (họ mở ``connector``); lõi giữ kết nối, khoá mã hoá, lịch kéo, cửa webhook, màn "Kết nối ngoài". Chỉ thêm.
#                         1.66: webhook CHUNG theo bộ nối — ``Connector.shared_hook`` + ``claims`` / ``shared_check`` / ``shared_verify`` / ``route_keys``, ``Batch.claimed``; cửa ``/v1/hooks/shared/<bộ nối>`` chỉ đánh thức kết nối sở hữu khoá đã xác minh (Meta: một webhook / app) — chỉ thêm
#                         1.67: ``web.app_url(path)`` — địa chỉ web của bản cài; trang web chung ``/oauth/<module>`` (nhà cung cấp OAuth trả về ⇒ gọi ``<module>.finish_<…>`` bằng quyền người đang đăng nhập — gói không cần đường công khai) — chỉ thêm
#                         1.68: họ mở ``ledger_read`` (0245) — ``acct.ledger_lines`` (dòng bút toán theo kỳ, trang đủ bút toán) và ``acct.ledger_balances`` (số dư tại một ngày): gói kế toán đọc sổ cái chi tiết không qua màn xuất MISA — chỉ thêm, không migration
#                         1.69 (ADR 0246 — chung số với phiên tự động hoá; phần LỊCH SỬ THAY ĐỔI): ``Module.tracks(loại, trường, nhãn, fmt=, choices=, needs=, empty=)``
#                              khai trường có lịch sử của đối tượng CỦA CHÍNH module; ``Ctx.track(loại, id, trường, cũ, mới)`` ghi trong cùng giao dịch (nạp lịch sử ⇒ im);
#                              ``history.block(ctx, loại, id)`` khối "Lịch sử thay đổi" cho thẻ; truy vấn ``core.history`` (trợ lý). Migration base/102 — bảng mới, không bảo trì.
#                         1.69: (ADR 0246, luật tự động) ``Module.date_source`` + ``DateIn`` — nguồn ngày cho luật theo thời gian ("N ngày trước / sau <ngày> của bản ghi") · ``Module.trigger(ids=, owner=)`` khoá mã làm đầu vào lệnh + người phụ trách bản ghi · ``Module.command(auto=True)`` lệnh luật tự động được chạy — chỉ thêm
#                         1.70: (bổ sung ADR 0245) họ ``ledger_read`` trả ``snapshot = {token, journals, mapping}`` và nhận ``snapshot=`` — sổ hoặc bảng Ánh xạ tài khoản đổi giữa
#                              các lần đọc của một báo cáo (token chung cho dòng + số dư cùng pháp nhân) ⇒ Conflict (gói không ghép hai trạng thái); gói lưu snapshot cùng báo cáo đã duyệt để biết ánh xạ đổi sau duyệt.
#                         1.71: ``Module.query(creates="<module>.<lệnh>")`` — truy vấn chọn khai lệnh tạo thêm một mục; form gửi ``options_create`` cho người có quyền lệnh đó, ô chọn rỗng hiện "Tạo mới" — chỉ thêm, không migration
#                         1.72 (ADR 0249 lát 1 — chung số với phiên lát 2; phần TỆP CỦA HỒ SƠ): ``Module.record_files(loại, labels=)`` khai đối tượng CỦA CHÍNH module nhận
#                              tệp gắn vào; ``record_files.block(ctx, loại, id)`` khối "Tệp" cho thẻ; lệnh ``core.attach_file`` / ``core.remove_file``, truy vấn ``core.files_of``.
#                              ``files.grant`` (đổi tên từ ``grant_copy``, chưa công bố) + ``files.adopt`` — một tệp nhiều chỗ dùng, không chép; ``files.copy`` (bản độc lập);
#                              ``files.sniff`` / ``clean_name`` / ``ACCEPTED`` / ``MEDIA`` / ``kind_label`` / ``size_text`` — loại tệp nhận được một nơi quyết. Migration base/105, 106 — chỉ thêm, không bảo trì.
#                         1.72: (ADR 0250) ``Module.command(intent=(ô, …))`` — form theo ý định: form hỏi trước các ô này + "Mô tả / thả file", "Soạn giúp" (``core.draft_input``) soạn phần còn lại thành chip máy đoán — chỉ thêm, không migration (1.72 chung với ADR 0249)
#                         1.72 (chung với lát 1 của ADR 0249 — phần lát 2, ấn phẩm gắn hồ sơ): ``brochure.kind(…, subject=, piece=, customer=)`` — công thức nói về
#                              MỘT hồ sơ (loại ``<module>.<loại>``), làm ra loại ấn phẩm nào, có nhận khách không; điểm cắm ``compose.brochure`` thêm câu hỏi
#                              ``op="subjects"`` ⇒ ``{"subjects": [{value, label}]}`` (hồ sơ người soạn chọn được); ``brochure.recipe(…, subject_label=)``, ``template``
#                              trống = mẫu mặc định của loại. Bỏ hai bộ ``brochure.SLOTS`` / ``TEMPLATES`` (không xuất ra bề mặt, đã lệch — danh sách ở phân hệ Ấn phẩm).
#                              Migration base/107 (bảng ``admin.brand``) + compose/073 — chỉ thêm, không bảo trì.
#                         1.73: ``files.signed_url`` cho gói (link ký ≤ 60 giây, ảnh / PDF xem tại chỗ) + hai khối nền ``ui.b_image`` / ``ui.b_split`` (gói tự ghép bố cục: ảnh nguồn bên trái, dòng đọc bên phải…) — chỉ thêm, không migration
#                         1.74: SỐ TÓM TẮT cho màn tổng hợp của gói (đọc bằng quyền người xem — ``ctx.call_as_optional(…, ctx.p)``): ``health.summary``, ``leadflow.summary``, ``acct.cashflow_projection``, ``core.approvals_summary`` — cùng con số màn của module đó hiện, không dựng màn; họ ``receivable`` nhận ``acct.receivable_totals`` (tổng phải thu / đã thu theo mã gốc của nguồn gọi — ô tổng của màn danh sách trên cả tập). Chỉ thêm, không migration
#                         1.75 (ADR 0251, CHỈ THÊM): ``Module.command(basis_required=…)`` — người bấm phải nêu căn cứ đã thấy; ``ui.act(basis=…)`` nút trang mang căn cứ (app gửi lại ở ``X-Expect-Basis``); ``ui.field(open=, action=, placeholder=)`` ô trang chi tiết bấm được; ``papers.field_catalog`` nhận ``authority`` (tài nguyên thẩm quyền phát hành chứng từ của gói)
#                         1.77 (ADR 0253, CHỈ THÊM): ``Module.command(subject=(loại, ô), purpose=, effect=, irreversible=, reversible=)`` — mô tả cho NGƯỜI DUYỆT: hồ sơ nào · vì sao · hệ quả · đảo được không; lõi dựng BẢN CHẠY THỬ CHUẨN (hồ sơ · cũ → mới từ ``ctx.track`` · vì sao · đảo được) cho thẻ đề xuất, thẻ buổi sáng, phiếu duyệt, thông báo; form_spec thêm ``confirm`` / ``effect``. Migration base/109 (cột ``preview``) — chỉ thêm, không bảo trì.
#                         1.78 (ADR 0254, CHỈ THÊM): ``OpError`` lên ``barista.api`` (gói gọi ``ctx.call`` bắt chung một lớp lỗi nghiệp vụ) + họ mở ``brand`` (đọc nhận diện công ty ``admin.brand``
#                              không cần lõi khai ``callers=`` tên gói) — đi cùng việc tách Ấn phẩm ra gói ngoài. Không migration
#                         1.79 (CHỈ THÊM, rà 22/11): CỬA SOẠN CHUNG ``papers.studio`` (màn "Soạn" của phân hệ Văn bản & tài liệu) + điểm cắm ``papers.authoring``: gói khai
#                              ``@m.plug("papers.authoring", nhãn)``, đầu vào ``NoInput``, trả DANH SÁCH ô ``{title, subtitle?, module?, open: {query, input}}``; lõi bỏ (ghi log) kết quả sai
#                              hình và ẩn ô người mở không chạy được ``open.query``. Khối ``composer`` (web vẽ): mỗi mục ``kinds`` thêm ``paper`` ("deck" · "page") + ``example``,
#                              khối thêm ``default_kind`` — web không viết cứng khoá loại ấn phẩm; ``stream`` là đường luồng bắt buộc (vắng / sai ⇒ web báo lỗi).
#                              ``Module.command(prepare_writes=False)``: bước ``prepare`` CHỈ ĐỌC — thẻ đề xuất không chiếm ``running`` trước khi gọi, lỗi mạng để thẻ chờ
#                              (mặc định True: lỗi lưng chừng ⇒ cần đối soát, ADR 0200 bổ sung 22/11). Không migration
#                         1.80 (CHỈ THÊM, ADR 0251 lát 2): mẫu giấy tờ có ĐOẠN TỰ DO ``{{doan:khoá|gợi ý}}`` (một dòng riêng; agent / người lập viết qua
#                              ``papers.write_paragraph``, chưa viết thì không in) — gói khai mẫu gợi ý dùng được; ``Screen(full_frame=True)``: màn tự vẽ trọn khung làm việc
#                              trong phân hệ nhiều màn (màn đầu ⇒ vào phân hệ là vào thẳng). Migration word/002 (cột chat) — chỉ thêm, không bảo trì
#                         1.81 (CHỈ THÊM): ``Screen(needs_plug="<module>.<điểm>")`` — màn chỉ lên menu khi một gói ĐANG BẬT cắm vào điểm đó (Soạn thảo cần
#                              trình soạn văn bản mới ``papers.studio_doc`` — gói Word); gói tắt ⇒ màn ẩn, phân hệ mở như thường. Không migration
#                         1.82 (CHỈ THÊM, ADR 0255 lát 1): ``Pack(rail={vai: (phân hệ…)})`` — phân hệ hiện sẵn trên thanh bên trái theo vai (gói khai cho vai của mình
#                              hoặc của gói khác, như ``pins``; tối đa 6; công ty đổi được, người ghim thêm được). Manifest thêm ``rail`` + ``workspaces[].pinned``;
#                              ``core.pin`` / ``core.unpin`` nhận khoá trống = ghim cả PHÂN HỆ (migration base/111 nới CHECK, không bảo trì)
#                         1.83 (ADR 0256 — bề mặt Python không đổi; số tăng để gói khai được "cần lõi có cơ cấu đội một nguồn"): đội và trưởng đội theo ngày
#                              ghi ở lõi — thao tác ``admin.set_team_lead`` / ``admin.set_team_since``; ``hr.set_team_head`` bỏ, ``hr.set_assignment`` chỉ còn
#                              người quản lý trực tiếp (không ``team_code``). Dữ liệu mẫu / test của gói ghi cơ cấu qua hai thao tác mới
#                         1.84 (ADR 0258 — bề mặt Python không đổi): thủ tục DB ``core.tenant_fks(schemas)`` — migration của gói gọi cho schema của mình để
#                              khoá ngoại giữa hai bảng cùng mang ``tenant_id`` mang cả ``tenant_id``; ``tests/test_meta.py`` chặn khoá ngoại thiếu
#                         1.85 (ADR 0262): ``docread.register`` / ``ExternalReader`` / ``Reader`` / ``Request`` — GÓI khai bộ đọc (OCR trên máy, dịch vụ tài liệu);
#                              công ty chọn bộ đọc bằng hồ sơ đọc theo mục đích (chuỗi), không đổi gói nghiệp vụ. Tên trùng bộ đã có ⇒ từ chối
#                              + ``Module.command(upload="pdf,xml,jpg")``: lệnh NHẬN TỆP — nút chọn / thả nhiều tệp, mỗi tệp một lượt ``POST /v1/uploads/<lệnh>``
#                              (nội dung ở ``ctx.files["file"]``, đầu vào có filename / size / sha256); thay route tệp riêng từng module
#                         1.86 (CHỈ THÊM, ADR 0263): ĐƯA CÔNG TY VÀO DÙNG — ``onboard`` (hợp đồng bộ chuyển dữ liệu hệ cũ: ``Entity`` / ``Metric`` / ``Converter`` /
#                              ``Problem`` + bộ chạy ``load`` — lệnh qua executor ``historical=True``, sổ mã gốc + dấu vân tay, đối chiếu có ngưỡng);
#                              ``Module.cutover(step, label, order=, resource=, why=)`` + ``CutoverIn`` (bước ngày chuyển gói tự khai — ``onboard.go_live`` chạy theo thứ tự);
#                              ``Pack(onboard_steps=…)`` + ``OnboardStep`` (việc của gói trong danh sách 7 chặng). Migration base/116 (schema onboard) — chỉ thêm
#                              + ``Module.config(key, label, read=, write=, order=, match=, mutable=)`` (ADR 0263 C — tài nguyên cấu hình gói tự khai cho gói cấu hình
#                              công ty ``admin.export_config`` / ``admin.import_config``: truy vấn đọc trả mục ở dạng đầu vào của lệnh ghi sẵn có). Migration
#                              base/117 (bảng ``admin.config_bundles`` giữ tệp đã tải lên + luật duyệt ``admin.import_config``) — chỉ thêm
#                         1.87 (CHỈ THÊM, ADR 0269 / 0060): TRƯỜNG RIÊNG công ty cho đối tượng của GÓI đủ vòng — ``Module.extensible(đối tượng, nhãn, kind="<module>.<loại>")``
#                              gắn loại hồ sơ để trường riêng có lịch sử; ``ctx.track_extra(đối tượng, id, extra cũ, extra mới)`` ghi mỗi trường đổi một dòng lịch sử
#                              (hiện chung khối ``history.block`` / ``core.history``, nhãn theo công ty); ``extra_fields.search_cols(fields, đối tượng, cột)`` cho ô tìm
#                              của danh sách khớp cả trường riêng. Cách khai: docstring ``barista/api/extra_fields.py``. Không migration
#                         1.88 (CHỈ THÊM, ADR 0270 — xương sống hồ sơ). Mục A — KHOÁ HỒ SƠ trên mọi dấu vết: ``@m.command(..., subject=("<module>.<loại>", "<ô>"))``
#                              nay là khai HỒ SƠ lệnh tác động cho cả executor: ô tìm ở đầu vào, không có thì ở kết quả (lệnh tạo trả mã); loại ``"*<ô>"`` = loại nằm ở
#                              ô đầu vào (lệnh chung mọi loại hồ sơ). Executor ghi ``(subject_kind, subject_id)`` lên ``core.audit_log`` / ``core.approvals`` /
#                              ``core.proposals`` / ``core.events`` — module KHÔNG tự ghi. ``m.subject(loại, nhãn, view="<truy vấn mở thẻ>")`` ⇒ lệnh có
#                              ``shows=(truy vấn đó, ô)`` khỏi khai ``subject=``; ``m.subject(..., related=("<loại khác>", …))`` + khoá ``related`` trong kết quả thao tác
#                              đối tượng (mục B). Lệnh ghi của gói chưa khai: nêu số ở ``core_guards.json`` › ``commands_without_subject``. Migration base/126 — chỉ thêm cột
#                              Mục B — DÒNG THỜI GIAN là cơ chế lõi: ``@m.story(nhãn, resource=, kinds=)`` trên ``async (ctx, inp: StoryIn)`` góp dòng cho hồ sơ
#                              (điểm cắm chung ``core.story``); ``story.row(at, loại, tiêu đề, …)``, ``story.block(ctx, loại, id)`` khối cho thẻ, ``story.TYPES``;
#                              truy vấn ``core.story`` (chia trang theo thời điểm, lọc loại dòng, gom hồ sơ ``related``); ``story.seen(ctx, loại, id)`` hồ sơ như người gọi thấy. Không migration
#                              Mục F — KHÔNG GÌ TỰ CHẠY KHI CHƯA BẬT: ``Module.background(tên, nhãn, help=)`` khai việc nền (khoá ``<module>.<tên>``);
#                              ``@m.command(..., sweep=…, background=<khoá>)`` / ``always="<lý do>"``; ``@m.on(sự kiện, background=<khoá>)``. Mặc định TẮT ở mọi
#                              công ty (sổ ``core.background``, migration base/128) — vòng quét của gói CHƯA khai tự thành một việc nền riêng mang tên lệnh và
#                              KHÔNG chạy cho tới khi công ty bật (Quản trị › Việc tự chạy / ``operator set-background``). Test của gói dùng công ty của bộ test
#                              lõi (fixture ``demo`` bật hết); công ty test tự tạo ⇒ ``tests.conftest.background_on(tenant)``
#                         1.89 (CHỈ THÊM — rà độc lập 29/11/2026, ADR 0270 mục B) DÒNG THỜI GIAN chia trang bằng CON TRỎ ỔN ĐỊNH + lọc loại dòng TRƯỚC giới hạn:
#                              ``StoryIn`` thêm ``before_key`` / ``types`` (mặc định rỗng); ``story.row(..., key=)`` khoá ổn định của dòng; trợ giúp ``story.key(mã, tiền
#                              tố)``, ``story.after(inp, tiền tố, id=)``, ``story.wants(inp, loại…)``, ``story.page(inp, rows)``. Phần góp trả các dòng đứng sau con trỏ
#                              ``(before, before_key)``, đúng ``types``, xếp (``at`` giảm, ``key`` giảm), tối đa ``limit`` (ít hơn = đã hết). Lõi KIỂM từng lô: phần góp
#                              chưa theo hợp đồng (dòng không khoá…) vẫn NẠP được nhưng bị bỏ khỏi trang và trang báo rõ ⇒ gói có ``@m.story`` sửa phần góp và khai
#                              ``requires-core >=1.89``. Truy vấn ``core.story`` thêm ô con trỏ ``before_source`` / ``before_key`` (lối “Xem cũ hơn” mang sẵn). Không migration
#                         1.90 (CHỈ THÊM — ADR 0263 bổ sung 01/12/2026, NẠP BÙ) ``onboard.Entity(version=, adjust=, retire=)`` + ``onboard.Step``: phiên bản ánh xạ
#                              riêng từng thực thể; nguồn đổi sau khi nạp ⇒ bộ chuyển trả các bước điều chỉnh bằng lệnh có sẵn (căn cứ = đầu vào lần đồng bộ trước —
#                              sổ mã gốc nhớ, migration base/002); bản ghi nguồn đã xoá ⇒ bước gỡ. ``Report.retired``. Kèm lệnh ``acct.debit_receivable`` (tăng phải
#                              thu cùng khoản — đối xứng giấy báo có; migration finance/002).
#                         1.91 (ADR 0263 bổ sung 01/12/2026) ``onboard.Step`` nhận dạng ba phần (tên lệnh, đầu vào, SAU BƯỚC): bước không phải bước cuối của
#                              ``adjust`` / ``retire`` PHẢI khai đầu vào mô tả bản ghi ngay sau bước đó (``{}`` = không còn) — khung ghi sổ mã gốc sau từng bước,
#                              nên điều chỉnh đứt giữa chừng không để sổ lệch với thứ đang có. Bộ chuyển chỉ trả danh sách một bước: không đổi gì.
#                         1.92 (CHỈ THÊM): ``Module.record_files(loại, labels=, managed_by=(tài nguyên, hành động))`` — hồ sơ DÙNG CHUNG nhiều người chỉ xem (mặt hàng, danh mục):
#                              chỉ người có quyền đó gắn / gỡ tệp, ai thấy hồ sơ vẫn xem; không khai ⇒ luật gốc của 1.72. ``record_files.listing(ctx, loại, id)`` — tệp của hồ sơ
#                              dạng dữ liệu (tên, vai, ảnh hay không, đường tải) để thẻ của gói tự bố cục: ảnh thành ``ui.b_image``. Không migration
#                         1.93: phân hệ "settings" (Cài đặt) — gói góp màn cấu hình bằng ``m.screens("settings", …)``; giấy khuôn official chỉ đọc / nhận
#                              ``content.blocks`` (ADR 0279, migration base/005). Gói góp màn vào Cài đặt hoặc gửi ``blocks`` khai ``requires-core >= 1.93``
#                         1.94 (ADR 0279 lát 2, CHỈ THÊM): ``print_layout`` — khuôn in NĐ 30 dùng chung (đầu, tên loại, Kính gửi, khối ký). Mẫu văn bản có KHUÔN IN
#                              (``layout`` contract | official) + phần thể thức có ô (``recipient`` / ``summary`` / ``receivers``, họ tên dưới chỗ ký ``NHÃN = {{ô}}``) + DÃY SỐ
#                              (``series``: mẫu mặc định của gói dùng tiếp dãy số của loại giấy gói đã cấp); mẫu gợi ý của gói (``starters``) nhận các khoá đó.
#                              ``papers.field_catalog`` nhận ``extends: True`` — gói GÓP ô / mẫu vào loại hồ sơ của gói khác; số của ô góp qua điểm cắm mới
#                              ``papers.field_extra`` (vào ``{subject_kind, subject_id, ref, part}``, trả ``{values}`` hoặc None; đọc bằng quyền người soạn).
#                              ``papers.start_draft`` nhận ``template_key`` (nút của gói lập đúng mẫu mặc định của mình) + ``part`` (giấy cho MỘT phần của hồ sơ —
#                              vd một khoản phí trong hồ sơ; lưu ở giấy, ô góp tính đúng phần đó tới lúc cấp số). Mẫu gợi ý nhận ``replaces`` (mã mẫu mặc định
#                              cũ: cài bộ mặc định thì mẫu cũ công ty chưa sửa ngừng dùng). ``Pack(records=…)``: phần tử thứ tư tuỳ chọn = các gói khác dòng đó
#                              cần (cài khi đủ gói, lúc bật gói nào sau). ``papers.save_draft`` giữ hợp đồng vào cũ;
#                              nội dung LƯU một hình (``signers`` [{who, name}], ``handout.blocks``). Migration base/006 — CẦN BẢO TRÌ. Gói dùng các khoá mới khai
#                              ``requires-core >= 1.94``
#                         1.95 (ADR 0279 lát 3, CHỈ THÊM): ``docx_fill`` — một cửa kiểm file Word (``check`` / ``BadDocx``), dàn bài (``outline``), ô ``{{khoá}}`` của file
#                              (``tokens`` / ``problems``), điền tại chỗ (``fill``). Mẫu văn bản có thân là FILE WORD (``papers.upload_template``; giấy khuôn ``word``).
#                              Migration base/007 — chỉ thêm
#                         2.0 (ADR 0279 — ĐỔI HỢP ĐỒNG họ ``paper_draft``, một hình thân giấy): ``papers.save_draft`` chỉ còn TÀI LIỆU gói tự soạn, không cấp số —
#                              ``content.handout.blocks`` là khối viết bằng ``paper_body`` (MỚI: ``heading`` / ``para`` / ``bullet`` / ``table`` / ``check``); bỏ
#                              ``handout.sections``, bỏ ``layout`` / ``abbr`` và khuôn công văn (``signature`` / ``requester``) — giấy có số là MẪU của gói
#                              (``papers.start_draft`` + ``template_key``, có từ 1.94). Gói khai ``requires-core = ">=2.0,<3"``
#                              Thêm ``basis_token`` (ADR 0280): căn cứ của nút trên trang (``ui.act(basis=)``) cho lệnh khai ``basis=`` — trang lệnh chi của Kế toán

__all__ = [
    "VN",
    "Action",
    "Ask",
    "CheckIn",
    "Conflict",
    "Ctx",
    "CutoverIn",
    "DateIn",
    "Day",
    "Denied",
    "Desk",
    "Dim",
    "DocType",
    "DocumentFind",
    "DrillTo",
    "Event",
    "EventPayload",
    "F",
    "Flow",
    "Hints",
    "Hours",
    "ImportKey",
    "ImportTable",
    "InfoGroup",
    "Input",
    "Invalid",
    "Line",
    "Measure",
    "MetricIn",
    "Module",
    "Money",
    "NeedsConfirmation",
    "NoInput",
    "NotFound",
    "OnboardStep",
    "OpError",
    "Open",
    "OptionalPhone",
    "OptionsIn",
    "Pack",
    "Percent",
    "PeriodInput",
    "Phone",
    "Prep",
    "Principal",
    "Question",
    "Ratio",
    "Role",
    "Screen",
    "SearchIn",
    "SearchTerms",
    "SourceRows",
    "StoryIn",
    "SubjectRef",
    "WorkIn",
    "Workspace",
    "__version__",
    "add_months",
    "add_working_minutes",
    "ai",
    "basis_token",
    "brochure",
    "business_calendar",
    "can_run",
    "code_from_name",
    "company_settings",
    "connectors",
    "convert",
    "day_of",
    "day_start",
    "docread",
    "docx_fill",
    "dong",
    "entities",
    "extra_fields",
    "field",
    "files",
    "findings",
    "flagged",
    "fold",
    "history",
    "inbound",
    "kpi",
    "lead_labels",
    "ledger",
    "like",
    "line",
    "links",
    "menu_pages",
    "metrics",
    "money",
    "month_of",
    "name_key",
    "notify",
    "num",
    "onboard",
    "one_time_code",
    "paper_body",
    "parse_money",
    "parse_phone",
    "phone_display",
    "phone_search",
    "print_layout",
    "ratelimit",
    "record_files",
    "reflow",
    "regulations",
    "shown",
    "skill",
    "skill_workflow",
    "snake_from_name",
    "story",
    "tenancy",
    "today",
    "ui",
    "vnd_text",
    "vnd_words",
    "web",
    "zone",
    "zone_label",
]
