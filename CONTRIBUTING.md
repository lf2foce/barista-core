# Đóng góp cho Barista

Cảm ơn bạn muốn góp sức. Lõi Barista phát hành theo giấy phép [GNU AGPLv3](LICENSE) kèm [ngoại lệ cho gói mở rộng](PACK-EXCEPTION), và có cấp phép thương mại song song.

## Giấy phép của phần bạn đóng góp

Mã, tài liệu bạn gửi vào repo này được phát hành theo [GNU AGPLv3](LICENSE) kèm [PACK-EXCEPTION](PACK-EXCEPTION). Vì dự án có cấp phép thương mại song song cho khách hàng doanh nghiệp / tổ chức, người đóng góp vào lõi cần xác nhận [Thoả thuận đóng góp (CLA.md)](CLA.md) một lần duy nhất ngay trên Pull Request đầu tiên (bot sẽ tự hỏi).

Mỗi commit cũng nên ký [Developer Certificate of Origin](https://developercertificate.org/) bằng dòng:

    Signed-off-by: Tên Của Bạn <email@cua-ban>

(`git commit -s` tự thêm). Dòng này xác nhận bạn có quyền gửi phần đó theo giấy phép của dự án.

## Trước khi gửi

- Đọc [CLAUDE.md](CLAUDE.md): các luật bất biến của lõi (một cửa lệnh, quyền ở DB, migration chỉ thêm, gói chỉ dùng `barista.api`).
- Chạy kiểm tra như [docs/runbooks/README.md](docs/runbooks/README.md) hướng dẫn; test phải xanh.
- Một thay đổi lớn (bảng mới, đổi `barista.api`, đổi luật quyền): mở issue mô tả trước khi viết mã.

## Gói (pack) của bạn

Gói nghiệp vụ không cần nằm trong repo này: tạo bằng `scripts/pack.sh new`, tự kiểm bằng `scripts/pack.sh check`
([docs/runbooks/21-goi-cua-doi-tac.md](docs/runbooks/21-goi-cua-doi-tac.md)). Gói của bạn thuộc về bạn và theo giấy phép bạn chọn.

## Báo lỗ hổng bảo mật

Đừng mở issue công khai — dùng mục *Security → Report a vulnerability* của repo trên GitHub.
