"""SO HAI DB "GIỐNG HỆT" về schema + quyền + dữ liệu do migration chèn (ADR 0269 mục C — bản gốc mới ≡ chuỗi cũ; dùng lại cho lần nén sau, hay để
kiểm một migration viết lại cho ra đúng DB cũ).

    python scripts/schema_compare.py snapshot <url DB> > a.json      # ảnh chụp một DB (đọc danh mục hệ thống, không ghi gì)
    python scripts/schema_compare.py diff <a> <b>                    # a / b: file ảnh chụp hoặc url DB; in chỗ lệch, mã thoát 1 nếu có

Ảnh chụp gồm (mọi schema trừ của hệ thống): extension · schema · bảng (chủ, cờ bật / ép RLS, loại, tuỳ chọn) · cột THEO THỨ TỰ (kiểu, mặc định, NOT NULL,
identity, generated, collation) · ràng buộc (kể cả loại trừ, NOT VALID, trì hoãn) · chỉ mục · sequence (tham số + giá trị hiện tại) · view · hàm / thủ tục
(nguyên văn + chủ) · trigger (+ bật / tắt) · kiểu · chính sách RLS · chú thích · quyền trên schema / bảng / cột / sequence / hàm · default privileges ·
quyền + cài đặt mức DB (không tính tên DB) · cài đặt của vai · MỌI DÒNG của mọi bảng. Chạy trên DB vừa migrate (chưa nạp gì) thì "mọi dòng" = dữ liệu do
migration chèn.

Không so (có chủ ý, in ở đầu kết quả): sổ migration (``public.barista_pack_migrations`` — so riêng: mỗi gói ghi những mục nào); cột ngẫu nhiên / thời điểm
của dòng hệ thống (``MASKED``).
"""

import json
import sys
from typing import Any, LiteralString

import psycopg
from psycopg import sql

SYSTEM = ("pg_catalog", "information_schema", "pg_toast")
LEDGER = "public.barista_pack_migrations"
# dòng hệ thống có cột ngẫu nhiên / thời điểm theo từng DB: so SỰ CÓ MẶT của dòng, che giá trị cột
MASKED = {"core.session_key": ("key", "created_at")}
NS: LiteralString = "n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname NOT LIKE 'pg\\_toast%%' AND n.nspname NOT LIKE 'pg\\_temp%%'"

QUERIES: dict[str, LiteralString] = {
    "extension": "SELECT e.extname, n.nspname FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace WHERE e.extname <> 'plpgsql'",
    "schema": f"SELECT n.nspname, pg_get_userbyid(n.nspowner), n.nspacl::text[] FROM pg_namespace n WHERE {NS}",
    "relation": f"""SELECT n.nspname || '.' || c.relname, c.relkind::text, pg_get_userbyid(c.relowner), c.relrowsecurity, c.relforcerowsecurity,
                          c.relpersistence::text, c.reloptions, c.relacl::text[], c.relreplident::text,
                          CASE WHEN c.relkind IN ('v', 'm') THEN pg_get_viewdef(c.oid) END,
                          (SELECT array_agg(i.inhparent::regclass::text ORDER BY i.inhseqno) FROM pg_inherits i WHERE i.inhrelid = c.oid),
                          pg_get_partkeydef(c.oid)
                   FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE {NS} AND c.relkind IN ('r', 'p', 'v', 'm', 'f')""",
    "column": f"""SELECT n.nspname || '.' || c.relname || '.' || a.attname,
                        row_number() OVER (PARTITION BY c.oid ORDER BY a.attnum), format_type(a.atttypid, a.atttypmod), a.attnotnull,
                        pg_get_expr(d.adbin, d.adrelid), a.attidentity::text, a.attgenerated::text,
                        (SELECT co.collname FROM pg_collation co WHERE co.oid = a.attcollation AND co.collname <> 'default'),
                        a.attacl::text[], a.attstorage::text, a.attstattarget, a.attoptions
                 FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid JOIN pg_namespace n ON n.oid = c.relnamespace
                 LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
                 WHERE {NS} AND c.relkind IN ('r', 'p', 'v', 'm', 'f') AND a.attnum > 0 AND NOT a.attisdropped""",
    "constraint": f"""SELECT n.nspname || '.' || coalesce(c.relname, t.typname) || '.' || k.conname, k.contype::text, pg_get_constraintdef(k.oid),
                            k.condeferrable, k.condeferred, k.convalidated, k.conenforced
                     FROM pg_constraint k JOIN pg_namespace n ON n.oid = k.connamespace
                     LEFT JOIN pg_class c ON c.oid = k.conrelid LEFT JOIN pg_type t ON t.oid = k.contypid WHERE {NS}""",
    "index": f"""SELECT n.nspname || '.' || i.relname, t.relname, pg_get_indexdef(x.indexrelid), x.indisunique, x.indisprimary, x.indisvalid,
                       x.indisclustered, x.indisreplident, i.reloptions
                FROM pg_index x JOIN pg_class i ON i.oid = x.indexrelid JOIN pg_class t ON t.oid = x.indrelid
                JOIN pg_namespace n ON n.oid = i.relnamespace WHERE {NS}""",
    "sequence": f"""SELECT n.nspname || '.' || c.relname, pg_get_userbyid(c.relowner), format_type(s.seqtypid, NULL), s.seqstart, s.seqincrement,
                          s.seqmax, s.seqmin, s.seqcache, s.seqcycle, c.relacl::text[],
                          (SELECT d.refobjid::regclass::text || '.' || a.attname || '/' || d.deptype::text FROM pg_depend d
                           JOIN pg_attribute a ON a.attrelid = d.refobjid AND a.attnum = d.refobjsubid
                           WHERE d.classid = 'pg_class'::regclass AND d.objid = c.oid AND d.deptype IN ('a', 'i') LIMIT 1),
                          (SELECT ARRAY[ps.last_value::text] FROM pg_sequences ps WHERE ps.schemaname = n.nspname AND ps.sequencename = c.relname)
                   FROM pg_sequence s JOIN pg_class c ON c.oid = s.seqrelid JOIN pg_namespace n ON n.oid = c.relnamespace WHERE {NS}""",
    "function": f"""SELECT n.nspname || '.' || p.proname || '(' || pg_get_function_identity_arguments(p.oid) || ')', p.prokind::text,
                          pg_get_userbyid(p.proowner), p.proacl::text[],
                          CASE WHEN p.prokind IN ('f', 'p') THEN pg_get_functiondef(p.oid) ELSE p.prosrc END, p.proconfig, p.provolatile::text,
                          p.prosecdef, p.proleakproof, p.proisstrict, p.proparallel::text, pg_get_function_result(p.oid)
                   FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
                   WHERE {NS} AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid = 'pg_proc'::regclass AND d.objid = p.oid AND d.deptype = 'e')""",
    "trigger": f"""SELECT n.nspname || '.' || c.relname || '.' || t.tgname, pg_get_triggerdef(t.oid), t.tgenabled::text
                  FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid JOIN pg_namespace n ON n.oid = c.relnamespace
                  WHERE {NS} AND NOT t.tgisinternal""",
    "event_trigger": "SELECT evtname, evtevent, evtfoid::regproc::text, evtenabled::text, evttags FROM pg_event_trigger",
    "type": f"""SELECT n.nspname || '.' || t.typname, t.typtype::text, pg_get_userbyid(t.typowner), format_type(t.typbasetype, t.typtypmod), t.typnotnull,
                      t.typdefault, t.typacl::text[],
                      (SELECT array_agg(e.enumlabel::text ORDER BY e.enumsortorder) FROM pg_enum e WHERE e.enumtypid = t.oid),
                      (SELECT array_agg(a.attname || ' ' || format_type(a.atttypid, a.atttypmod) ORDER BY a.attnum) FROM pg_attribute a
                       WHERE a.attrelid = t.typrelid AND a.attnum > 0 AND NOT a.attisdropped)
               FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace
               WHERE {NS} AND t.typtype IN ('e', 'd', 'c', 'r', 'm')
                 AND (t.typrelid = 0 OR (SELECT c.relkind FROM pg_class c WHERE c.oid = t.typrelid) = 'c')
                 AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid = 'pg_type'::regclass AND d.objid = t.oid AND d.deptype = 'e')""",
    "policy": f"""SELECT n.nspname || '.' || c.relname || '.' || p.polname, p.polcmd::text, p.polpermissive,
                        (SELECT array_agg(CASE WHEN r = 0 THEN 'public' ELSE pg_get_userbyid(r) END ORDER BY 1) FROM unnest(p.polroles) r),
                        pg_get_expr(p.polqual, p.polrelid), pg_get_expr(p.polwithcheck, p.polrelid)
                 FROM pg_policy p JOIN pg_class c ON c.oid = p.polrelid JOIN pg_namespace n ON n.oid = c.relnamespace WHERE {NS}""",
    "rule": f"""SELECT n.nspname || '.' || c.relname || '.' || r.rulename, pg_get_ruledef(r.oid) FROM pg_rewrite r
               JOIN pg_class c ON c.oid = r.ev_class JOIN pg_namespace n ON n.oid = c.relnamespace WHERE {NS} AND r.rulename <> '_RETURN'""",
    "comment": """SELECT d.classoid::regclass::text || ' ' || pg_describe_object(d.classoid, d.objoid, d.objsubid), d.description
                  FROM pg_description d
                  WHERE d.classoid <> 'pg_extension'::regclass AND d.objoid >= 16384
                    AND NOT EXISTS (SELECT 1 FROM pg_depend x WHERE x.classid = d.classoid AND x.objid = d.objoid AND x.deptype = 'e')""",
    "default_acl": """SELECT pg_get_userbyid(a.defaclrole) || '/' || coalesce(a.defaclnamespace::regnamespace::text, '*') || '/' || a.defaclobjtype::text,
                             a.defaclacl::text[] FROM pg_default_acl a""",
    "operator_cast_etc": f"""SELECT 'operator ' || n.nspname || '.' || o.oprname || '(' || o.oprleft::regtype || ',' || o.oprright::regtype || ')', o.oprcode::text
                            FROM pg_operator o JOIN pg_namespace n ON n.oid = o.oprnamespace
                            WHERE {NS} AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid = 'pg_operator'::regclass AND d.objid = o.oid AND d.deptype = 'e')
                            UNION ALL SELECT 'cast ' || c.castsource::regtype || '→' || c.casttarget::regtype, c.castfunc::regproc::text FROM pg_cast c
                            WHERE c.oid >= 16384 AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid = 'pg_cast'::regclass AND d.objid = c.oid AND d.deptype = 'e')
                            UNION ALL SELECT 'publication ' || pubname, puballtables::text FROM pg_publication
                            UNION ALL SELECT 'statistics ' || s.stxnamespace::regnamespace || '.' || s.stxname, pg_get_statisticsobjdef(s.oid) FROM pg_statistic_ext s
                            UNION ALL SELECT 'collation ' || n.nspname || '.' || c.collname, c.collcollate FROM pg_collation c
                            JOIN pg_namespace n ON n.oid = c.collnamespace WHERE {NS}""",
    # mức DB: quyền của vai trên chính DB (không tính tên DB) + cài đặt ALTER DATABASE / ALTER ROLE … IN DATABASE
    "database": """SELECT 'acl', (SELECT array_agg(x ORDER BY x) FROM (SELECT (CASE WHEN a.grantee = 0 THEN 'public' ELSE pg_get_userbyid(a.grantee) END)
                          || ':' || a.privilege_type || CASE WHEN a.is_grantable THEN '*' ELSE '' END AS x
                          FROM pg_database d, aclexplode(coalesce(d.datacl, acldefault('d', d.datdba))) a WHERE d.datname = current_database()) s)
                   UNION ALL SELECT 'owner', ARRAY[pg_get_userbyid(d.datdba)] FROM pg_database d WHERE d.datname = current_database()
                   UNION ALL SELECT 'encoding', ARRAY[pg_encoding_to_char(d.encoding), d.datcollate, d.datctype] FROM pg_database d WHERE d.datname = current_database()
                   UNION ALL SELECT 'setting ' || coalesce(pg_get_userbyid(s.setrole), '*'), s.setconfig FROM pg_db_role_setting s
                   WHERE s.setdatabase = (SELECT oid FROM pg_database WHERE datname = current_database())""",
    "role": """SELECT r.rolname, r.rolsuper, r.rolinherit, r.rolcreaterole, r.rolcreatedb, r.rolcanlogin, r.rolreplication, r.rolbypassrls, r.rolconfig,
                      (SELECT s.setconfig FROM pg_db_role_setting s WHERE s.setrole = r.oid AND s.setdatabase = 0),
                      (SELECT array_agg(pg_get_userbyid(m.roleid) ORDER BY 1) FROM pg_auth_members m WHERE m.member = r.oid)
               FROM pg_roles r WHERE r.rolname LIKE 'barista%%'""",
}


def snapshot(url: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("SET search_path = ''")   # tên trong mọi biểu thức in đủ schema — không phụ thuộc search_path của vai
        conn.execute("SET TRANSACTION READ ONLY")
        can = conn.execute("SELECT rolsuper OR rolbypassrls OR pg_has_role(current_user, 'barista_owner', 'member') FROM pg_roles WHERE rolname = current_user").fetchone()
        if not (can and can[0]):
            raise SystemExit("cần vai đọc được mọi bảng (chủ DB / superuser)")
        conn.execute("SET row_security = off")
        for name, q in QUERIES.items():
            rows = conn.execute(q).fetchall()
            keys = [r[0] for r in rows]
            if len(set(keys)) != len(keys):
                raise SystemExit(f"{name}: khoá trùng {sorted(k for k in set(keys) if keys.count(k) > 1)[:3]}")
            out[name] = {r[0]: json.loads(json.dumps(list(r[1:]), default=str)) for r in rows}
        tables = [k for k, v in out["relation"].items() if v[0] in ("r", "p")]
        data: dict[str, list[str]] = {}
        ledger: dict[str, list[str]] = {}
        for t in sorted(tables):
            schema, _, rel = t.partition(".")
            ident = sql.Identifier(schema, rel)
            if t == LEDGER:
                for pack, name in conn.execute(sql.SQL("SELECT pack, name FROM {} ORDER BY 1, 2").format(ident)).fetchall():
                    ledger.setdefault(pack, []).append(name)
                continue
            rows = [r[0] for r in conn.execute(sql.SQL("SELECT to_jsonb(t) FROM {} t").format(ident)).fetchall()]
            for r in rows:
                for col in MASKED.get(t, ()):
                    r[col] = "<che>"
            if rows:
                data[t] = sorted(json.dumps(r, sort_keys=True, ensure_ascii=False) for r in rows)
        out["data"] = data
        out["ledger"] = ledger
    return out


def load(src: str) -> dict[str, Any]:
    return snapshot(src) if src.startswith(("postgres://", "postgresql://")) else json.loads(open(src).read())


def diff(a: dict[str, Any], b: dict[str, Any]) -> list[str]:
    out: list[str] = []
    for section in sorted((set(a) | set(b)) - {"ledger"}):
        x, y = a.get(section, {}), b.get(section, {})
        for k in sorted(set(x) | set(y)):
            if k not in y:
                out.append(f"[{section}] CHỈ A có: {k}")
            elif k not in x:
                out.append(f"[{section}] CHỈ B có: {k}")
            elif x[k] != y[k]:
                out.append(f"[{section}] LỆCH {k}\n      A: {json.dumps(x[k], ensure_ascii=False)[:1500]}\n      B: {json.dumps(y[k], ensure_ascii=False)[:1500]}")
    return out


def main() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "snapshot":
        json.dump(snapshot(sys.argv[2]), sys.stdout, ensure_ascii=False, indent=1, sort_keys=True)
        return 0
    if len(sys.argv) == 4 and sys.argv[1] == "diff":
        a, b = load(sys.argv[2]), load(sys.argv[3])
        found = diff(a, b)
        count = {s: len(v) for s, v in a.items() if s != "ledger"}
        print(f"So {sum(count.values())} mục của A ({', '.join(f'{s} {n}' for s, n in sorted(count.items()) if n)}); "
              f"dòng dữ liệu: {sum(len(v) for v in a['data'].values())} ở {len(a['data'])} bảng. Che: {MASKED}. Sổ migration so riêng.")
        print(f"Sổ migration A: {', '.join(f'{p}×{len(n)}' for p, n in sorted(a['ledger'].items()))}")
        print(f"Sổ migration B: {', '.join(f'{p}×{len(n)}' for p, n in sorted(b['ledger'].items()))}")
        print("\n".join(found) if found else "KHỚP: không lệch mục nào")
        return 1 if found else 0
    raise SystemExit(__doc__)


if __name__ == "__main__":
    sys.exit(main())
