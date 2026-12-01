-- module: core
-- CÔNG TY ĐÓNG BĂNG (ADR 0272): một trạng thái trên ``core.tenants`` + MỘT bộ chặn ghi trên mọi bảng công ty (bảng có ``tenant_id``). Công ty đang đóng băng
-- ⇒ mọi INSERT / UPDATE / DELETE lên dòng của nó bị từ chối, bất kể đường nào (cửa lệnh, việc nền, webhook, tệp) và role nào (app lẫn owner); đọc không đổi.
-- Bật / tắt chỉ qua công cụ của người vận hành (``python -m barista.tenant_move freeze|thaw``) — không có lệnh nào trong app, không có biến phiên nào bỏ chặn.
--
-- HÀNG RÀO ĐỒNG THỜI. Chỉ đọc cờ là chưa đủ: một giao dịch đang ghi dở có thể đã qua bộ chặn trước lúc đóng băng rồi commit SAU lúc xuất. Nên mỗi lượt ghi
-- giữ một khoá tư vấn CHUNG theo công ty tới hết giao dịch; lệnh đóng băng lấy khoá ĐỘC QUYỀN cùng khoá đó ⇒ chờ mọi giao dịch đang ghi công ty ấy kết thúc
-- rồi mới đặt cờ. Lượt ghi tới sau xếp hàng sau lệnh đóng băng, được khoá thì đọc cờ bằng ảnh MỚI (READ COMMITTED: mỗi câu trong hàm một ảnh) ⇒ bị từ chối.
-- Giao dịch REPEATABLE READ / SERIALIZABLE đọc bằng ảnh cũ nên khoá thêm dòng công ty (FOR SHARE): cờ đổi sau ảnh của nó ⇒ lỗi tuần tự hoá (40001), không ghi lọt.
--
-- Migration này lấy khoá mạnh trên MỌI bảng công ty đang có ⇒ khai ở ``deployment.json`` (cần dừng dịch vụ). Bảng tạo SAU (bản gốc của gói khác trên DB mới,
-- bảng mới, gói ngoài) do bộ chạy migration gắn ở cuối mỗi lượt (``core.guard_frozen_missing`` — ``kernel/migrate.py``): gói không phải làm gì.

ALTER TABLE core.tenants
    ADD COLUMN frozen_at timestamptz,
    ADD COLUMN frozen_by text,
    ADD COLUMN frozen_why text,
    ADD CONSTRAINT tenants_frozen_whole CHECK ((frozen_at IS NULL AND frozen_by IS NULL AND frozen_why IS NULL)
                                               OR (frozen_at IS NOT NULL AND btrim(frozen_by) <> '' AND btrim(frozen_why) <> ''));
COMMENT ON COLUMN core.tenants.frozen_at IS 'Công ty đóng băng từ lúc nào (ADR 0272): khác NULL ⇒ mọi ghi lên dòng của công ty bị từ chối (core.frozen_guard). Chỉ công cụ vận hành đặt';
COMMENT ON COLUMN core.tenants.frozen_why IS 'Lý do đóng băng — hiện cho người dùng trong câu từ chối ghi';

CREATE FUNCTION core.frozen_lock_class() RETURNS integer LANGUAGE sql IMMUTABLE AS $$ SELECT 272 $$;
COMMENT ON FUNCTION core.frozen_lock_class() IS 'Lớp khoá tư vấn (số thứ nhất của khoá hai-số) của hàng rào đóng băng; số thứ hai = hashtext(mã công ty)';

CREATE FUNCTION core.frozen_guard() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog'
    AS $$
DECLARE
    ids uuid[] := CASE TG_OP WHEN 'INSERT' THEN ARRAY[NEW.tenant_id] WHEN 'DELETE' THEN ARRAY[OLD.tenant_id]
                             ELSE ARRAY[OLD.tenant_id] || CASE WHEN NEW.tenant_id IS DISTINCT FROM OLD.tenant_id THEN ARRAY[NEW.tenant_id] ELSE '{}'::uuid[] END END;
    t uuid;
    at_ timestamptz;
    why text;
BEGIN
    FOREACH t IN ARRAY ids LOOP
        CONTINUE WHEN t IS NULL;
        PERFORM pg_advisory_xact_lock_shared(core.frozen_lock_class(), hashtext(t::text));
        IF current_setting('transaction_isolation') = 'read committed' THEN
            SELECT x.frozen_at, x.frozen_why INTO at_, why FROM core.tenants x WHERE x.id = t;
        ELSE
            SELECT x.frozen_at, x.frozen_why INTO at_, why FROM core.tenants x WHERE x.id = t FOR SHARE;
        END IF;
        IF at_ IS NOT NULL THEN
            IF TG_NARGS > 0 AND TG_ARGV[0] = 'drop' THEN
                RETURN NULL;
            END IF;
            RAISE EXCEPTION USING ERRCODE = '55BF1', MESSAGE = 'Công ty đang khoá ghi: ' || why,
                                  HINT = 'core.tenants.frozen_at — mở lại chỉ bằng công cụ vận hành (tenant_move thaw)';
        END IF;
    END LOOP;
    RETURN CASE TG_OP WHEN 'DELETE' THEN OLD ELSE NEW END;
END $$;
REVOKE ALL ON FUNCTION core.frozen_guard() FROM PUBLIC;

CREATE PROCEDURE core.guard_frozen(IN tbl regclass, IN mode text DEFAULT 'refuse')
    LANGUAGE plpgsql
    AS $$
BEGIN
    IF mode NOT IN ('refuse', 'drop') THEN
        RAISE EXCEPTION 'core.guard_frozen: chế độ lạ % (refuse = từ chối ghi · drop = lặng lẽ bỏ dòng, chỉ cho bảng đo đếm phụ của lượt ĐỌC)', mode;
    END IF;
    EXECUTE format('DROP TRIGGER IF EXISTS frozen_guard ON %s', tbl);
    EXECUTE format('CREATE TRIGGER frozen_guard BEFORE INSERT OR DELETE OR UPDATE ON %s FOR EACH ROW EXECUTE FUNCTION core.frozen_guard(%L)', tbl, mode);
END $$;
COMMENT ON PROCEDURE core.guard_frozen(regclass, text) IS 'Gắn bộ chặn đóng băng cho một bảng công ty. Gói chỉ gọi khi muốn chế độ drop cho bảng đo đếm của mình; mặc định do bộ chạy migration gắn';

CREATE FUNCTION core.frozen_unguarded() RETURNS SETOF regclass
    LANGUAGE sql STABLE
    SET search_path TO 'pg_catalog'
    AS $$
    SELECT c.oid::regclass FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
     WHERE c.relkind IN ('r', 'p') AND n.nspname NOT IN ('pg_catalog', 'information_schema', 'pg_toast', 'dbos') AND n.nspname NOT LIKE 'pg_temp%'
       AND EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid = c.oid AND a.attname = 'tenant_id' AND NOT a.attisdropped)
       AND NOT EXISTS (SELECT 1 FROM pg_trigger g WHERE g.tgrelid = c.oid AND g.tgname = 'frozen_guard' AND g.tgenabled = 'O'
                          AND g.tgfoid = 'core.frozen_guard()'::regprocedure AND (g.tgtype & 31) = 31)
     ORDER BY 1
$$;
COMMENT ON FUNCTION core.frozen_unguarded() IS 'Bảng công ty CHƯA có bộ chặn đóng băng đang bật (đúng hàm, BEFORE ROW INSERT+DELETE+UPDATE). Phải rỗng: lệnh đóng băng từ chối khi còn dòng nào';

CREATE PROCEDURE core.guard_frozen_missing()
    LANGUAGE plpgsql
    AS $$
DECLARE
    t regclass;
BEGIN
    FOR t IN SELECT core.frozen_unguarded() LOOP
        CALL core.guard_frozen(t);
    END LOOP;
END $$;
COMMENT ON PROCEDURE core.guard_frozen_missing() IS 'Gắn bộ chặn (chế độ refuse) cho mọi bảng công ty chưa có — bộ chạy migration gọi ở cuối MỖI lượt';

CALL core.guard_frozen('core.usage_reads', 'drop');   -- số đếm lượt ĐỌC: xem một công ty đóng băng không được lỗi, cũng không ghi gì
CALL core.guard_frozen_missing();

-- DÒNG CÔNG TY (``core.tenants``) không có ``tenant_id`` nên không mang ``frozen_guard`` — nhưng nó là dữ liệu của công ty và đi theo gói xuất (múi giờ, quốc
-- gia, hạn lưu: role app sửa được). Bộ chặn riêng: đang đóng băng ⇒ chỉ nhận ĐÚNG MỘT thay đổi là mở băng (ba cột khoá về NULL, không cột nào khác đổi); xoá
-- bị từ chối; lúc đóng băng cũng không được đổi kèm cột nào khác. Role app không có quyền trên ba cột khoá (GRANT theo cột) ⇒ chỉ kết nối owner mở được.
CREATE FUNCTION core.tenant_frozen_guard() RETURNS trigger
    LANGUAGE plpgsql
    SET search_path TO 'pg_catalog'
    AS $$
DECLARE
    lock_cols text[] := ARRAY['frozen_at', 'frozen_by', 'frozen_why'];
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.frozen_at IS NOT NULL THEN
            RAISE EXCEPTION USING ERRCODE = '55BF1', MESSAGE = 'Công ty đang khoá ghi: ' || OLD.frozen_why, HINT = 'xoá công ty đang đóng băng: mở băng và xoá trong cùng một giao dịch';
        END IF;
        RETURN OLD;
    END IF;
    IF (OLD.frozen_at IS NOT NULL OR NEW.frozen_at IS NOT NULL) AND (to_jsonb(NEW) - lock_cols) IS DISTINCT FROM (to_jsonb(OLD) - lock_cols) THEN
        RAISE EXCEPTION USING ERRCODE = '55BF1', MESSAGE = 'Công ty đang khoá ghi: ' || coalesce(OLD.frozen_why, NEW.frozen_why),
                              HINT = 'core.tenants: lúc đóng băng / đang đóng băng không đổi được cấu hình công ty';
    END IF;
    IF OLD.frozen_at IS NOT NULL AND NEW.frozen_at IS NOT NULL
       AND (NEW.frozen_at, NEW.frozen_by, NEW.frozen_why) IS DISTINCT FROM (OLD.frozen_at, OLD.frozen_by, OLD.frozen_why) THEN
        RAISE EXCEPTION USING ERRCODE = '55BF1', MESSAGE = 'Công ty đang khoá ghi: ' || OLD.frozen_why, HINT = 'đổi mốc / lý do đóng băng: mở băng rồi đóng lại';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER tenant_frozen_guard BEFORE DELETE OR UPDATE ON core.tenants FOR EACH ROW EXECUTE FUNCTION core.tenant_frozen_guard();

-- HỢP ĐỒNG PHỤC HỒI: khai MỘT lần trên hàm cho mọi trigger frozen_guard (``tenant_move.load_triggers`` — dấu tính trên thân + cấu hình hàm).
COMMENT ON FUNCTION core.frozen_guard() IS 'restore: skip rule fp=639853bd3f11 — luật lúc ghi của công ty đang đóng băng; gói xuất mang nguyên trạng thái khoá trong dòng core.tenants, lượt nạp ghi vào chính công ty đang khoá đó';
