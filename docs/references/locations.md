# Danh mục đơn vị hành chính Việt Nam

Codex (OpenAI) · 21/12/2026

Gói nền nạp danh mục một lần cho cả bản cài. Mọi gói gọi truy vấn bằng quyền người dùng qua `ctx.call`. Hai bảng dùng chung chỉ chứa địa danh công khai. Địa chỉ giao dịch, số nhà và hồ sơ khách hàng thuộc về công ty đang xử lý nghiệp vụ.

## Tra địa chỉ

Ứng dụng đã đăng nhập gọi `POST /v1/queries/core.locations` hoặc `POST /v1/queries/core.location_changes` với tham số JSON như bên dưới. Đọc kết quả trong `output`. Ví dụ trong một gói Barista

```python
provinces = await ctx.call("core.locations")
wards = await ctx.call("core.locations", level="ward", province_code="01", q="Hoan Kiem")
current = await ctx.call("core.locations", level="ward", code="00070")
change = await ctx.call("core.location_changes", old_code="00061")
split = await ctx.call("core.location_changes", old_name="Hàng Bông", old_district="Hoàn Kiếm", old_province="Hà Nội")
```

- `core.locations` trả `items`, `has_more` và `source`. Mã là chuỗi 2 hoặc 5 chữ số. Tìm theo tiền tố tên, có hoặc không dấu. Tăng `offset` theo `limit` để duyệt các trang, mặc định 50, tối đa 100.
- `core.location_changes` tra mã cũ hoặc tên đầy đủ, trả tối đa 50 dòng. Nếu `has_more`, cần thu hẹp bằng quận huyện, tỉnh thành cũ hoặc mã cũ. Mỗi dòng ghi phạm vi chuyển và đơn vị đích. Mã cũ và mã mới có thể trùng nhau dù địa giới đã thay đổi.
- `matched` cho phép **đề xuất** khi biết mã cũ hoặc đủ ba cấp, chỉ có một đích và chuyển toàn bộ. Ví dụ phường Hàng Bạc (00061) chuyển sang phường Hoàn Kiếm (00070).
- `needs_detail` yêu cầu đối chiếu thêm. Ví dụ phường Hàng Bông (00076) chia sang Hoàn Kiếm và Cửa Nam. Cần tra địa giới cụ thể theo số nhà, tuyến đường hoặc thôn. Danh mục chưa có ranh giới bản đồ.
- `not_found` nghĩa là chưa khớp với dữ liệu và điều kiện đã nhập. Giữ lại địa chỉ gốc. Các truy vấn đều chỉ đọc.

## Nguồn và cập nhật

[Địa Chỉ Việt](https://diachiviet.com/du-lieu-mo/) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) · [bản nguồn cố định](https://github.com/HuyChuong/vietnam-administrative-units/tree/17bc7dd44aa71b1aff671664c6ccb2bd21ed5e32/data). Ba CSV giữ nguyên, kèm LICENSE và NOTICE trong `backend/src/barista/locations/vn-20260920`. Barista chọn trường, lập khoá tra cứu và nối theo mã.

Mốc dữ liệu `as_of` là 20/09/2026, ngày dựng nguồn 02/11/2026. Bảng `core.locations` có 34 tỉnh thành, 3.321 đơn vị cấp xã. Bảng `core.location_changes` có 10.618 dòng, gồm 32 dòng thiếu mã cũ. Trong 10.031 mã cũ phân biệt, 9.566 mã có một đích chuyển toàn bộ, 463 mã có nhiều đích và 2 mã có một đích kèm ghi chú riêng. Phạm vi chuyển lưu nguyên văn. Cột `reorg_resolution` là số nghị quyết sắp xếp theo nguồn, có thể có văn bản thay đổi tiếp theo. Khi dùng làm căn cứ pháp lý cần đối chiếu văn bản có hiệu lực tại ngày cần tra.

Migration `base/014_locations.sql` cùng bước nạp trong `kernel/location_seed.py` kiểm SHA-256, số dòng, đích đối chiếu và khoá ngoại trong cùng giao dịch. Khi cập nhật, thêm bản dữ liệu có ngày và migration mới. Giữ nguyên tệp nguồn cũ và quy tắc tạo khoá của phiên bản cũ để các bản cài dựng lại được. Rà riêng mã dùng lại, đơn vị chia tách và trường hợp thiếu mã. Chạy `tests/test_locations.py` trên PostgreSQL và kiểm tra dữ liệu đóng gói trong wheel trước khi phát hành.
