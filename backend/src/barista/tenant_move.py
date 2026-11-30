"""XUẤT MỘT CÔNG TY khỏi một bản cài nhiều công ty → NHẬP vào một bản cài TRỐNG (ADR 0272, lát 1). Công cụ NGOẠI TUYẾN của người vận hành: chạy
trên máy chủ bằng quyền owner của DB, không có đường HTTP / MCP / trợ lý, không đổi cách bản cài phục vụ nhiều công ty.

  uv run python -m barista.tenant_move export --tenant "Công ty Mẫu" --out /path/goi-xuat --by "Anh" --why "tách sang máy riêng"
  uv run python -m barista.tenant_move import --from /path/goi-xuat --by "Anh" --why "tách sang máy riêng"
  uv run python -m barista.tenant_move verify --from /path/goi-xuat          # so lại bản cài hiện tại với bảng kê, không ghi gì

CHÉP GÌ. Mọi dòng mang ``tenant_id`` của công ty ở MỌI bảng có cột đó — danh sách bảng đọc từ danh mục hệ thống, không khai tay, nên bảng thêm sau này tự
vào phạm vi. Kèm: dòng ``core.tenants`` của công ty; dòng ``core.users`` của mọi người mà dữ liệu công ty trỏ tới (người đã rời vẫn cần tên cho lịch sử);
``core.identities`` CHỈ của thành viên đang hoạt động (người đã rời không mang theo đường đăng nhập); file của công ty (``t/<mã công ty>/…``).

KHÔNG CHÉP (``NOT_CARRIED`` — bên mới nối lại / bật lại có chủ đích): khoá kết nối ngoài, token app và MCP, thiết bị nhận thông báo đẩy, công tắc việc tự
chạy (``core.background`` — luật 0270 F: không chép, đích mặc định TẮT). Bảng dùng chung khác (phiên, mã đăng nhập…) không thuộc công ty nào nên không đi.

ĐỐI CHIẾU BẰNG NỘI DUNG. Bảng kê ghi mã băm SHA-256 của nội dung từng bảng (xuất ``COPY`` dạng chữ, cột theo thứ tự khai, dòng theo khoá chính so kiểu
"C", phiên đặt cứng múi giờ / kiểu ngày / số thực) và của từng file. Nhập xong tính lại trên đích trong CÙNG giao dịch: lệch một bảng ⇒ hoàn toàn bộ.
Số dòng chỉ là phép kiểm phụ.

NHẬP THẾ NÀO. Đích phải TRỐNG (không công ty, không người dùng) và có đúng sổ migration như nguồn (gói, tên, checksum) — khác ⇒ dừng. Một giao dịch:
  1. khoá ngoại chưa hoãn được ⇒ đổi sang hoãn tới cuối giao dịch (không tắt): nạp theo thứ tự nào cũng được, dòng tự trỏ / vòng phụ thuộc không cần xếp;
  2. trigger THƯỜNG đang bật ⇒ tắt TỪNG cái theo tên rồi bật lại đúng những cái đó. Lý do được tắt: mọi thứ một trigger có thể ghi đều nằm trong một
     bảng công ty và bảng đó được chép nguyên văn — để trigger chạy sẽ ghi LẦN HAI (dòng trùng) hoặc từ chối dòng lịch sử hợp lệ (bảng chỉ-thêm, bất biến).
     Trigger RÀNG BUỘC (bộ kiểm trạng thái chạy sau: bút toán cân, đủ hai dòng…) KHÔNG tắt — chúng chạy trên toàn bộ dữ liệu vừa nạp ở bước 3;
  3. ``COPY`` từng bảng; ``SET CONSTRAINTS ALL IMMEDIATE`` ⇒ MỌI khoá ngoại được kiểm trên toàn bộ dữ liệu; trả khoá ngoại + trigger về như cũ;
  4. đặt bộ đếm số tự tăng theo giá trị lớn nhất đã nạp; tính lại mã băm và so bảng kê; chạy BỘ KIỂM TOÀN VẸN (``integrity`` — trạng thái mà các
     trigger bị bỏ qua vẫn giữ lúc chạy thường: sổ cân, phải thu khớp phiếu thu, lịch sử đội, người có định danh) — kết quả ở đích phải bằng ở nguồn;
  5. file: chép vào thư mục tạm cạnh đích, kiểm mã băm, đổi tên vào chỗ, RỒI mới commit DB; hỏng ở đâu thì dọn thư mục tạm và hoàn DB.

KHÔNG NGUYÊN VĂN MỘT THỨ: cột kiểu mã giao dịch (``xid`` / ``xid8``) xuất thành NULL — mã giao dịch chỉ có nghĩa trong cụm Postgres sinh ra nó
(``Table.export_cols``). Bộ kiểm toàn vẹn chỉ phủ bảng của LÕI; bất biến riêng của gói ngành được giữ nhờ trigger ràng buộc + nội dung chép nguyên văn.

CHƯA LÀM Ở LÁT NÀY (ADR 0272): trạng thái "công ty đóng băng" thi hành ở tầng chung — bảng kê ghi ``frozen: false``; ảnh chụp vẫn nhất quán (một giao dịch
đọc REPEATABLE READ) nhưng thứ ghi SAU lúc xuất không đi theo. Công ty do công ty dịch vụ tạo (``provisioned_by`` / thành viên ``provided_by``) ⇒ từ chối.
Kho file ngoài ổ đĩa (R2) ⇒ từ chối. Mã hoá gói xuất và nhật ký "ai xuất lúc nào" trong sổ vận hành: việc của vòng soát an ninh trước khi dùng dữ liệu thật.
"""

import argparse
import asyncio
import hashlib
import json
import re
import shutil
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from psycopg import AsyncConnection, sql
from psycopg.rows import dict_row

from barista.config import settings

FORMAT = 1
MANIFEST = "manifest.json"
LEDGER = "public.barista_pack_migrations"

# Bảng công ty KHÔNG đi theo — mỗi dòng một lý do. Thêm bảng ở đây là một quyết định (test giữ: bảng bị bỏ không được là đích khoá ngoại của bảng được chép).
NOT_CARRIED: dict[str, str] = {
    "connectors.secrets": "khoá kết nối ngoài — bên mới nối lại",
    "core.mcp_tokens": "token MCP — cấp lại ở bên mới",
    "core.remote_app_tokens": "token app từ xa — xoay khoá ở bên mới",
    "core.devices": "thiết bị nhận thông báo đẩy — app đăng ký lại khi đăng nhập",
    "core.background": "công tắc việc tự chạy — không chép (ADR 0270 F); bên mới bật từng việc có chủ đích",
}

# Phiên đọc / ghi đặt cứng để chữ ``COPY`` ra như nhau ở nguồn và đích, không theo cấu hình máy chủ.
SESSION = ("SET TimeZone = 'UTC'", "SET DateStyle = 'ISO, YMD'", "SET IntervalStyle = 'postgres'", "SET extra_float_digits = 3", "SET bytea_output = 'hex'")

type Conn = AsyncConnection[dict[str, Any]]


class Refused(Exception):
    """Dừng có lý do — không ghi gì / đã hoàn."""


@dataclass(frozen=True)
class Table:
    schema: str
    name: str
    columns: tuple[str, ...]   # cột thật (không tính cột sinh), theo thứ tự khai
    key: tuple[str, ...]       # khoá chính; trống ⇒ xếp theo mọi cột
    stamps: tuple[str, ...] = ()   # cột kiểu mã giao dịch (xid / xid8) — dấu của CỤM nguồn, xuất thành NULL (xem ``export_cols``)

    @property
    def full(self) -> str:
        return f"{self.schema}.{self.name}"

    @property
    def ident(self) -> sql.Composed:
        return sql.SQL("{}.{}").format(sql.Identifier(self.schema), sql.Identifier(self.name))

    @property
    def cols(self) -> sql.Composed:
        return sql.SQL(", ").join(sql.Identifier(c) for c in self.columns)

    @property
    def export_cols(self) -> sql.Composed:
        """Như ``cols`` nhưng cột dấu giao dịch ra NULL. Mã giao dịch chỉ có nghĩa trong cụm Postgres đã sinh ra nó: sổ cái cho thêm dòng vào bút toán khi
        ``written_in`` = giao dịch hiện tại — chép nguyên số cũ sang cụm mới thì một giao dịch tương lai ở đích trùng số sẽ được ghi thêm vào bút toán cũ."""
        return sql.SQL(", ").join(sql.SQL("NULL AS {}").format(sql.Identifier(c)) if c in self.stamps else sql.Identifier(c) for c in self.columns)

    @property
    def order(self) -> sql.Composed:
        return sql.SQL(", ").join(sql.SQL('{}::text COLLATE "C"').format(sql.Identifier(c)) for c in (self.key or self.columns))


async def _connect(url: str) -> Conn:
    conn: Conn = await AsyncConnection[dict[str, Any]].connect(url, row_factory=dict_row)
    for s in SESSION:
        await conn.execute(s)   # type: ignore[arg-type]
    await conn.commit()
    return conn


async def _rows(conn: Conn, query: str | sql.Composed, params: Any = None) -> list[dict[str, Any]]:
    cur = await conn.execute(query, params)   # type: ignore[arg-type]
    return await cur.fetchall()


TABLES_SQL = """
SELECT n.nspname AS schema, c.relname AS name,
       (SELECT array_agg(a.attname ORDER BY a.attnum) FROM pg_attribute a
         WHERE a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped AND a.attgenerated = '') AS columns,
       COALESCE((SELECT array_agg(a.attname ORDER BY k.ord) FROM pg_index i CROSS JOIN LATERAL unnest(i.indkey) WITH ORDINALITY AS k(attnum, ord)
                  JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = k.attnum
                 WHERE i.indrelid = c.oid AND i.indisprimary), '{}') AS key,
       COALESCE((SELECT array_agg(a.attname ORDER BY a.attnum) FROM pg_attribute a
                  WHERE a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped AND a.atttypid IN ('xid'::regtype, 'xid8'::regtype)), '{}') AS stamps,
       COALESCE((SELECT array_agg(a.attname ORDER BY a.attnum) FROM pg_attribute a
                  WHERE a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped AND a.attnotnull AND a.atttypid IN ('xid'::regtype, 'xid8'::regtype)), '{}') AS stamps_required,
       EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid = c.oid AND a.attname = 'tenant_id' AND NOT a.attisdropped) AS of_company
  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
 WHERE c.relkind = 'r' AND n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast', 'dbos') AND n.nspname NOT LIKE 'pg_temp%%'
 ORDER BY 1, 2"""


async def all_tables(conn: Conn) -> dict[str, tuple[Table, bool]]:
    rows = await _rows(conn, TABLES_SQL)
    if stuck := [f"{r['schema']}.{r['name']}.{c}" for r in rows for c in r["stamps_required"]]:
        raise Refused(f"Cột mã giao dịch bắt buộc có giá trị, không chuyển sang cụm khác được: {stuck}")
    return {f"{r['schema']}.{r['name']}": (Table(r["schema"], r["name"], tuple(r["columns"]), tuple(r["key"]), tuple(r["stamps"])), r["of_company"]) for r in rows}


async def company_tables(conn: Conn) -> list[Table]:
    """Bảng công ty được chép (có ``tenant_id``, không nằm trong ``NOT_CARRIED``)."""
    return [t for full, (t, mine) in (await all_tables(conn)).items() if mine and full not in NOT_CARRIED]


async def ledger(conn: Conn) -> list[list[str]]:
    return [[r["pack"], r["name"], r["checksum"]] for r in await _rows(conn, f"SELECT pack, name, checksum FROM {LEDGER} ORDER BY 1, 2")]


# ── HỢP ĐỒNG PHỤC HỒI (ADR 0272) — khai ở NƠI SỞ HỮU, công cụ đọc từ danh mục hệ thống, lõi không nêu tên module / gói nào ──────────────────────────────
#
# 1. Mỗi trigger THƯỜNG bắn lúc INSERT trên một bảng được nạp phải mang chính sách phục hồi trong chú thích của chính nó (migration của gói sở hữu):
#
#        COMMENT ON TRIGGER <tên> ON <bảng> IS 'restore: <hành động> <lý do> [check=<phép kiểm>] fp=<dấu> — <giải thích>';
#
#    hành động (máy quyết theo đây):  skip = không chạy lúc nạp · keep = vẫn chạy lúc nạp · unsupported = bảng có trigger này chưa chuyển được (dừng).
#    lý do được bỏ qua:  stored = chỉ điền giá trị đã nằm trong dòng · copied = ghi ra bảng công ty khác, bảng đó được chép · state = kiểm một bất biến
#    trạng thái · rule = luật lúc ghi (ai, lúc nào, kỳ nào) không phải trạng thái · notify = chỉ báo tin · stamp = dấu của cụm nguồn (xuất thành NULL).
#    ``state`` và ``copied`` BẮT BUỘC ``check=`` — bất biến mà trigger giữ phải có phép kiểm trạng thái cuối, do một hàm ``restore_check`` trả về.
#    ``fp`` = dấu của (khai báo trigger + thân hàm + cấu hình hàm) lúc người khai đọc nó. Trigger mới, hoặc đổi khai báo / thân hàm mà chưa đánh giá lại
#    ⇒ dấu lệch ⇒ công cụ DỪNG (cả xuất lẫn nhập). Dấu bắt thay đổi; nó không chứng minh chính sách đã khai là đúng — đó là việc của người soát.
#    In dấu hiện tại + câu COMMENT để điền: ``python -m barista.tenant_move triggers``.
#
# 2. Mỗi schema có thể có MỘT hàm kiểm trạng thái cuối, chỉ đọc:
#
#        <schema>.restore_check(p_tenant uuid) RETURNS TABLE (name text, violations bigint, sample text[])
#
#    — một dòng cho MỖI phép kiểm (kể cả khi 0 vi phạm), tên phép kiểm ổn định, ``sample`` = vài mã để tra. Công cụ tự tìm mọi hàm tên đó, chạy trong
#    giao dịch CHỈ ĐỌC có hạn thời gian. Kết quả ở đích phải bằng ở nguồn ("khớp nguồn"); số khác 0 = dữ liệu "chưa đủ điều kiện vận hành".

ACTIONS, REASONS = ("skip", "keep", "unsupported"), ("stored", "copied", "state", "rule", "notify", "stamp")
NEEDS_CHECK = ("state", "copied")
POLICY = re.compile(r"restore: (?P<action>[a-z]+) (?P<reason>[a-z]+) (?:check=(?P<check>[a-z_][a-z0-9_.]*) )?fp=(?P<fp>[0-9a-f]{12}) — (?P<why>.+)", re.DOTALL)
CHECK_TIMEOUT = "120s"

LOAD_TRIGGERS_SQL = """
SELECT n.nspname || '.' || c.relname AS tbl, t.tgname AS name, obj_description(t.oid, 'pg_trigger') AS comment,
       left(md5(pg_get_triggerdef(t.oid) || E'\n' || p.prosrc || E'\n' || coalesce(array_to_string(p.proconfig, ','), '') || E'\n' || p.prosecdef::text), 12) AS fp
  FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid JOIN pg_namespace n ON n.oid = c.relnamespace JOIN pg_proc p ON p.oid = t.tgfoid
 WHERE NOT t.tgisinternal AND t.tgconstraint = 0 AND t.tgenabled = 'O' AND (t.tgtype & 4) <> 0 AND n.nspname || '.' || c.relname = ANY(%s)
 ORDER BY 1, 2"""


async def load_triggers(conn: Conn, loaded: list[str]) -> list[dict[str, Any]]:
    """Trigger thường, đang bật, bắn lúc INSERT, trên bảng được nạp — đúng tập mà một lượt nạp phải quyết "chạy hay không". Mỗi dòng kèm chính sách đã khai
    (``action`` / ``reason`` / ``check`` / ``why``) và ``problem`` (chữ; trống = hợp lệ). Trigger RÀNG BUỘC không ở đây: chúng luôn chạy lúc nạp."""
    out = []
    for r in await _rows(conn, LOAD_TRIGGERS_SQL, (loaded,)):
        m = POLICY.fullmatch(r["comment"] or "")
        row = {"table": r["tbl"], "trigger": r["name"], "fp": r["fp"], "action": "", "reason": "", "check": "", "why": "", "problem": ""}
        if m is None:
            row["problem"] = "chưa khai chính sách phục hồi" if not (r["comment"] or "").startswith("restore:") else "chính sách sai khuôn"
        else:
            row.update(action=m["action"], reason=m["reason"], check=m["check"] or "", why=m["why"])
            if m["action"] not in ACTIONS or m["reason"] not in REASONS:
                row["problem"] = f"hành động / lý do lạ: {m['action']} {m['reason']}"
            elif m["fp"] != r["fp"]:
                row["problem"] = f"khai báo trigger hoặc thân hàm đã đổi từ lúc khai (dấu khai {m['fp']}, hiện {r['fp']}) — đánh giá lại rồi khai lại"
            elif m["action"] == "skip" and m["reason"] in NEEDS_CHECK and not m["check"]:
                row["problem"] = f"bỏ qua vì “{m['reason']}” phải kèm check=<phép kiểm trạng thái cuối>"
            elif m["action"] == "unsupported":
                row["problem"] = f"chưa hỗ trợ chuyển: {m['why']}"
        out.append(row)
    return out


def _refuse_bad_policies(triggers: list[dict[str, Any]], checks: dict[str, Any]) -> None:
    bad = [f"{t['table']} · {t['trigger']}: {t['problem']}" for t in triggers if t["problem"]]
    bad += [f"{t['table']} · {t['trigger']}: phép kiểm “{t['check']}” không hàm restore_check nào trả về"
            for t in triggers if not t["problem"] and t["check"] and t["check"] not in checks]
    if bad:
        raise Refused("Hợp đồng phục hồi chưa đủ (python -m barista.tenant_move triggers để xem + lấy dấu):\n  " + "\n  ".join(bad))


async def integrity(conn: Conn, tenant_id: UUID | str) -> dict[str, dict[str, Any]]:
    """Chạy mọi hàm ``<schema>.restore_check(uuid)`` có trong DB ⇒ {tên phép kiểm: {violations, sample}}. Giao dịch phải đang CHỈ ĐỌC (bên gọi đặt): một hàm
    kiểm thử sửa dữ liệu "cho đạt" sẽ bị Postgres từ chối. Có hạn thời gian từng câu."""
    ro = await _rows(conn, "SELECT current_setting('transaction_read_only') AS v")
    if ro[0]["v"] != "on":
        raise Refused("Bộ kiểm toàn vẹn chỉ chạy trong giao dịch chỉ đọc")
    fns = await _rows(conn, """SELECT n.nspname AS schema FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
                               WHERE p.proname = 'restore_check' AND p.proargtypes::text = 'uuid'::regtype::oid::text AND p.proretset ORDER BY 1""")
    await conn.execute(sql.SQL("SET LOCAL statement_timeout = {}").format(sql.Literal(CHECK_TIMEOUT)))
    out: dict[str, dict[str, Any]] = {}
    for fn in fns:
        q = sql.SQL("SELECT name, violations, sample FROM {}.restore_check(%s::uuid) ORDER BY name").format(sql.Identifier(fn["schema"]))
        for r in await _rows(conn, q, (str(tenant_id),)):
            if r["name"] in out or not r["name"].startswith(fn["schema"] + "."):
                raise Refused(f"Phép kiểm “{r['name']}” của {fn['schema']}.restore_check trùng tên / không mang tên schema của nó")
            out[r["name"]] = {"violations": int(r["violations"]), "sample": sorted(r["sample"] or [])[:5]}
    await conn.execute("SET LOCAL statement_timeout = 0")
    return out


async def _dump(conn: Conn, select: sql.Composed, path: Path | None) -> tuple[int, str]:
    """``COPY (select) TO STDOUT`` ⇒ (số dòng, sha256 nội dung); ``path`` ⇒ ghi ra file."""
    h, rows = hashlib.sha256(), 0
    out = path.open("wb") if path else None
    try:
        async with conn.cursor().copy(sql.SQL("COPY ({}) TO STDOUT").format(select)) as copy:
            async for chunk in copy:
                data = bytes(chunk)
                h.update(data)
                rows += data.count(b"\n")
                if out:
                    out.write(data)
    finally:
        if out:
            out.close()
    return rows, h.hexdigest()


def _of_company(t: Table, tenant_id: UUID, *, export: bool = False) -> sql.Composed:
    """``export`` ⇒ cột dấu giao dịch ra NULL (lúc XUẤT). Lúc so ở đích đọc cột thật: đích phải thật sự mang NULL thì mã băm mới khớp."""
    return sql.SQL("SELECT {} FROM {} WHERE tenant_id = {} ORDER BY {}").format(t.export_cols if export else t.cols, t.ident, sql.Literal(tenant_id), t.order)


def _by_ids(t: Table, column: str, ids: list[UUID]) -> sql.Composed:
    return sql.SQL("SELECT {} FROM {} WHERE {} = ANY({}::uuid[]) ORDER BY {}").format(
        t.cols, t.ident, sql.Identifier(column), sql.Literal([str(i) for i in ids]), t.order)


async def _user_refs(conn: Conn, tables: list[Table], tenant_id: UUID) -> list[UUID]:
    """Mọi người mà dữ liệu công ty trỏ tới qua một khoá ngoại sang ``core.users``."""
    fks = await _rows(conn, """
        SELECT k.conrelid::regclass::text AS tbl, a.attname AS col
          FROM pg_constraint k JOIN pg_attribute a ON a.attrelid = k.conrelid AND a.attnum = ANY(k.conkey)
         WHERE k.contype = 'f' AND k.confrelid = 'core.users'::regclass""")
    known = {t.full: t for t in tables}
    ids: set[UUID] = set()
    for fk in fks:
        t = known.get(fk["tbl"])
        if t is None:
            continue
        q = sql.SQL("SELECT DISTINCT {c} AS id FROM {t} WHERE tenant_id = %s AND {c} IS NOT NULL").format(c=sql.Identifier(fk["col"]), t=t.ident)
        ids |= {r["id"] for r in await _rows(conn, q, (tenant_id,))}
    return sorted(ids)


async def _tenant(conn: Conn, ref: str) -> dict[str, Any]:
    rows = await _rows(conn, "SELECT id, name, provisioned_by FROM core.tenants WHERE id::text = %s OR name = %s", (ref, ref))
    if len(rows) != 1:
        raise Refused(f"Cần đúng một công ty khớp “{ref}”, đang có {len(rows)}")
    return rows[0]


def _sha_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _files_root(files_dir: str | None) -> Path:
    if settings.files_store != "local":
        raise Refused(f"Kho file “{settings.files_store}” chưa được hỗ trợ ở lát này — chỉ kho trên ổ đĩa (local)")
    root = files_dir or settings.files_dir
    if not root:
        raise Refused("Chưa đặt thư mục file (BARISTA_FILES_DIR / --files-dir)")
    return Path(root)


def _new_bundle(out: Path) -> None:
    """Thư mục gói xuất: phải CHƯA có; chỉ người chạy đọc được."""
    if out.exists():
        raise Refused(f"Thư mục {out} đã có — gói xuất không ghi đè")
    out.mkdir(parents=True, mode=0o700)
    (out / "data").mkdir()


async def export_company(owner_url: str, tenant_ref: str, out: Path, *, by: str, why: str, files_dir: str | None = None) -> dict[str, Any]:
    """Xuất một công ty ra thư mục ``out`` (phải CHƯA có). Chỉ đọc nguồn, trong một ảnh chụp nhất quán."""
    root = _files_root(files_dir)
    _new_bundle(out)
    conn = await _connect(owner_url)
    try:
        await conn.execute("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
        tenant = await _tenant(conn, tenant_ref)
        tid: UUID = tenant["id"]
        if tenant["provisioned_by"] is not None:
            raise Refused("Công ty do một công ty dịch vụ tạo (provisioned_by) — chưa hỗ trợ tách ở lát này")
        lent = await _rows(conn, "SELECT count(*) AS n FROM core.memberships WHERE tenant_id = %s AND provided_by IS NOT NULL", (tid,))
        if lent[0]["n"]:
            raise Refused(f"{lent[0]['n']} thành viên do công ty khác cấp (provided_by) — gỡ trước khi tách")
        everything = await all_tables(conn)
        tables = [t for full, (t, mine) in everything.items() if mine and full not in NOT_CARRIED]
        manifest: dict[str, Any] = {
            "format": FORMAT, "exported_at": datetime.now(UTC).isoformat(timespec="seconds"), "by": by, "why": why, "frozen": False,
            "tenant": {"id": str(tid), "name": tenant["name"]}, "ledger": await ledger(conn), "tables": {}, "shared": {}, "not_carried": {}, "files": {}, "files_released": [],
        }
        for t in tables:
            rows, digest = await _dump(conn, _of_company(t, tid, export=True), out / "data" / f"{t.full}.copy")
            manifest["tables"][t.full] = {"rows": rows, "sha256": digest, "columns": list(t.columns)}
        for full, reason in NOT_CARRIED.items():
            if full in everything:
                n = await _rows(conn, sql.SQL("SELECT count(*) AS n FROM {} WHERE tenant_id = %s").format(everything[full][0].ident), (tid,))
                manifest["not_carried"][full] = {"rows": n[0]["n"], "why": reason}
        users = await _user_refs(conn, tables, tid)
        members = [r["user_id"] for r in await _rows(conn, "SELECT user_id FROM core.memberships WHERE tenant_id = %s AND active ORDER BY 1", (tid,))]
        shared = (("core.tenants", "id", [tid]), ("core.users", "id", users), ("core.identities", "user_id", members))
        for full, column, ids in shared:
            t = everything[full][0]
            rows, digest = await _dump(conn, _by_ids(t, column, ids), out / "data" / f"{full}.copy")
            manifest["shared"][full] = {"rows": rows, "sha256": digest, "columns": list(t.columns)}
        released: list[str] = []
        for f in await _rows(conn, "SELECT object_key, sha256, size_bytes, released_at FROM core.files WHERE tenant_id = %s ORDER BY 1", (tid,)):
            src = root / f["object_key"]
            if not src.is_file():
                if f["released_at"] is None:   # sổ nói file CÒN DÙNG mà kho không có ⇒ mất dữ liệu, không phải hết hạn lưu — không xuất tiếp
                    raise Refused(f"File {f['object_key']} còn được dùng (chưa thu hồi) nhưng không có trong kho — khôi phục file hoặc xử dòng sổ trước khi xuất")
                released.append(f["object_key"])   # đã thu hồi + kho đã dọn theo hạn lưu: dòng sổ vẫn đi, thân file không còn là đúng
                continue
            dst = out / "files" / f["object_key"]
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            digest, size = _sha_file(dst), dst.stat().st_size
            if (digest, size) != (f["sha256"], f["size_bytes"]):   # sổ ↔ thân file nguồn ↔ bản chép: cả ba phải là một
                raise Refused(f"File {f['object_key']} trong kho khác mã băm / cỡ ghi ở sổ file — file nguồn hỏng, không xuất")
            manifest["files"][f["object_key"]] = {"sha256": digest, "size": size}
        manifest["files_released"] = released
        manifest["integrity"] = await integrity(conn, tid)
        manifest["load_triggers"] = await load_triggers(conn, [*SHARED, *(t.full for t in tables)])
        _refuse_bad_policies(manifest["load_triggers"], manifest["integrity"])
        (out / MANIFEST).write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
        return manifest
    except BaseException:
        shutil.rmtree(out, ignore_errors=True)
        raise
    finally:
        await conn.rollback()
        await conn.close()


SHARED = ("core.tenants", "core.users", "core.identities")


def read_manifest(src: Path) -> dict[str, Any]:
    """Đọc + kiểm gói TRƯỚC khi đụng đích: gói là dữ liệu từ ngoài vào — mã công ty phải là UUID chuẩn, khoá file đúng khuôn của công ty đó, tên bảng
    đúng khuôn, không đường dẫn thoát thư mục, không liên kết tượng trưng."""
    manifest = json.loads((src / MANIFEST).read_text(encoding="utf-8"))
    if manifest.get("format") != FORMAT:
        raise Refused(f"Gói xuất định dạng {manifest.get('format')} — công cụ này đọc định dạng {FORMAT}")
    tid = str(manifest["tenant"]["id"])
    try:
        canonical = str(UUID(tid))
    except ValueError as e:
        raise Refused("Mã công ty trong gói không phải UUID") from e
    if tid != canonical:
        raise Refused("Mã công ty trong gói không ở dạng UUID chuẩn")
    if tuple(manifest["shared"]) != SHARED:
        raise Refused("Phần bảng dùng chung của gói không đúng danh sách")
    for full in (*manifest["shared"], *manifest["tables"]):
        if not re.fullmatch(r"[a-z_][a-z0-9_]*\.[a-z_][a-z0-9_]*", full):
            raise Refused(f"Tên bảng lạ trong gói: {full!r}")
    key_ok = re.compile(rf"t/{re.escape(tid)}/[0-9a-f-]{{36}}")
    for key in (*manifest["files"], *manifest["files_released"]):
        if not key_ok.fullmatch(key):
            raise Refused(f"Khoá file không thuộc công ty / sai khuôn: {key!r}")
    for path in src.rglob("*"):
        if path.is_symlink():
            raise Refused(f"Gói có liên kết tượng trưng ({path.relative_to(src)}) — không nhập")
    expected = {f"data/{full}.copy" for full in (*manifest["shared"], *manifest["tables"])} | {f"files/{k}" for k in manifest["files"]} | {MANIFEST}
    present = {str(p.relative_to(src)) for p in src.rglob("*") if p.is_file()}
    if present != expected:
        raise Refused(f"Gói thừa / thiếu file so với bảng kê: {sorted(present ^ expected)[:6]}")
    return manifest


async def _check_target(conn: Conn, manifest: dict[str, Any], *, empty: bool) -> dict[str, Table]:
    """Đích cùng sổ migration + cùng bảng / cột như nguồn; ``empty`` ⇒ chưa có công ty / người dùng nào."""
    theirs, ours = [tuple(x) for x in manifest["ledger"]], [tuple(x) for x in await ledger(conn)]
    if theirs != ours:
        diff = sorted(set(theirs) ^ set(ours))[:6]
        raise Refused(f"Sổ migration của đích khác nguồn ({len(theirs)} mục ở nguồn, {len(ours)} ở đích) — cài đúng phiên bản lõi + gói rồi nhập lại. Lệch: {diff}")
    everything = await all_tables(conn)
    here = {full: t for full, (t, mine) in everything.items() if mine and full not in NOT_CARRIED}
    if set(here) != set(manifest["tables"]):
        raise Refused(f"Danh sách bảng công ty của đích khác nguồn: {sorted(set(here) ^ set(manifest['tables']))[:8]}")
    for full, spec in {**manifest["tables"], **manifest["shared"]}.items():
        if list(everything[full][0].columns) != spec["columns"]:
            raise Refused(f"Cột của {full} ở đích khác nguồn")
    if empty:
        for full in ("core.tenants", "core.users"):
            n = await _rows(conn, f"SELECT count(*) AS n FROM {full}")
            if n[0]["n"]:
                raise Refused(f"Đích không trống: {full} có {n[0]['n']} dòng — chỉ nhập vào bản cài trống")
    return {**here, **{full: everything[full][0] for full in manifest["shared"]}}


async def _compare(conn: Conn, manifest: dict[str, Any], tables: dict[str, Table]) -> list[str]:
    """Tính lại mã băm nội dung từng bảng ở đích; trả danh sách bảng lệch."""
    tid = UUID(manifest["tenant"]["id"])
    off: list[str] = []
    for full, spec in manifest["tables"].items():
        rows, digest = await _dump(conn, _of_company(tables[full], tid), None)
        if (rows, digest) != (spec["rows"], spec["sha256"]):
            off.append(f"{full}: nguồn {spec['rows']} dòng, đích {rows} dòng" + ("" if rows != spec["rows"] else " (cùng số dòng, khác nội dung)"))
    for full, spec in manifest["shared"].items():
        t = tables[full]
        rows, digest = await _dump(conn, sql.SQL("SELECT {} FROM {} ORDER BY {}").format(t.cols, t.ident, t.order), None)
        if (rows, digest) != (spec["rows"], spec["sha256"]):
            off.append(f"{full}: nguồn {spec['rows']} dòng, đích {rows} dòng")
    return off


async def _toggle(conn: Conn, loaded: list[str]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Khoá ngoại chưa hoãn được + trigger được khai ``skip`` — đúng những thứ sẽ đổi rồi trả lại. Trigger RÀNG BUỘC và trigger khai ``keep`` ở lại và chạy
    lúc nạp; trigger chỉ bắn lúc UPDATE / DELETE không bị đụng (một lượt nạp chỉ INSERT)."""
    fks = await _rows(conn, """
        SELECT k.conrelid::regclass::text AS tbl, k.conname AS name FROM pg_constraint k JOIN pg_namespace n ON n.oid = k.connamespace
         WHERE k.contype = 'f' AND NOT k.condeferrable AND k.conparentid = 0 AND n.nspname NOT IN ('pg_catalog', 'information_schema', 'dbos') ORDER BY 1, 2""")
    return fks, await load_triggers(conn, loaded)


def _tbl(regclass: str) -> sql.Composed:
    schema, _, name = regclass.partition(".")
    return sql.SQL("{}.{}").format(sql.Identifier(schema.strip('"')), sql.Identifier(name.strip('"')))


async def _has_company(owner_url: str, tid: str) -> bool:
    conn = await _connect(owner_url)
    try:
        return bool(await _rows(conn, "SELECT 1 FROM core.tenants WHERE id::text = %s", (tid,)))
    finally:
        await conn.close()


async def _load(conn: Conn, src: Path, manifest: dict[str, Any]) -> None:
    """Nạp + kiểm trong giao dịch đang mở của ``conn`` (bên gọi commit). Lệch ⇒ ``Refused``, bên gọi hoàn."""
    tid = manifest["tenant"]["id"]
    tables = await _check_target(conn, manifest, empty=True)
    loaded = [*manifest["shared"], *manifest["tables"]]
    fks, triggers = await _toggle(conn, loaded)
    if triggers != manifest["load_triggers"]:   # cùng sổ migration ⇒ phải giống hệt; khác = đích bị sửa tay / gói cài lệch
        raise Refused("Trigger + chính sách phục hồi của đích khác nguồn — đích không phải bản cài sạch cùng phiên bản")
    skipped = [t for t in triggers if t["action"] == "skip"]
    for fk in fks:
        await conn.execute(sql.SQL("ALTER TABLE {} ALTER CONSTRAINT {} DEFERRABLE INITIALLY DEFERRED").format(_tbl(fk["tbl"]), sql.Identifier(fk["name"])))
    for tg in skipped:
        await conn.execute(sql.SQL("ALTER TABLE {} DISABLE TRIGGER {}").format(_tbl(tg["table"]), sql.Identifier(tg["trigger"])))
    for full in (*manifest["shared"], *manifest["tables"]):
        t = tables[full]
        async with conn.cursor().copy(sql.SQL("COPY {} ({}) FROM STDIN").format(t.ident, t.cols)) as copy:
            with (src / "data" / f"{full}.copy").open("rb") as f:
                for block in iter(lambda f=f: f.read(1 << 20), b""):
                    await copy.write(block)
    await conn.execute("SET CONSTRAINTS ALL IMMEDIATE")   # mọi khoá ngoại + mọi trigger ràng buộc (bút toán cân…) được kiểm ở đây, trên toàn bộ dữ liệu vừa nạp
    for fk in fks:
        await conn.execute(sql.SQL("ALTER TABLE {} ALTER CONSTRAINT {} NOT DEFERRABLE").format(_tbl(fk["tbl"]), sql.Identifier(fk["name"])))
    for tg in skipped:
        await conn.execute(sql.SQL("ALTER TABLE {} ENABLE TRIGGER {}").format(_tbl(tg["table"]), sql.Identifier(tg["trigger"])))
    if await _toggle(conn, loaded) != (fks, triggers):
        raise Refused("Khoá ngoại / trigger của đích không trở về như trước khi nạp")
    serials = await _rows(conn, """
        SELECT n.nspname AS schema, c.relname AS name, a.attname AS col, pg_get_serial_sequence(quote_ident(n.nspname) || '.' || quote_ident(c.relname), a.attname) AS seq
          FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE c.relkind = 'r' AND a.attnum > 0 AND NOT a.attisdropped AND n.nspname NOT IN ('pg_catalog', 'information_schema', 'dbos')
           AND pg_get_serial_sequence(quote_ident(n.nspname) || '.' || quote_ident(c.relname), a.attname) IS NOT NULL""")
    for s in serials:
        await conn.execute(sql.SQL("SELECT setval({}, GREATEST((SELECT max({}) FROM {}.{}), 1), (SELECT max({}) FROM {}.{}) IS NOT NULL)").format(
            sql.Literal(s["seq"]), sql.Identifier(s["col"]), sql.Identifier(s["schema"]), sql.Identifier(s["name"]),
            sql.Identifier(s["col"]), sql.Identifier(s["schema"]), sql.Identifier(s["name"])))
    if off := await _compare(conn, manifest, tables):
        raise Refused("Nội dung ở đích khác bảng kê — đã hoàn toàn bộ:\n  " + "\n  ".join(off))
    strangers = await _rows(conn, "SELECT count(*) AS n FROM core.tenants WHERE id::text <> %s", (tid,))
    if strangers[0]["n"]:
        raise Refused("Đích có công ty khác — đã hoàn")
    ledger_rows = {r["object_key"]: (r["sha256"], r["size_bytes"], r["released_at"] is not None)
                   for r in await _rows(conn, "SELECT object_key, sha256, size_bytes, released_at FROM core.files")}
    for key, (digest, size, was_released) in ledger_rows.items():   # sổ file của đích ↔ bảng kê: file còn dùng phải có thân trong gói, đúng mã băm + cỡ
        spec = manifest["files"].get(key)
        if spec is None and not (was_released and key in manifest["files_released"]):
            raise Refused(f"File {key} còn được dùng nhưng gói không có thân file — đã hoàn")
        if spec is not None and (spec["sha256"], spec["size"]) != (digest, size):
            raise Refused(f"File {key}: bảng kê khác sổ file — đã hoàn")
    if set(manifest["files"]) - set(ledger_rows):
        raise Refused("Gói có file không nằm trong sổ file của công ty — đã hoàn")
    await conn.execute("SET LOCAL transaction_read_only = on")   # từ đây tới commit không lệnh nào ghi được nữa — bộ kiểm chỉ đọc
    if (here := await integrity(conn, tid)) != manifest["integrity"]:
        diff = sorted(k for k in set(here) | set(manifest["integrity"]) if here.get(k) != manifest["integrity"].get(k))
        raise Refused(f"Bộ kiểm toàn vẹn ở đích KHÁC nguồn (công cụ chép sai hoặc thiếu) — đã hoàn: {diff}")


def _stage_files(src: Path, manifest: dict[str, Any], staging: Path) -> None:
    staging.mkdir(parents=True)
    for key, spec in manifest["files"].items():
        dst = staging / Path(key).name
        shutil.copyfile(src / "files" / key, dst)
        if (_sha_file(dst), dst.stat().st_size) != (spec["sha256"], spec["size"]):
            raise Refused(f"File {key} chép sang đích bị hỏng — đã hoàn")


async def import_company(owner_url: str, src: Path, *, by: str, why: str, files_dir: str | None = None) -> dict[str, Any]:
    """Nhập gói xuất vào bản cài TRỐNG.

    DB và thư mục file không cùng một giao dịch ⇒ thứ tự cố định + trạng thái đọc lại được từ đĩa:
      (1) file vào thư mục TẠM ``t/.incoming-<mã>`` và kiểm mã băm  →  (2) nạp + kiểm DB, COMMIT  →  (3) đổi tên thư mục tạm vào chỗ.
    Hỏng TRƯỚC commit ⇒ hoàn DB + xoá thư mục tạm, đích lại trống. Tiến trình chết / mất kết nối quanh lúc commit ⇒ KHÔNG đoán, KHÔNG xoá file: lần chạy
    sau hỏi DB "đã có công ty chưa" — có ⇒ kiểm lại nội dung rồi làm nốt bước (3); chưa ⇒ dọn thư mục tạm và nhập lại từ đầu. Chạy lại bao nhiêu lần cũng
    về một trong hai trạng thái: trống, hoặc đủ cả DB lẫn file."""
    root = _files_root(files_dir)
    manifest = read_manifest(src)
    tid = manifest["tenant"]["id"]
    final, staging = root / "t" / tid, root / "t" / f".incoming-{tid}"
    for key, spec in manifest["files"].items():   # kiểm thân file trong gói TRƯỚC khi đụng đích
        if _sha_file(src / "files" / key) != spec["sha256"]:
            raise Refused(f"File {key} trong gói xuất hỏng")
    summary = {"tenant": manifest["tenant"], "tables": len(manifest["tables"]), "rows": sum(t["rows"] for t in manifest["tables"].values()),
               "files": len(manifest["files"]), "by": by, "why": why, "resumed": False, "integrity": manifest["integrity"]}
    if await _has_company(owner_url, tid):
        if not staging.exists():
            raise Refused("Đích không trống: công ty này đã được nhập — dùng lệnh verify để so lại")
        # lượt trước đã commit DB rồi dừng trước bước (3): kiểm DB khớp bảng kê + thư mục tạm đủ file rồi làm nốt
        conn = await _connect(owner_url)
        try:
            await conn.execute("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
            if off := await _compare(conn, manifest, await _check_target(conn, manifest, empty=False)):
                raise Refused("Lượt nhập dở: DB đã có công ty nhưng khác bảng kê — không làm nốt:\n  " + "\n  ".join(off))
        finally:
            await conn.rollback()
            await conn.close()
        if final.exists():
            raise Refused(f"Lượt nhập dở nhưng {final} đã có — xem tay")
        shutil.rmtree(staging)
        _stage_files(src, manifest, staging)
        staging.rename(final)
        return {**summary, "resumed": True}
    if final.exists():
        raise Refused(f"Thư mục file {final} đã có mà DB chưa có công ty — đích không sạch, xem tay")
    shutil.rmtree(staging, ignore_errors=True)   # thư mục tạm của một lượt chết TRƯỚC commit: DB không có gì, dọn và làm lại
    conn = await _connect(owner_url)
    try:
        try:
            _stage_files(src, manifest, staging)
            await _load(conn, src, manifest)
        except BaseException:
            await conn.rollback()
            shutil.rmtree(staging, ignore_errors=True)
            raise
        try:
            await conn.commit()
        except BaseException as e:   # không biết commit đã tới máy chủ chưa ⇒ để nguyên thư mục tạm; lần chạy sau hỏi DB rồi quyết
            raise Refused(f"Mất kết nối lúc commit ({e!r}) — chạy lại lệnh import: nó tự kiểm DB rồi làm nốt hoặc làm lại") from e
    finally:
        await conn.close()
    staging.rename(final)
    return summary


async def verify_company(owner_url: str, src: Path, *, files_dir: str | None = None) -> list[str]:
    """So bản cài hiện tại với bảng kê (không ghi gì) — dùng sau khi nhập, hoặc trước khi mở bản cài cho người dùng."""
    root, manifest = _files_root(files_dir), read_manifest(src)
    conn = await _connect(owner_url)
    try:
        await conn.execute("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
        off = await _compare(conn, manifest, await _check_target(conn, manifest, empty=False))
    finally:
        await conn.rollback()
        await conn.close()
    for key, spec in manifest["files"].items():
        path = root / key
        if not path.is_file() or _sha_file(path) != spec["sha256"]:
            off.append(f"file {key}: thiếu hoặc khác nội dung")
    if (root / "t" / f".incoming-{manifest['tenant']['id']}").exists():
        off.append("còn thư mục file tạm của một lượt nhập dở — chạy lại lệnh import để làm nốt")
    return off


def _print_integrity(found: dict[str, dict[str, Any]]) -> None:
    """Hai kết luận KHÁC nhau: "khớp nguồn" (công cụ chép đúng) và "đủ điều kiện vận hành" (dữ liệu sạch). Đích sai giống nguồn không phải dữ liệu sạch."""
    bad = {k: v for k, v in found.items() if v["violations"]}
    if not bad:
        print(f"  Bộ kiểm toàn vẹn: {len(found)} phép, không vi phạm.")
    else:
        print("  CHƯA ĐỦ ĐIỀU KIỆN VẬN HÀNH — nguồn đã có vi phạm, đi theo nguyên trạng (khớp nguồn ≠ dữ liệu sạch):")
        for k, v in bad.items():
            print(f"    {k}: {v['violations']} (vd {', '.join(v['sample'])})")


async def _show_triggers(owner_url: str) -> int:
    """In từng trigger mà lượt nạp phải quyết + trạng thái khai; trigger chưa khai / lệch dấu kèm câu COMMENT có sẵn dấu để điền vào migration của gói sở hữu."""
    conn = await _connect(owner_url)
    try:
        await conn.execute("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
        triggers = await load_triggers(conn, [*SHARED, *(t.full for t in await company_tables(conn))])
    finally:
        await conn.rollback()
        await conn.close()
    for t in triggers:
        state = t["problem"] or f"{t['action']} {t['reason']}" + (f" check={t['check']}" if t["check"] else "")
        print(f"{t['table']} · {t['trigger']}: {state}")
        if t["problem"]:
            print(f"    COMMENT ON TRIGGER {t['trigger']} ON {t['table']} IS 'restore: <skip|keep|unsupported> <{'|'.join(REASONS)}> [check=…] fp={t['fp']} — <giải thích>';")
    return sum(1 for t in triggers if t["problem"])


def main() -> None:
    ap = argparse.ArgumentParser(prog="python -m barista.tenant_move", description="Xuất một công ty / nhập vào bản cài trống (ADR 0272)")
    ap.add_argument("--owner-url", default=settings.owner_database_url, help="kết nối owner của DB (mặc định: cấu hình bản cài)")
    ap.add_argument("--files-dir", default=None, help="thư mục file (mặc định: cấu hình bản cài)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    ex = sub.add_parser("export")
    ex.add_argument("--tenant", required=True, help="tên hoặc mã công ty")
    ex.add_argument("--out", required=True, type=Path)
    im = sub.add_parser("import")
    im.add_argument("--from", dest="src", required=True, type=Path)
    for p in (ex, im):
        p.add_argument("--by", required=True, help="người vận hành")
        p.add_argument("--why", required=True, help="lý do")
    sub.add_parser("triggers", help="trigger mà lượt nạp phải quyết + chính sách đã khai (mã thoát 1 nếu còn cái chưa khai / lệch dấu)")
    ve = sub.add_parser("verify")
    ve.add_argument("--from", dest="src", required=True, type=Path)
    a = ap.parse_args()
    try:
        if a.cmd == "triggers":
            if n := asyncio.run(_show_triggers(a.owner_url)):
                raise SystemExit(f"{n} trigger chưa có chính sách phục hồi hợp lệ")
        elif a.cmd == "export":
            m = asyncio.run(export_company(a.owner_url, a.tenant, a.out, by=a.by, why=a.why, files_dir=a.files_dir))
            print(f"Đã xuất “{m['tenant']['name']}”: {len(m['tables'])} bảng, {sum(t['rows'] for t in m['tables'].values())} dòng, "
                  f"{len(m['files'])} file ({len(m['files_released'])} file đã thu hồi, kho không còn) → {a.out}")
            _print_integrity(m["integrity"])
            print("  CHƯA đóng băng công ty (lát sau của ADR 0272): thứ ghi sau lúc xuất không đi theo.")
        elif a.cmd == "import":
            r = asyncio.run(import_company(a.owner_url, a.src, by=a.by, why=a.why, files_dir=a.files_dir))
            if r["resumed"]:
                print("  (làm nốt lượt nhập dở: DB đã có và khớp bảng kê, vừa đưa file vào chỗ)")
            print(f"Đã nhập “{r['tenant']['name']}”: {r['tables']} bảng, {r['rows']} dòng, {r['files']} file — nội dung khớp bảng kê.")
            _print_integrity(r["integrity"])
            print("  Việc tự chạy đang TẮT, kết nối ngoài chưa nối, người dùng đăng nhập lại.")
        else:
            off = asyncio.run(verify_company(a.owner_url, a.src, files_dir=a.files_dir))
            print("Khớp bảng kê." if not off else "LỆCH:\n  " + "\n  ".join(off))
            if off:
                raise SystemExit(1)
    except Refused as e:
        raise SystemExit(f"Từ chối: {e}") from e


if __name__ == "__main__":
    main()
