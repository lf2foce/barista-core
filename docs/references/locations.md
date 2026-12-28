# Danh mục đơn vị hành chính Việt Nam

Codex (OpenAI) · 21/12/2026

Gói nền nạp danh mục một lần cho cả bản cài. Mọi gói gọi truy vấn bằng quyền người dùng qua `ctx.call`. Các bảng dùng chung chỉ chứa địa danh công khai. Địa chỉ giao dịch, số nhà và hồ sơ khách hàng thuộc về công ty đang xử lý nghiệp vụ.

## Ghi địa chỉ Việt Nam mới

Dùng hai cấp hiện hành. Chọn tỉnh, thành phố qua `core.province_options`, rồi chọn xã, phường, đặc khu qua `core.ward_options` với `options_with=("province_code",)`. Khi đổi tỉnh phải chọn lại xã. Ô địa chỉ chi tiết chỉ nhập số nhà, đường, thôn, xóm. Không nhập huyện trong hồ sơ mới.

- `province_code` là mã tỉnh dạng chuỗi. `ward_ref` lấy nguyên giá trị lựa chọn hoặc trường `ref` của xã trả về từ `core.locations`. Lựa chọn gắn với phiên bản. Nếu danh mục đã đổi, yêu cầu chọn lại kể cả khi mã được dùng lại.
- Mọi gói kiểm bằng `await ctx.call("core.current_ward", province_code=province_code, ward_ref=ward_ref)` lúc ghi. Lưu mã tỉnh, mã xã, ngày danh mục trả về và địa chỉ chi tiết. Tên hiển thị lấy từ kết quả của lõi. Không gửi số nhà hay tên người vào truy vấn danh mục.
- `parties.save_address` nhận `party_id`, `kind`, `province_code`, `ward_ref` và `address` (phần chi tiết). Hồ sơ hiển thị địa chỉ đầy đủ, mã xã và mốc danh mục. Nếu địa giới đổi, hiển thị đích đối chiếu duy nhất hoặc yêu cầu rà lại. Các chứng từ đã phát hành giữ nguyên.
- Với địa chỉ từ giấy tờ, `parties.note_identity` vẫn nhận dòng gốc. Chưa đối chiếu thì để trống cả nhóm mã. Khi ghi chuẩn lần đầu, giữ địa chỉ cũ trong `original_address`. Nội dung chép từ giấy tờ về sau không ghi đè địa chỉ đã xác nhận. Không gán mã hàng loạt cho dòng chữ tự do.
- Khi nhập dữ liệu cũ, chỉ đưa đề xuất `matched` sang bước xác nhận. Dùng `province_code` và `ref` của đích để kiểm lại lúc lưu. Khi đã có mã kèm ngày danh mục, luôn truyền `from_date` khi đối chiếu.

## Đối chiếu tên từ dữ liệu hai cấp

Codex (OpenAI) · 28/12/2026

Mỗi dòng xã của `core.locations` có thể có thêm `alternate_names`, danh sách cách viết đã đối chiếu với Công báo cho đúng mốc, mã tỉnh, mã xã và tên đầy đủ. Ví dụ ở mốc 20/09/2026, xã `07330` của tỉnh/thành `24` có tên `Xã Phúc Hoà` và cách viết `Xã Phúc Hòa`. Tên chính và `ref` vẫn giữ nguyên. Thiếu trường này thì chỉ nhận tên chính.

Khi đối chiếu tên, yêu cầu đúng cả mã, tỉnh và loại đơn vị. Giữ nguyên dữ liệu nguồn và bước xác nhận. Không áp dụng cách viết của bản này cho mã cũ, địa bàn bị tách hoặc phiên bản sau. Khi bổ sung phiên bản mới, kiểm lại các cách viết theo văn bản của mốc đó.

## Địa chỉ khi đưa công ty vào dùng

Codex (OpenAI) · 21/12/2026

Dùng **Đưa vào dùng → Địa chỉ chuyển vào** với quyền quản lý onboard toàn công ty. Mỗi dòng thuộc một công ty và một bộ khóa `source`, `entity`, `source_id`, `kind`. Ví dụ một người có địa chỉ liên hệ và thường trú là hai dòng. Mọi công ty cùng tra danh mục công khai của lõi. Địa chỉ gốc, căn cứ và kết quả xác nhận chỉ thuộc công ty nhập.

1. Nhận tệp qua `onboard.stage_address`. Dùng mã hệ thống, loại hồ sơ và loại địa chỉ ổn định. Để mã hồ sơ, tỉnh và xã ở kiểu văn bản trong Excel để giữ số 0 đầu. Cất dòng nguyên văn vào `original_address`, tách số nhà, đường, thôn, xóm vào `address_detail` nếu biết. Nhập lại cùng dữ liệu được bỏ qua. Cùng bộ khóa mà nội dung khác sẽ báo xung đột.
2. Chọn đúng danh mục nguồn theo từng dòng. Trường hợp chỉ có dòng chữ hoặc chưa biết thời kỳ, để `unknown`. Tránh suy ra thời kỳ từ việc có hay thiếu tên huyện.
3. Xem `onboard.addresses`. Mặc định chỉ hiện dòng chờ, lọc được theo hệ thống nguồn. `matched` chỉ điền sẵn đề xuất. Với `needs_detail`, đối chiếu số nhà, đường và ranh giới rồi ghi căn cứ. Nếu một xã cũ tách thành nhiều xã thì phải chọn trong các đích đã đối chiếu. Thiếu căn cứ thì giữ dòng chờ.
4. `onboard.confirm_address` kiểm lại tỉnh, mã xã kèm ngày danh mục và phần chi tiết. Khi có danh mục mới, các xác nhận cũ được lưu làm lịch sử. Hàng chờ tính lại từ mốc gốc, kể cả khi mã đã được dùng lại. Cần xác nhận lại trước khi bộ chuyển đổi lấy địa chỉ.
5. Bộ chuyển đổi gọi `onboard.confirmed_address` bằng `address_id` để lấy cặp `province_code` và `ward_ref`, `address_detail` và mã đích từ sổ mã nguồn. Chỉ ghi vào hồ sơ khi khớp đúng thực thể và mã đích, qua lệnh của gói quản lý hồ sơ. Gói danh bạ có `parties.adopt_address(party_id, address_id)` cho `person`, `party`, `organization` và các loại `permanent`, `contact`, `other`. Lệnh cần cả quyền quản lý giấy tờ và địa chỉ, giữ nguyên bản gốc và từ chối ghi đè khi hồ sơ đã có địa chỉ khác. Xác nhận trong hàng chờ không tự cập nhật hồ sơ đang sử dụng.

| Danh mục nguồn | Dữ liệu để đối chiếu |
| --- | --- |
| `legacy` | Mã xã cũ 5 chữ số hoặc bộ tên xã, huyện và tỉnh cũ. |
| `current` | Cặp mã tỉnh và xã của bản hiện hành tại lần nhận đầu tiên. |
| `dated` | Cặp mã của danh mục hai cấp và ngày nguồn `from_date`. Nếu ngày trước bản đầu tiên thì phải đối chiếu thêm. |
| `unknown` | Giữ địa chỉ gốc để kiểm tra thủ công, kể cả khi mã trùng một địa bàn đang tồn tại. |

## Tra địa chỉ

Ứng dụng đã đăng nhập gọi `POST /v1/queries/core.locations` hoặc `POST /v1/queries/core.location_changes` với tham số JSON như bên dưới. Đọc kết quả trong `output`. Ví dụ trong một gói Barista

```python
provinces = await ctx.call("core.locations")
wards = await ctx.call("core.locations", level="ward", province_code="01", q="Hoan Kiem")
current = await ctx.call("core.locations", level="ward", code="00070")
change = await ctx.call("core.location_changes", old_code="00061")
split = await ctx.call("core.location_changes", old_name="Hàng Bông", old_district="Hoàn Kiếm", old_province="Hà Nội")
```

- `core.locations` trả `items`, `has_more` và `edition`. Mã là chuỗi 2 hoặc 5 chữ số. Tìm theo tiền tố tên, có hoặc không dấu. Tăng `offset` theo `limit` để duyệt các trang, mặc định 50, tối đa 100.
- `core.location_changes` tra mã cũ hoặc tên đầy đủ, trả tối đa 50 dòng. Nếu `has_more`, cần thu hẹp bằng quận huyện, tỉnh thành cũ hoặc mã cũ. Mỗi dòng ghi phạm vi chuyển và đơn vị đích. Mã cũ và mã mới có thể trùng nhau dù địa giới đã thay đổi.
- `matched` cho phép **đề xuất** khi biết mã cũ hoặc đủ ba cấp, chỉ có một đích và chuyển toàn bộ. Ví dụ phường Hàng Bạc (00061) chuyển sang phường Hoàn Kiếm (00070).
- `needs_detail` yêu cầu đối chiếu thêm. Ví dụ phường Hàng Bông (00076) chia sang Hoàn Kiếm và Cửa Nam. Cần tra địa giới cụ thể theo số nhà, tuyến đường hoặc thôn. Danh mục chưa có ranh giới bản đồ.
- `not_found` nghĩa là chưa khớp với dữ liệu và điều kiện đã nhập. Giữ lại địa chỉ gốc. Các truy vấn đều chỉ đọc.

## Nguồn và cập nhật

[Địa Chỉ Việt](https://diachiviet.com/du-lieu-mo/) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) · [bản nguồn cố định](https://github.com/HuyChuong/vietnam-administrative-units/tree/17bc7dd44aa71b1aff671664c6ccb2bd21ed5e32/data). Ba CSV giữ nguyên, kèm LICENSE và NOTICE trong `backend/src/barista/locations/vn-20260920`. Barista chọn trường, lập khoá tra cứu và nối theo mã.

Mốc dữ liệu `as_of` là 20/09/2026, ngày dựng nguồn 02/11/2026. Bảng `core.locations` có 34 tỉnh thành, 3.321 đơn vị cấp xã. Bảng `core.location_changes` có 10.618 dòng, gồm 32 dòng thiếu mã cũ. Trong 10.031 mã cũ phân biệt, 9.566 mã có một đích chuyển toàn bộ, 463 mã có nhiều đích và 2 mã có một đích kèm ghi chú riêng. Phạm vi chuyển lưu nguyên văn. Cột `reorg_resolution` là số nghị quyết sắp xếp theo nguồn, có thể có văn bản thay đổi tiếp theo. Khi dùng làm căn cứ pháp lý cần đối chiếu văn bản có hiệu lực tại ngày cần tra.

Migration `base/014_locations.sql` cùng bước nạp trong `kernel/location_seed.py` kiểm SHA-256, số dòng, đích đối chiếu và khoá ngoại trong cùng giao dịch. Khi cập nhật, thêm bản dữ liệu có ngày và migration mới. Giữ nguyên tệp nguồn cũ và quy tắc tạo khoá của phiên bản cũ để các bản cài dựng lại được. Rà riêng mã dùng lại, đơn vị chia tách và trường hợp thiếu mã. Chạy `tests/test_locations.py` trên PostgreSQL và kiểm tra dữ liệu đóng gói trong wheel trước khi phát hành.

## Nhiều đợt thay đổi

Codex (OpenAI) · 21/12/2026 · Từ `base/015_location_editions.sql`

Lưu địa chỉ gốc cùng bộ `country`, `as_of`, `code` trả về từ lõi. Mã có thể được dùng lại. Không lấy tên mới ghi đè vào chứng từ cũ. Các bản cài nhận cùng tệp dữ liệu và cùng migration của gói nền. Mỗi bản cài có cơ sở dữ liệu riêng. Gói nghiệp vụ chỉ cần gọi truy vấn, không sao chép danh mục.

- `core.locations` nhận thêm `as_of` theo định dạng YYYY-MM-DD. Hệ thống dùng mốc gần nhất không sau ngày yêu cầu. Bỏ trống để dùng ngày hiện tại ở Việt Nam. So sánh `edition.as_of`, `edition.source` và `edition.digest` giữa các bản cài. Dấu của mốc đầu tính trên ba tệp nguồn ghép theo thứ tự tỉnh, xã, đối chiếu. Dấu các mốc sau tính trên từng tệp thay đổi.
- `core.location_changes` nhận thêm `from_date` và `as_of`. Có ngày gốc thì truyền riêng `old_code` gồm hai hoặc năm chữ số. Ví dụ `await ctx.call("core.location_changes", old_code="00070", from_date="2026-09-20", as_of="2026-12-01")`. Bỏ ngày gốc để dùng bảng đối chiếu lịch sử của đợt đầu. Không lấy ngày lập chứng từ làm ngày của mã khi địa chỉ trên chứng từ đã lỗi thời.
- `unavailable` báo không có ảnh chụp đủ sớm. Mốc đầu 20/09/2026 chỉ xác nhận dữ liệu tại ngày đó. Bảng đối chiếu đời đầu không cho phép dựng lại chính xác mọi thời điểm trước đó.
- Các đợt đi theo một chuỗi thời gian. Mã nguồn đã tách hoặc chuyển một phần vẫn yêu cầu rà sau khi nhập lại. Chưa hỗ trợ suy ngược địa chỉ mới ra một địa chỉ cũ duy nhất.

### Thêm một đợt

Tạo một tệp JSON gồm các đơn vị mới hoặc đổi thông tin và các mã cũ có thay đổi. Ví dụ sau là dữ liệu **giả để kiểm thử**. Khi dùng thật, thay ngày, nguồn và số văn bản bằng thông tin đã đối chiếu.

```json
{
  "previous_date": "2026-09-20",
  "as_of": "2090-01-01",
  "source": "Nguồn giả định cho kiểm thử",
  "units": [
    {"code":"99991","parent_code":"01","kind":"Phường","name":"Phường Mẫu","resolution":"Văn bản giả định"}
  ],
  "changes": [
    {"old_code":"00070","targets":["00070","99991"]}
  ]
}
```

Dùng một đích cho đổi mã hoặc chuyển toàn bộ, nhiều mã cũ cùng một đích cho sáp nhập, nhiều đích cho chia tách. Với một đích chỉ nhận một phần, đặt `"partial": true`. Đổi tên giữ mã vẫn phải khai mã đó làm đích của chính nó. Tỉnh không có `parent_code`. Khi chuyển tỉnh, khai rõ tỉnh cha mới của các đơn vị con. Đơn vị không thay đổi được nối tự động.

Từ `backend/`, kiểm ngoại tuyến trước, sau đó giữ số migration của gói nền rồi sinh hai tệp. Biến `NUMBER` là số đã giữ chỗ.

```sh
uv run --no-sync python scripts/prepare_location_edition.py /path/to/changes.json
uv run --no-sync python scripts/prepare_location_edition.py /path/to/changes.json --number "$NUMBER"
```

Cùng đưa JSON và SQL vừa sinh vào bản phát hành. Không chỉnh các phiên bản cũ. Bước nạp tự phát hiện migration theo tên, kiểm dấu dữ liệu và mốc gốc, dựng danh mục mới cùng toàn bộ đường chuyển trong một giao dịch. Việc nhập không tự chạy trên máy khác cho đến khi bản cài đó nâng cấp. Kiểm lại danh sách đích, văn bản căn cứ, số lượng, ngày áp dụng, kết quả các ca tách và mã dùng lại trước khi phát hành.
