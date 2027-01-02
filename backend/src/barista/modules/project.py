"""DỰ ÁN — gói năng lực "project" (ADR 0297): một phân hệ riêng cạnh "Việc", bật tắt theo công ty.

* MỘT BẢNG VIỆC: việc trong dự án là chính ``flow.tasks`` (có ``plan_id``). Tới lượt là hiện ở "Việc của tôi" của người làm; xong ở đâu cũng là xong một việc.
* Gói này không có bảng riêng: máy dự án (``flow.plans``, mốc, dời hạn, nhập Excel, trang gửi đối tác) nằm trong module ``flow`` vì dùng chung khoá, quyền và
  lịch làm việc với bảng việc. Các thao tác đó khai ``needs=("project",)`` ⇒ công ty chưa bật gói thì không có, việc lẻ vẫn chạy như thường.
* "Dự án" là chữ có thể trùng nghĩa ở vài ngành ⇒ tên phân hệ lấy từ từ vựng công ty (khái niệm ``project``); gói ngành đặt nhãn khác bằng ``Pack(vocab=...)``.
"""

from barista.api import Action as A
from barista.api import Desk, Module, Open, Pack, Screen, Workspace
from barista.modules.flow.plans import _attn_plans

Pack("project", "Dự án",
     "Quản lý dự án nhiều bước, nhiều người: các mốc, việc đang vướng ở ai, dòng thời gian. Việc tới lượt ai thì tự hiện ở mục Việc của "
     "người đó; có trang tình hình để gửi đối tác",
     tagline="Mốc, việc đang vướng, dòng thời gian",
     kind="capability",
     rules="""- LẬP DỰ ÁN / GIAO NHIỀU VIỆC ("lên kế hoạch …", "lập dự án …", "giao cho đội … làm …"): (1) flow__assignees (XẾP HẠNG theo khối lượng, cột Đội / Vai) —
  chỉ đặt team_code khi người dùng giới hạn một đội, mục tiêu cần nhiều phòng (mở bán, sự kiện, ra mắt) thì KHÔNG lọc. Dự án mang tên một phòng vẫn
  gồm việc PHỐI HỢP mục tiêu cần ở phòng khác có trong danh sách (bán hàng: khách / tài liệu bán; hành chính: hậu cần, địa điểm; kế toán: ngân sách,
  thanh toán); phòng được nêu là phòng CHỦ TRÌ, nhận phần lớn việc. (2) Chia thành việc cụ thể THEO CHỨC NĂNG, mỗi việc MỘT người của đúng phòng (ưu
  tiên người xếp trên, không dồn một người); hạn lùi từ mốc người dùng nêu, việc chuẩn bị trước việc chạy. (3) MỘT flow__propose_plan cho cả dự án
  (team_code = phòng chủ trì; owner_email TRỐNG — code tự lấy trưởng phòng — trừ khi người dùng nêu người phụ trách) rồi DỪNG. Không bịa email, không
  chọn người ngoài danh sách; việc cần phòng KHÁC mà người hỏi không giao được ⇒ request_team = mã phòng đó (tra flow__teams; trưởng phòng đó nhận và
  chia người), không bỏ việc; việc lẻ ⇒ flow__request_team. Thiếu mốc mà không suy được ⇒ hỏi lại một câu.
- MỤC TIÊU ĐO ĐƯỢC ("đạt 50 khách … trước ngày …"): flow__metrics chọn ĐÚNG khoá chỉ số (không tự đặt công thức; không khớp ⇒ nói rõ rồi lập
  dự án thường) → flow__assignees → MỘT flow__propose_plan có goal_metric, goal_target, goal_context (mã phạm vi — vd mã [[offering|l]] — nếu người
  dùng giới hạn), mốc và các việc DẪN TỚI đích.
- LỊCH CỦA VIỆC TRONG DỰ ÁN ("bắt đầu thứ Hai", "B chờ A xong", "xếp vào giai đoạn Chuẩn bị") ⇒ flow__set_task_timing (start_on / phase / after = mã việc
  cùng dự án, lấy từ flow__plan); code chặn vòng phụ thuộc và ngày bắt đầu sau hạn. Lập dự án mới ⇒ ghi start_on / phase / after (tên việc khác,
  cách nhau ;) ngay trong flow__propose_plan.
- Dự án / mục tiêu tới đâu, có trễ không ⇒ flow__plans / flow__plan: nói đúng câu tình hình, ai đang giữ việc nào và các mốc trên thẻ — không tự tính số, không đoán ngày xong. Nhắc ⇒
  flow__remind_plan; giao lại / dời hạn MỘT việc ⇒ flow__adjust_task (người mới xếp trên trong flow__assignees, hạn không quá mốc); thêm việc ⇒
  flow__create_task với plan_id; việc lẻ đã có ⇒ flow__add_to_plan; "Chờ nghiệm thu" / huỷ / mở lại ⇒ flow__set_plan (người phụ trách quyết — trợ lý soạn đề xuất).
""")

m = Module("project", "Dự án", pack="project")
m.term("project", "Dự án", "công việc có đích và hạn chung, gồm nhiều việc của nhiều người")

m.workspace(Workspace("project", "[[project]]", "flag.fill", (
    Screen("plans", "[[project]]", "flag.fill", "flow.plans", tint="indigo", row_click="open", open=Open("flow.plan", {"plan_id": "id"}, "[[project]]"),
           full_frame=True,
           desk=Desk("watch", say=_attn_plans, menu=True, rank=125),
           actions=(A("flow.propose_plan", "Lập dự án", style="primary"), A("flow.import_plan", "Nhập từ Excel")),
           row_actions=(A("flow.set_plan", "Nghiệm thu", bind={"plan_id": "id"}, preset={"status": "done"}, when={"risk": ["review"], "close": ["yes"]}, style="primary"),),
           about="Các dự án công ty đang làm: tới đâu, ai phụ trách, việc nào vướng."),
), order=78))
