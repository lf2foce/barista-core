# Runbook 06 · Nối nguồn tài liệu ngoài (Google Drive…)

Quyết định 0016 / 0017 / 0291. Lõi giữ kho tài liệu và luật "ai đọc được"; phần nói chuyện với kho tệp ngoài nằm ở GÓI (khung kết nối: runbook 22).

## Ai đọc được tài liệu chép từ ngoài

Người đọc phải qua CẢ HAI: quyền ở nguồn (`kb.acl`, chép từ nguồn) VÀ quyền kệ trong Barista. RLS của `kb.documents` kiểm, không phải câu lệnh của trợ lý.

- `user` so với email đã xác minh của người đọc (`core.my_email()`), `group` so qua `core.identity_groups`, `domain` so phần sau `@`.
- Danh sách trống ⇒ không ai đọc được. Không khớp email ⇒ không thấy (đóng, không mở).

## Gói phải làm gì

`m.consumes("connector", "external_docs")`, khoá module = `source_kind` (lõi khai tên hiện ra ở `kb.OUTSIDE`: thêm nguồn mới thì thêm một dòng). Ba thao tác, đều chạy bằng
quyền hệ thống (`ctx.call_system`):

| Thao tác | Dùng khi | Lưu ý |
|---|---|---|
| `kb.sync_external` | tài liệu mới; đổi nội dung, tên, kệ, quyền | `body` trống = giữ chữ đang có (chỉ quyền đổi thì khỏi đọc lại tệp); `acl` ghi đè cả danh sách |
| `kb.drop_external` | tệp bị xoá, chuyển đi, không còn chia sẻ cho ai, ngắt kết nối | bỏ luôn đoạn cắt và danh sách quyền |
| `admin.sync_groups` | thành viên nhóm đổi | ghi đè từng nhóm; danh sách trống = nhóm không còn ai |

Bản chép chỉ để đọc: sửa hiệu lực, thay bản, xoá trong Barista bị từ chối; trang tài liệu có nút "Mở trong …" sang tệp gốc.

Bản chép giữ quyền của lần đọc cuối, nên không được để nó ở lại khi không còn ai đọc lại quyền:

- **Gỡ kết nối:** bộ nối khai `remove_command = "<gói>.<lệnh>"`. Màn Kết nối ngoài chung sẽ từ chối gỡ và chỉ sang lệnh đó; lệnh bỏ hết bản chép rồi mới `connectors.drop`.
- **Tắt gói:** `@m.pack_blockers()` trả lý do khi còn nguồn đang theo dõi, kể cả nguồn mới xem trước.
- **Chưa khớp thì nói chưa khớp:** Google lỗi ở một tệp, một thư mục, một nhóm thì màn không được báo "đã khớp"; giờ đối soát cuối chỉ nhích khi không còn quyền nào chờ đọc lại.
- **Không nêu tên thư mục chứa tệp** ở tài liệu: người chỉ được chia sẻ riêng tệp đó không thấy các tên ấy ở nguồn.

## Bật cho một công ty

Kết nối và chọn thư mục không tự chạy gì. Người quản trị xem trước (số tệp, tệp bỏ qua và vì sao, kệ sẽ vào) rồi mới bật từng thư mục, và bật việc nền của gói. Bắt đầu bằng một
thư mục, ba vai, kiểm thu hồi chia sẻ + chuyển thư mục + đổi thành viên nhóm (kịch bản: `tests/test_external_acl.py` và test của gói) rồi mới mở rộng.
