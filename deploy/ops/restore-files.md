# Diễn tập phục hồi kho tệp trên máy riêng

Codex (OpenAI) · 29/12/2026

Mẫu sau dùng cho bản cài lưu tệp trong volume trên VPS, có bản sao Postgres và kho tệp tải về từ nơi sao lưu. Chỉ chạy với bản sao tin cậy trên máy thử đã có PostgreSQL, các role và extension như bản cài. Dùng môi trường Python của đúng bản lõi và gói. Không chạy trên cơ sở dữ liệu thật.

1. Lấy tệp dump và bản chụp kho tương ứng từ hai kết quả của cùng lượt `backup.sh`. Kho ít đổi có thể dùng bản chụp cũ hơn mà lượt đó đã ghi nhận. Không chọn tuỳ tiện hai bản mới nhất.
2. Đặt `DUMP` và `ARCHIVE` thành đường dẫn tuyệt đối tới hai tệp. Đặt `BARISTA_OWNER_DATABASE_URL` qua trình quản lý bí mật, dùng role có quyền đọc mọi công ty trên cơ sở dữ liệu thử mới. Không dán thông tin đăng nhập vào lịch sử lệnh.
3. Chạy từ `backend/`. Luôn tạo DB mới. Nếu tên đã tồn tại thì dừng. Phải bỏ quyền TEMP do DB mới thừa hưởng trước khi chạy ứng dụng. Lệnh pg_restore khi đổ vào một DB đã tạo sẵn không tự đặt lại quyền ở cấp DB.

```bash
set -eu
umask 077
export PGHOST=localhost PGPORT=5432
db=tmp_tep_restore_$(date +%d%m)
mkdir -p "$HOME/.cache/agent-nhap"
target=$(mktemp -d "$HOME/.cache/agent-nhap/tep-restore.XXXXXXXX")
echo "Thư mục phục hồi $target"
createdb -O barista_owner "$db"
trap 'dropdb "$db"' EXIT
psql -X -v ON_ERROR_STOP=1 -d "$db" -c "REVOKE TEMP ON DATABASE $db FROM PUBLIC, barista_app"
pg_restore -e -d "$db" "$DUMP"
tar -xzf "$ARCHIVE" -C "$target"
test -d "$target/files"
export BARISTA_FILES_STORE=local BARISTA_FILES_DIR="$target/files"
.venv/bin/python - "$db" <<'PY'
import asyncio
import sys
import psycopg
from psycopg.conninfo import conninfo_to_dict
from barista.config import settings
from barista.kernel import files

async def verify():
    cfg = conninfo_to_dict(settings.owner_database_url)
    if cfg.get("host") != "localhost" or cfg.get("dbname") != sys.argv[1] or cfg.get("port", "5432") != "5432":
        raise SystemExit("Cần URL của đúng DB thử cục bộ")
    async with await psycopg.AsyncConnection.connect(settings.owner_database_url) as c:
        n, = await (await c.execute("select count(*) from core.files")).fetchone()
        if not n:
            raise SystemExit("Sổ tệp trống, chưa kiểm được việc phục hồi")
        issues = await files.verify(c)
        print("Số tệp", n, "Số lỗi", len(issues))
        if issues:
            raise SystemExit(1)

asyncio.run(verify())
PY
```

4. Kiểm một tài liệu có hai phiên bản trên bản sao cách ly bằng API, khôi phục bản trước thành bản mới và so nội dung. Nếu làm trong cùng phiên shell, thực hiện trước khi thoát để còn DB thử. Dọn riêng thư mục tạm đã in ở bước 3 ngay sau khi xong, kể cả khi kiểm tra lỗi.

## Điều kiện vận hành

- `BARISTA_R2_BACKUP_BUCKET` là nơi nhận bản sao ngoài máy. Đổi kho chính sang R2 là một thao tác độc lập, cần chép và kiểm đủ đối tượng trước khi đổi. Không đồng nhất việc ghi thử thành công với việc lịch sao lưu trên cloud đang chạy.
- Khi kho chính đã là R2, `backup.sh` chỉ đẩy bản sao DB. Phải bảo đảm có bản sao đối tượng độc lập và kiểm tra riêng việc phục hồi trước khi bỏ kho cũ. Không dùng hướng dẫn tar trên cho một bucket trống.
- Thùng rác cho chủ tài liệu lấy lại trong 30 ngày. Hết hạn không có nghĩa là đã xoá vật lý. Không tự xoá bản chính, bản trên kệ hoặc chứng từ theo lịch dọn phần tải dở.

### Diễn tập 29/12/2026 · Codex (OpenAI)

Dữ liệu tổng hợp trên Postgres cục bộ. Một văn bản Word và một tệp có hai phiên bản. Phiên bản mới 21 MiB chia 11 phần, thử tiếp tục sau phần thứ 5. Sau khi dọn hết 11 phần tạm, sổ còn đúng ba đối tượng.

Đã ghi và đọc lại dump cùng bản tar trên bucket sao lưu R2 riêng với kho tệp, bằng khoá đối tượng thử ngẫu nhiên. So sánh từng byte, dọn đối tượng thử, phục hồi sang DB mới rồi kiểm đủ ba đối tượng bằng `files.verify`. Đã lấy lại nội dung phiên bản đầu qua `core.restore_document`. Đây là thử phục hồi bằng bản sao tổng hợp. Chưa kiểm lịch sao lưu, thời hạn giữ hoặc dữ liệu trên máy chủ thật.
