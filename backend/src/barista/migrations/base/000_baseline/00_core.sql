-- module: core
-- BẢN GỐC (ADR 0269 mục C): trạng thái schema của module sau toàn bộ chuỗi migration trước đó — sinh từ DB đã migrate, đã so khớp
-- với chuỗi cũ (scripts/schema_compare.py). Lịch sử + lý do từng thay đổi: docs/migrations-history.md. Thay đổi mới = file NNN_*.sql mới.
SET LOCAL check_function_bodies = off;

CREATE SCHEMA core;
GRANT USAGE ON SCHEMA core TO barista_app;

CREATE EXTENSION IF NOT EXISTS btree_gist WITH SCHEMA public;
CREATE EXTENSION IF NOT EXISTS unaccent WITH SCHEMA public;

-- ── Hàm ──────────────────────────────────────────────────────────────────────

CREATE FUNCTION core.approvals_immutable() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.decisions IS NOT NULL AND jsonb_array_length(NEW.decisions) > 0 THEN
            RAISE EXCEPTION 'phiếu duyệt %: phiếu mới không được mang sẵn quyết định', NEW.id USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END IF;
    IF NEW.requested_by IS DISTINCT FROM OLD.requested_by OR NEW.run_as IS DISTINCT FROM OLD.run_as OR NEW.tenant_id IS DISTINCT FROM OLD.tenant_id THEN
        RAISE EXCEPTION 'phiếu duyệt %: người xin / công ty / cách chạy không đổi được sau khi tạo (0029)', NEW.id USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;

CREATE FUNCTION core.approvals_separation_of_duties() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
DECLARE
    n_old integer := coalesce(jsonb_array_length(OLD.decisions), 0);
    n_new integer := coalesce(jsonb_array_length(NEW.decisions), 0);
    i integer;
    who uuid;
    earlier uuid[];
BEGIN
    IF n_new < n_old THEN
        RAISE EXCEPTION 'phiếu duyệt %: không xoá quyết định đã ghi', NEW.id USING ERRCODE = 'check_violation';
    END IF;
    IF n_new > n_old + 1 THEN
        RAISE EXCEPTION 'phiếu duyệt %: mỗi lần ghi chỉ thêm MỘT quyết định', NEW.id USING ERRCODE = 'check_violation';
    END IF;
    -- những quyết định cũ phải giữ nguyên người quyết — kiểm ở MỌI lần đổi cột, kể cả không thêm quyết định (đánh dấu stale ghi thêm trường khác thì được)
    FOR i IN 0 .. n_old - 1 LOOP
        IF (OLD.decisions->i->>'user_id') IS DISTINCT FROM (NEW.decisions->i->>'user_id') THEN
            RAISE EXCEPTION 'phiếu duyệt %: không được đổi người đã quyết ở bước %', NEW.id, i USING ERRCODE = 'check_violation';
        END IF;
    END LOOP;
    IF n_new = n_old THEN
        RETURN NEW;   -- không thêm quyết định (stale ghi thêm trường vào quyết định cuối, đổi trạng thái…)
    END IF;
    who := (NEW.decisions->(n_new - 1)->>'user_id')::uuid;
    IF who IS NULL THEN
        RAISE EXCEPTION 'phiếu duyệt %: quyết định thiếu người quyết', NEW.id USING ERRCODE = 'check_violation';
    END IF;
    IF who = NEW.requested_by THEN
        RAISE EXCEPTION 'phiếu duyệt %: người xin không tự duyệt phiếu của mình (0029)', NEW.id USING ERRCODE = 'check_violation';
    END IF;
    SELECT coalesce(array_agg((d->>'user_id')::uuid), '{}') INTO earlier FROM jsonb_array_elements(OLD.decisions) d;
    IF who = ANY(earlier) THEN
        RAISE EXCEPTION 'phiếu duyệt %: một người không duyệt hai bước của cùng phiếu (0029)', NEW.id USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;

CREATE FUNCTION core.can_see(resource text, owner uuid, team uuid) RETURNS boolean
    LANGUAGE sql STABLE
    AS $$
    SELECT CASE core.scope(resource)
        WHEN 'all'  THEN true
        WHEN 'team' THEN (owner IS NOT NULL AND owner = core.me()) OR (team IS NOT NULL AND team = ANY(core.my_teams()))
        WHEN 'unit' THEN (owner IS NOT NULL AND owner = core.me()) OR (team IS NOT NULL AND team = ANY(core.my_units()))
        WHEN 'own'  THEN owner IS NOT NULL AND owner = core.me()
        ELSE false
    END
$$;

CREATE FUNCTION core.claims() RETURNS jsonb
    LANGUAGE plpgsql STABLE
    AS $$
DECLARE
    c pg_catalog.jsonb;
BEGIN
    IF pg_catalog.to_regclass('pg_temp.barista_claims') IS NULL THEN
        RETURN NULL;
    END IF;
    SELECT t.claims INTO c FROM pg_temp.barista_claims t
    WHERE t.k OPERATOR(pg_catalog.=) 1 AND t.xact OPERATOR(pg_catalog.=) pg_catalog.transaction_timestamp();
    RETURN c;
END $$;

CREATE FUNCTION core.compile_subject_visible() RETURNS void
    LANGUAGE plpgsql
    SET check_function_bodies TO 'off'
    AS $$
DECLARE
    arms text;
BEGIN
    SELECT string_agg(format('WHEN %L THEN coalesce(%s(id), false)', s.kind, s.visible_fn), ' ' ORDER BY s.kind) INTO arms
    FROM core.subject_kinds s;
    EXECUTE format('CREATE OR REPLACE FUNCTION core.subject_visible(kind text, id uuid) RETURNS boolean LANGUAGE sql STABLE AS %L',
                   CASE WHEN arms IS NULL THEN 'SELECT false' ELSE format('SELECT CASE kind %s ELSE false END', arms) END);
END $$;

CREATE FUNCTION core.default_entity() RETURNS uuid
    LANGUAGE sql STABLE
    AS $$
    SELECT id FROM core.legal_entities WHERE tenant_id = core.tenant() AND is_default
$$;

CREATE FUNCTION core.ensure_user(p_email text, p_name text) RETURNS uuid
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'core', 'pg_temp'
    AS $_$
DECLARE v_id UUID; v_email TEXT := lower(btrim(p_email));
BEGIN
    IF core.tenant() IS NULL THEN RAISE EXCEPTION 'ensure_user cần phiên đã gắn công ty'; END IF;
    IF v_email !~ '^[^@\s]+@[^@\s]+\.[^@\s]+$' THEN RAISE EXCEPTION 'email không hợp lệ: %', p_email; END IF;
    INSERT INTO core.users (email, name) VALUES (v_email, left(btrim(coalesce(p_name, '')), 120)) ON CONFLICT (email) DO NOTHING;
    SELECT id INTO v_id FROM core.users WHERE email = v_email;
    RETURN v_id;
END $_$;

CREATE FUNCTION core.fill_entity() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog'
    AS $$
BEGIN
    IF NEW.entity_id IS NULL THEN
        SELECT e.id INTO NEW.entity_id FROM core.legal_entities e WHERE e.tenant_id = NEW.tenant_id AND e.is_default;
    END IF;
    RETURN NEW;
END $$;

CREATE FUNCTION core.grants_operator_only() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    -- phiên app (không phải chủ bảng — migration / lệnh vận hành chạy bằng kết nối chủ) không chạy bằng quyền hệ thống ⇒ từ chối
    IF NEW.resource IN ('core.ai_policy', 'core.operator') AND NOT core.is_system()
       AND current_user <> (SELECT pg_get_userbyid(relowner) FROM pg_class WHERE oid = 'core.grants'::regclass) THEN
        RAISE EXCEPTION '% chỉ nhà vận hành cấp (ADR 0193 / 0206)', NEW.resource USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
END $$;

CREATE FUNCTION core.hmac_sha256(key bytea, msg bytea) RETURNS bytea
    LANGUAGE plpgsql IMMUTABLE STRICT
    SET search_path TO 'pg_catalog', 'pg_temp'
    AS $$
DECLARE
    k bytea := key;
    ipad bytea := ''::bytea;
    opad bytea := ''::bytea;
    i integer;
BEGIN
    IF octet_length(k) > 64 THEN
        k := sha256(k);
    END IF;
    k := k || decode(repeat('00', 64 - octet_length(k)), 'hex');
    FOR i IN 0..63 LOOP
        ipad := ipad || set_byte('\x00'::bytea, 0, get_byte(k, i) # 54);
        opad := opad || set_byte('\x00'::bytea, 0, get_byte(k, i) # 92);
    END LOOP;
    RETURN sha256(opad || sha256(ipad || msg));
END $$;

CREATE PROCEDURE core.initplan_policies(IN schemas text[])
    LANGUAGE plpgsql
    AS $$
DECLARE
    r record;
    q text;
    w text;
BEGIN
    FOR r IN SELECT p.polname, format('%I.%I', n.nspname, c.relname) AS tbl,
                    pg_get_expr(p.polqual, p.polrelid) AS q, pg_get_expr(p.polwithcheck, p.polrelid) AS w
             FROM pg_policy p JOIN pg_class c ON c.oid = p.polrelid JOIN pg_namespace n ON n.oid = c.relnamespace
             WHERE n.nspname = ANY (schemas) ORDER BY 2, 1
    LOOP
        q := core.rls_initplan(r.q);
        w := core.rls_initplan(r.w);
        IF q IS DISTINCT FROM r.q OR w IS DISTINCT FROM r.w THEN
            EXECUTE format('ALTER POLICY %I ON %s', r.polname, r.tbl)
                 || coalesce(' USING (' || q || ')', '') || coalesce(' WITH CHECK (' || w || ')', '');
        END IF;
    END LOOP;
END $$;

CREATE FUNCTION core.is_system() RETURNS boolean
    LANGUAGE sql STABLE
    AS $$ SELECT coalesce(core.claims() ->> 'system', 'off') = 'on' $$;

CREATE FUNCTION core.kinds_off() RETURNS text[]
    LANGUAGE sql STABLE
    AS $$ SELECT coalesce(array_agg(s.kind), '{}'::text[]) FROM core.subject_kinds s
          WHERE s.pack <> 'base' AND NOT EXISTS (SELECT 1 FROM core.tenant_packs tp WHERE tp.tenant_id = core.tenant() AND tp.pack = s.pack) $$;

CREATE FUNCTION core.kinds_off_policies() RETURNS void
    LANGUAGE plpgsql
    AS $$
DECLARE
    r record;
    pat constant text := 'core\.subject_visible\(([a-z_.]+), ([a-z_.]+)\)';
    rep constant text := '(coalesce(NOT (\1 = ANY ((SELECT core.kinds_off())::text[])), true) AND core.subject_visible(\1, \2))';
    q text;
    w text;
BEGIN
    FOR r IN SELECT p.polname, p.polrelid,
                    pg_get_expr(p.polqual, p.polrelid) AS qual, pg_get_expr(p.polwithcheck, p.polrelid) AS wc
             FROM pg_policy p
             WHERE (pg_get_expr(p.polqual, p.polrelid) ~ 'core\.subject_visible\(' AND pg_get_expr(p.polqual, p.polrelid) !~ 'kinds_off')
                OR (pg_get_expr(p.polwithcheck, p.polrelid) ~ 'core\.subject_visible\(' AND pg_get_expr(p.polwithcheck, p.polrelid) !~ 'kinds_off')
    LOOP
        q := CASE WHEN r.qual ~ 'core\.subject_visible\(' AND r.qual !~ 'kinds_off' THEN regexp_replace(r.qual, pat, rep, 'g') ELSE r.qual END;
        w := CASE WHEN r.wc ~ 'core\.subject_visible\(' AND r.wc !~ 'kinds_off' THEN regexp_replace(r.wc, pat, rep, 'g') ELSE r.wc END;
        IF q IS NOT NULL AND w IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON %s USING (%s) WITH CHECK (%s)', r.polname, r.polrelid::regclass, q, w);
        ELSIF q IS NOT NULL THEN
            EXECUTE format('ALTER POLICY %I ON %s USING (%s)', r.polname, r.polrelid::regclass, q);
        ELSE
            EXECUTE format('ALTER POLICY %I ON %s WITH CHECK (%s)', r.polname, r.polrelid::regclass, w);
        END IF;
    END LOOP;
    -- không còn chính sách nào gọi subject_visible mà thiếu vế kinds_off (cả USING lẫn WITH CHECK)
    IF EXISTS (SELECT 1 FROM pg_policy p
               WHERE (pg_get_expr(p.polqual, p.polrelid) ~ 'core\.subject_visible\(' AND pg_get_expr(p.polqual, p.polrelid) !~ 'kinds_off')
                  OR (pg_get_expr(p.polwithcheck, p.polrelid) ~ 'core\.subject_visible\(' AND pg_get_expr(p.polwithcheck, p.polrelid) !~ 'kinds_off')) THEN
        RAISE EXCEPTION 'còn chính sách gọi core.subject_visible chưa có vế kinds_off';
    END IF;
END $$;

CREATE FUNCTION core.link_ref() RETURNS uuid
    LANGUAGE sql STABLE
    AS $$ SELECT nullif(core.claims() ->> 'link_ref', '')::uuid $$;

CREATE FUNCTION core.me() RETURNS uuid
    LANGUAGE sql STABLE
    AS $$ SELECT nullif(core.claims() ->> 'user_id', '')::uuid $$;

CREATE FUNCTION core.my_email() RETURNS text
    LANGUAGE sql STABLE
    AS $$ SELECT nullif(core.claims() ->> 'email', '') $$;

CREATE FUNCTION core.my_scopes() RETURNS jsonb
    LANGUAGE sql STABLE
    AS $$ SELECT CASE WHEN core.is_system() THEN NULL ELSE coalesce(core.claims() -> 'scopes', '{}'::jsonb) END $$;

CREATE FUNCTION core.my_teams() RETURNS uuid[]
    LANGUAGE sql STABLE
    AS $$ SELECT coalesce((SELECT array_agg(x::uuid) FROM jsonb_array_elements_text(coalesce(core.claims() -> 'teams', '[]'::jsonb)) AS t(x)), '{}'::uuid[]) $$;

CREATE FUNCTION core.my_units() RETURNS uuid[]
    LANGUAGE sql STABLE
    AS $$ SELECT coalesce((SELECT array_agg(x::uuid) FROM jsonb_array_elements_text(coalesce(core.claims() -> 'member_teams', '[]'::jsonb)) AS t(x)), '{}'::uuid[]) $$;

CREATE FUNCTION core.notify_new() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    PERFORM pg_notify('barista_notifications', NEW.tenant_id::text || ':' || NEW.user_id::text);   -- chỉ mã, không nội dung
    RETURN NEW;
END $$;

CREATE FUNCTION core.open_session(claims text, mac text, ts bigint) RETURNS void
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog', 'core', 'pg_temp'
    AS $$
DECLARE
    secret bytea;   -- không đặt tên "k": trùng cột k của bảng tạm trong INSERT … ON CONFLICT (k)
    want text;
    j jsonb;
    existing regclass := to_regclass('pg_temp.barista_claims');
BEGIN
    SELECT key INTO secret FROM core.session_key WHERE id = 1;
    IF secret IS NULL THEN
        RAISE EXCEPTION 'core.session_key trống — chạy lại migration 057' USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF ts IS NULL OR abs(extract(epoch FROM clock_timestamp()) - ts) > 300 THEN
        RAISE EXCEPTION 'claims phiên quá hạn ký (lệch hơn 5 phút)' USING ERRCODE = 'insufficient_privilege';
    END IF;
    want := encode(core.hmac_sha256(secret, convert_to(claims || ':' || pg_backend_pid()::text || ':' || ts::text, 'UTF8')), 'hex');
    -- so sánh qua băm: thời gian không phụ thuộc vị trí byte khác đầu tiên
    IF mac IS NULL OR sha256(convert_to(want, 'UTF8')) <> sha256(convert_to(mac, 'UTF8')) THEN
        RAISE EXCEPTION 'claims phiên không do lõi cấp (chữ ký sai)' USING ERRCODE = 'insufficient_privilege';
    END IF;
    j := claims::jsonb;
    IF existing IS NOT NULL AND (SELECT relowner FROM pg_catalog.pg_class WHERE oid = existing)
                              IS DISTINCT FROM (SELECT relowner FROM pg_catalog.pg_class WHERE oid = 'core.session_key'::regclass) THEN
        -- bảng tạm cùng tên do app tự tạo (giả claims): không ghi vào đó, không dùng nó
        RAISE EXCEPTION 'bảng claims phiên không do lõi tạo' USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF existing IS NULL THEN
        CREATE TEMP TABLE barista_claims (k smallint PRIMARY KEY, xact timestamptz NOT NULL, claims jsonb NOT NULL) ON COMMIT PRESERVE ROWS;
        EXECUTE format('GRANT SELECT ON pg_temp.barista_claims TO %I', session_user);   -- app đọc, không ghi / xoá (bảng của owner)
    END IF;
    INSERT INTO pg_temp.barista_claims (k, xact, claims) VALUES (1, transaction_timestamp(), j)
    ON CONFLICT (k) DO UPDATE SET xact = EXCLUDED.xact, claims = EXCLUDED.claims;
END $$;

CREATE FUNCTION core.rls_initplan(e text) RETURNS text
    LANGUAGE plpgsql IMMUTABLE
    AS $_$
DECLARE
    can CONSTANT text := $r$core\.can_see\('([a-z0-9_.]+)'(?:::text)?, ([a-z0-9_.]+|NULL::uuid), ([a-z0-9_.]+|NULL::uuid)\)$r$;
    m text[];
    own text;
    tm text;
    un text;
BEGIN
    IF e IS NULL THEN
        RETURN NULL;
    END IF;
    LOOP
        m := regexp_match(e, '(' || can || ')');
        EXIT WHEN m IS NULL;
        own := CASE WHEN m[3] = 'NULL::uuid' THEN 'false' ELSE format('(%1$s IS NOT NULL AND %1$s = (SELECT core.me()))', m[3]) END;
        tm := CASE WHEN m[4] = 'NULL::uuid' THEN 'false'
                   ELSE format('(%1$s IS NOT NULL AND %1$s = ANY ((SELECT core.my_teams())::uuid[]))', m[4]) END;
        un := CASE WHEN m[4] = 'NULL::uuid' THEN 'false'
                   ELSE format('(%1$s IS NOT NULL AND %1$s = ANY ((SELECT core.my_units())::uuid[]))', m[4]) END;
        e := replace(e, m[1], format('(CASE (SELECT core.scope(%L)) WHEN ''all'' THEN true WHEN ''team'' THEN (%s OR %s) '
                                     'WHEN ''unit'' THEN (%s OR %s) WHEN ''own'' THEN %s ELSE false END)', m[2], own, tm, own, un, own));
    END LOOP;
    -- gọi trần (chưa nằm trong SELECT) ⇒ InitPlan; mảng đội ép kiểu để "= ANY ((SELECT …)::uuid[])" là biểu thức mảng, không phải subquery
    e := regexp_replace(e, $r$(?<!SELECT )core\.scope\(('[a-z0-9_.]+'(?:::text)?)\)$r$, '(SELECT core.scope(\1))', 'g');
    e := regexp_replace(e, $r$(?<!SELECT )core\.(my_teams|my_units)\(\)$r$, '(SELECT core.\1())::uuid[]', 'g');
    e := regexp_replace(e, $r$(?<!SELECT )core\.(tenant|me|link_ref|is_system|my_email)\(\)$r$, '(SELECT core.\1())', 'g');
    RETURN e;
END $_$;

CREATE FUNCTION core.scope(resource text) RETURNS text
    LANGUAGE sql STABLE
    AS $$
    SELECT coalesce(core.claims() -> 'scopes' ->> resource,
                    CASE WHEN coalesce(core.claims() ->> 'system', 'off') = 'on' THEN 'all' ELSE 'none' END)
$$;

CREATE PROCEDURE core.secure_child(IN tbl regclass, IN parent regclass, IN fk_col text)
    LANGUAGE plpgsql
    AS $$
DECLARE
    cond TEXT := core.rls_initplan(format('tenant_id = core.tenant() AND EXISTS (SELECT 1 FROM %s p WHERE p.id = %s)', parent, quote_ident(fk_col)));
BEGIN
    EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', tbl);
    EXECUTE format('ALTER TABLE %s FORCE ROW LEVEL SECURITY', tbl);
    EXECUTE format('CREATE POLICY p_scope ON %s USING (%s) WITH CHECK (%s)', tbl, cond, cond);
    EXECUTE format('COMMENT ON TABLE %s IS %L', tbl, 'parent=' || parent::text);
END $$;

CREATE PROCEDURE core.secure_table(IN tbl regclass, IN resource text, IN owner_col text DEFAULT NULL::text, IN team_col text DEFAULT NULL::text)
    LANGUAGE plpgsql
    AS $$
DECLARE
    cond TEXT := core.rls_initplan(format('tenant_id = core.tenant() AND core.can_see(%L, %s, %s)', resource,
                                          coalesce(quote_ident(owner_col), 'NULL::uuid'), coalesce(quote_ident(team_col), 'NULL::uuid')));
BEGIN
    EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', tbl);
    EXECUTE format('ALTER TABLE %s FORCE ROW LEVEL SECURITY', tbl);
    EXECUTE format('CREATE POLICY p_scope ON %s USING (%s) WITH CHECK (%s)', tbl, cond, cond);
    EXECUTE format('COMMENT ON TABLE %s IS %L', tbl, 'resource=' || resource);
END $$;

CREATE PROCEDURE core.secure_tenant(IN tbl regclass)
    LANGUAGE plpgsql
    AS $$
BEGIN
    EXECUTE format('ALTER TABLE %s ENABLE ROW LEVEL SECURITY', tbl);
    EXECUTE format('ALTER TABLE %s FORCE ROW LEVEL SECURITY', tbl);
    EXECUTE format('CREATE POLICY p_tenant ON %s USING (tenant_id = (SELECT core.tenant())) WITH CHECK (tenant_id = (SELECT core.tenant()))', tbl);
    EXECUTE format('CREATE POLICY p_no_link ON %s AS RESTRICTIVE FOR SELECT USING ((SELECT core.link_ref()) IS NULL)', tbl);
END $$;

CREATE FUNCTION core.setting_on(p_key text, p_default boolean) RETURNS boolean
    LANGUAGE sql STABLE
    AS $$ SELECT coalesce((SELECT s.enabled FROM core.settings s WHERE s.tenant_id = core.tenant() AND s.key = p_key), p_default) $$;

COMMENT ON FUNCTION core.setting_on(p_key text, p_default boolean) IS 'Công tắc công ty (0128) cho chính sách RLS — gọi dạng (SELECT core.setting_on(…)) để tính một lần mỗi câu (0145)';

CREATE FUNCTION core.subject_kinds_changed() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    PERFORM core.compile_subject_visible();
    RETURN NULL;
END $$;

CREATE FUNCTION core.subject_on(kind text) RETURNS boolean
    LANGUAGE sql STABLE
    AS $$
    SELECT coalesce(kind, '') = '' OR coalesce((SELECT s.pack = 'base' OR EXISTS (SELECT 1 FROM core.tenant_packs tp
                                                                                WHERE tp.tenant_id = core.tenant() AND tp.pack = s.pack)
                                                FROM core.subject_kinds s WHERE s.kind = subject_on.kind), true)
$$;

CREATE FUNCTION core.subject_visible(kind text, id uuid) RETURNS boolean
    LANGUAGE sql STABLE
    AS $$SELECT CASE kind WHEN 'flow.case' THEN coalesce(flow.subject_visible_case(id), false) WHEN 'flow.plan' THEN coalesce(flow.subject_visible_plan(id), false) WHEN 'flow.request' THEN coalesce(flow.subject_visible_request(id), false) WHEN 'flow.task' THEN coalesce(flow.subject_visible_task(id), false) WHEN 'papers.document' THEN coalesce(papers.subject_visible_document(id), false) ELSE false END$$;

CREATE FUNCTION core.team_parent_sync() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'core', 'pg_catalog'
    AS $$
DECLARE
    d DATE := core.today_of(NEW.tenant_id);
BEGIN
    IF TG_OP = 'UPDATE' THEN
        IF NEW.parent_id IS NOT DISTINCT FROM OLD.parent_id THEN
            RETURN NULL;
        END IF;
        DELETE FROM core.team_parent_log WHERE tenant_id = NEW.tenant_id AND team_id = NEW.id AND valid_to IS NULL AND valid_from >= d;
        UPDATE core.team_parent_log SET valid_to = d, edited_by = core.me(), edited_at = now()
        WHERE tenant_id = NEW.tenant_id AND team_id = NEW.id AND valid_to IS NULL;
    END IF;
    INSERT INTO core.team_parent_log (tenant_id, team_id, parent_id, valid_from, edited_by) VALUES (NEW.tenant_id, NEW.id, NEW.parent_id, d, core.me());
    RETURN NULL;
END $$;

CREATE FUNCTION core.team_term_since(p_user uuid, p_team uuid, p_from date, p_reason text) RETURNS void
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'core', 'pg_catalog'
    AS $$
DECLARE
    t core.team_terms%ROWTYPE;
    o core.team_terms%ROWTYPE;
    blocked INT;
BEGIN
    SELECT * INTO t FROM core.team_terms WHERE tenant_id = core.tenant() AND user_id = p_user AND team_id = p_team AND valid_to IS NULL FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Người này đang không ở đội đó';
    END IF;
    IF p_from > core.today() THEN
        RAISE EXCEPTION 'Không ghi trước cho tương lai';
    END IF;
    IF p_from >= t.valid_from AND NOT t.since_unknown THEN
        RETURN;                                             -- đã có hiệu lực từ ngày đó hoặc sớm hơn
    END IF;
    IF p_from >= t.valid_from THEN                          -- chỉ xác nhận ngày bắt đầu của dòng "không rõ từ khi nào"
        UPDATE core.team_terms SET valid_from = p_from, since_unknown = false, edited_by = core.me(), edited_at = now(), backdate_reason = coalesce(p_reason, '') WHERE id = t.id;
        RETURN;
    END IF;
    SELECT count(*) INTO blocked FROM core.team_terms x
    WHERE x.tenant_id = t.tenant_id AND x.id <> t.id AND x.valid_from >= p_from AND x.valid_from < t.valid_from
      AND ((x.user_id = t.user_id AND x.team_id = t.team_id) OR (t.is_home AND x.is_home AND x.user_id = t.user_id) OR (t.is_lead AND x.is_lead AND x.team_id = t.team_id));
    IF blocked > 0 THEN
        RAISE EXCEPTION 'Trong khoảng từ ngày đó tới nay đã có thay đổi khác của người / đội này: ngày mới phải sau thay đổi gần nhất';
    END IF;
    FOR o IN SELECT * FROM core.team_terms x
             WHERE x.tenant_id = t.tenant_id AND x.id <> t.id AND x.valid_from < p_from AND (x.valid_to IS NULL OR x.valid_to > p_from)
               AND ((x.user_id = t.user_id AND x.team_id = t.team_id) OR (t.is_home AND x.is_home AND x.user_id = t.user_id) OR (t.is_lead AND x.is_lead AND x.team_id = t.team_id))
    LOOP
        UPDATE core.team_terms SET valid_to = p_from, edited_by = core.me(), edited_at = now() WHERE id = o.id;
        -- người bị thay vẫn ở lại đội với vai trò khác (trưởng cũ thành thành viên): dòng nối tiếp của họ lùi theo, không để hở khoảng
        UPDATE core.team_terms n SET valid_from = p_from, edited_by = core.me(), edited_at = now()
        WHERE n.tenant_id = o.tenant_id AND n.user_id = o.user_id AND n.team_id = o.team_id AND n.id <> t.id AND n.valid_to IS NULL AND n.valid_from = o.valid_to;
    END LOOP;
    UPDATE core.team_terms SET valid_from = p_from, since_unknown = false, edited_by = core.me(), edited_at = now(), backdate_reason = coalesce(p_reason, '') WHERE id = t.id;
END $$;

CREATE FUNCTION core.team_term_until(p_user uuid, p_team uuid, p_to date, p_reason text) RETURNS void
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'core', 'pg_catalog'
    AS $$
DECLARE
    t core.team_terms%ROWTYPE;
BEGIN
    SELECT * INTO t FROM core.team_terms WHERE tenant_id = core.tenant() AND user_id = p_user AND team_id = p_team AND valid_to IS NOT NULL
    ORDER BY valid_to DESC LIMIT 1 FOR UPDATE;
    IF NOT FOUND OR t.valid_to <> core.today() THEN
        RAISE EXCEPTION 'Không có dòng vừa đóng hôm nay của người này ở đội đó';
    END IF;
    IF p_to >= t.valid_to THEN
        RETURN;
    END IF;
    IF p_to <= t.valid_from THEN
        RAISE EXCEPTION 'Ngày thôi phải sau ngày bắt đầu (%)', to_char(t.valid_from, 'DD/MM/YYYY');
    END IF;
    UPDATE core.team_terms SET valid_to = p_to, edited_by = core.me(), edited_at = now(), backdate_reason = coalesce(p_reason, '') WHERE id = t.id;
    -- dòng thay chỗ mở hôm nay của CHÍNH cặp người–đội (vd thôi làm trưởng nhưng vẫn là thành viên) kéo về cùng ngày: không để hở khoảng
    UPDATE core.team_terms SET valid_from = p_to, edited_by = core.me(), edited_at = now()
    WHERE tenant_id = t.tenant_id AND user_id = t.user_id AND team_id = t.team_id AND valid_to IS NULL AND valid_from = core.today();
END $$;

CREATE FUNCTION core.team_terms_sync() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'core', 'pg_catalog'
    AS $$
DECLARE
    d DATE;
    was core.team_terms%ROWTYPE;      -- dòng đang mở trước thay đổi này (căn cứ không đổi lấy người sửa từ đây)
    had BOOLEAN := false;
BEGIN
    IF TG_OP = 'UPDATE' AND (NEW.user_id, NEW.team_id, NEW.tenant_id) IS DISTINCT FROM (OLD.user_id, OLD.team_id, OLD.tenant_id) THEN
        RAISE EXCEPTION 'Không đổi người / đội của một dòng thành viên: xoá dòng cũ, thêm dòng mới';
    END IF;
    IF TG_OP IN ('UPDATE', 'DELETE') THEN
        d := core.today_of(OLD.tenant_id);
        SELECT * INTO was FROM core.team_terms
        WHERE tenant_id = OLD.tenant_id AND user_id = OLD.user_id AND team_id = OLD.team_id AND valid_to IS NULL FOR UPDATE;
        had := FOUND;
        IF TG_OP = 'UPDATE' AND NEW.is_lead = OLD.is_lead AND NEW.is_home = OLD.is_home THEN
            RETURN NULL;
        END IF;
        IF was.valid_from >= d THEN      -- mở trong hôm nay: chưa thành lịch sử ⇒ bỏ, dòng mới (nếu có) thay chỗ
            DELETE FROM core.team_terms WHERE id = was.id;
        ELSE
            UPDATE core.team_terms SET valid_to = d, edited_by = core.me(), edited_at = now() WHERE id = was.id;
        END IF;
    END IF;
    IF TG_OP IN ('INSERT', 'UPDATE') THEN
        d := core.today_of(NEW.tenant_id);
        had := had AND TG_OP = 'UPDATE';
        INSERT INTO core.team_terms (tenant_id, user_id, team_id, is_lead, is_home, valid_from, head_role, edited_by, home_by, home_at, lead_by, lead_at)
        VALUES (NEW.tenant_id, NEW.user_id, NEW.team_id, NEW.is_lead, NEW.is_home, d,
                CASE WHEN NEW.is_lead THEN (SELECT mb.role FROM core.memberships mb WHERE mb.tenant_id = NEW.tenant_id AND mb.user_id = NEW.user_id AND mb.active) END,
                core.me(),
                CASE WHEN had AND NEW.is_home = OLD.is_home THEN was.home_by ELSE core.me() END,
                CASE WHEN had AND NEW.is_home = OLD.is_home THEN was.home_at ELSE now() END,
                CASE WHEN NOT NEW.is_lead THEN NULL WHEN had AND OLD.is_lead THEN was.lead_by ELSE core.me() END,
                CASE WHEN NOT NEW.is_lead THEN NULL WHEN had AND OLD.is_lead THEN was.lead_at ELSE now() END);
    END IF;
    RETURN NULL;
END $$;

CREATE FUNCTION core.tenant() RETURNS uuid
    LANGUAGE sql STABLE
    AS $$ SELECT nullif(core.claims() ->> 'tenant_id', '')::uuid $$;

CREATE PROCEDURE core.tenant_fks(IN schemas text[])
    LANGUAGE plpgsql
    AS $$
DECLARE
    r RECORD;
    acts CONSTANT JSONB := '{"a": "NO ACTION", "r": "RESTRICT", "c": "CASCADE"}';
    on_delete TEXT;
BEGIN
    FOR r IN
        SELECT c.conname, c.conrelid::regclass AS src, c.confrelid::regclass AS dst, c.confrelid, sa.attname AS col, da.attname AS dcol,
               c.confdeltype, c.confupdtype, c.condeferrable, c.condeferred
        FROM pg_constraint c
        JOIN pg_class rel ON rel.oid = c.conrelid JOIN pg_namespace n ON n.oid = rel.relnamespace
        JOIN pg_attribute sa ON sa.attrelid = c.conrelid AND sa.attnum = c.conkey[1]
        JOIN pg_attribute da ON da.attrelid = c.confrelid AND da.attnum = c.confkey[1]
        WHERE c.contype = 'f' AND n.nspname = ANY(schemas) AND array_length(c.conkey, 1) = 1 AND sa.attname <> 'tenant_id'
          AND c.confrelid <> 'core.tenants'::regclass
          AND EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid = c.conrelid AND a.attname = 'tenant_id' AND NOT a.attisdropped)
          AND EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid = c.confrelid AND a.attname = 'tenant_id' AND NOT a.attisdropped)
        ORDER BY 2, 1
    LOOP
        IF r.confupdtype NOT IN ('a', 'r', 'c') THEN
            RAISE EXCEPTION 'Khoá ngoại % của %: ON UPDATE SET NULL / SET DEFAULT không chuyển tự động được — khai lại bằng tay', r.conname, r.src;
        END IF;
        IF NOT EXISTS (SELECT 1 FROM pg_index i WHERE i.indrelid = r.confrelid AND i.indisunique AND i.indpred IS NULL AND i.indnkeyatts = 2
                         AND (SELECT array_agg(a.attname::text ORDER BY a.attname) FROM pg_attribute a
                              WHERE a.attrelid = i.indrelid AND a.attnum = ANY(i.indkey::int2[])) = (SELECT array_agg(x ORDER BY x) FROM unnest(ARRAY['tenant_id', r.dcol::text]) x)) THEN
            EXECUTE format('ALTER TABLE %s ADD UNIQUE (tenant_id, %I)', r.dst, r.dcol);
        END IF;
        on_delete := CASE r.confdeltype WHEN 'n' THEN format('SET NULL (%I)', r.col) WHEN 'd' THEN format('SET DEFAULT (%I)', r.col) ELSE acts ->> r.confdeltype::text END;
        EXECUTE format('ALTER TABLE %s DROP CONSTRAINT %I', r.src, r.conname);
        EXECUTE format('ALTER TABLE %s ADD CONSTRAINT %I FOREIGN KEY (tenant_id, %I) REFERENCES %s (tenant_id, %I) ON DELETE %s ON UPDATE %s %s',
                       r.src, r.conname, r.col, r.dst, r.dcol, on_delete, acts ->> r.confupdtype::text,
                       CASE WHEN r.condeferrable THEN 'DEFERRABLE ' || CASE WHEN r.condeferred THEN 'INITIALLY DEFERRED' ELSE 'INITIALLY IMMEDIATE' END ELSE '' END);
    END LOOP;
END $$;

CREATE FUNCTION core.today() RETURNS date
    LANGUAGE sql STABLE
    AS $$ SELECT (now() AT TIME ZONE core.tz())::date $$;

CREATE FUNCTION core.today_of(p_tenant uuid) RETURNS date
    LANGUAGE sql STABLE
    AS $$ SELECT (now() AT TIME ZONE core.tz_of(p_tenant))::date $$;

COMMENT ON FUNCTION core.today_of(p_tenant uuid) IS 'Hôm nay của một công ty (0169) cho câu xuyên công ty (sweep=) — trong phiên công ty dùng core.today()';

CREATE FUNCTION core.tz() RETURNS text
    LANGUAGE sql STABLE
    AS $$ SELECT pg_catalog.current_setting('TimeZone') $$;
COMMENT ON FUNCTION core.tz() IS 'Múi giờ công ty của phiên (0169) — viết (x AT TIME ZONE core.tz()) thay cho tên múi cứng';

CREATE FUNCTION core.tz_of(p_tenant uuid) RETURNS text
    LANGUAGE sql STABLE
    AS $$ SELECT coalesce((SELECT t.timezone FROM core.tenants t WHERE t.id = p_tenant), pg_catalog.current_setting('TimeZone')) $$;

COMMENT ON FUNCTION core.tz_of(p_tenant uuid) IS 'Múi giờ của một công ty (0169) cho câu xuyên công ty — vd sweep=: (now() AT TIME ZONE core.tz_of(tenant_id))::date';

CREATE FUNCTION core.valid_tz(p_name text) RETURNS boolean
    LANGUAGE sql STABLE
    AS $$ SELECT p_name IS NOT NULL AND EXISTS (SELECT 1 FROM pg_catalog.pg_timezone_names WHERE name = p_name) $$;

CREATE FUNCTION core.vn_fold(t text) RETURNS text
    LANGUAGE sql STABLE PARALLEL SAFE
    AS $$ SELECT lower(public.unaccent('public.unaccent'::regdictionary, t)) $$;

COMMENT ON FUNCTION core.vn_fold(t text) IS 'Chữ thường, bỏ dấu (đ → d) để tìm không phụ thuộc gõ dấu — ADR 0087; khớp với kernel/text.fold cho chữ Việt';

-- ── core.mcp_clients ───────────────────────────────────────────────────────
CREATE TABLE core.mcp_clients (
    client_id text NOT NULL,
    info jsonb NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT mcp_clients_client_id_check CHECK ((btrim(client_id) <> ''::text))
);

ALTER TABLE core.mcp_clients FORCE ROW LEVEL SECURITY;
ALTER TABLE core.mcp_clients ADD CONSTRAINT mcp_clients_pkey PRIMARY KEY (client_id);
ALTER TABLE core.mcp_clients ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_mcp_clients ON core.mcp_clients USING (false);

-- ── core.login_codes ───────────────────────────────────────────────────────
CREATE TABLE core.login_codes (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    email text NOT NULL,
    code_hash text NOT NULL,
    client_id text,
    nonce_hash text,
    attempts integer DEFAULT 0 NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    used_at timestamp with time zone,
    CONSTRAINT login_codes_attempts_check CHECK ((attempts >= 0)),
    CONSTRAINT login_codes_email_check CHECK (((email = lower(btrim(email))) AND (email <> ''::text)))
);

ALTER TABLE core.login_codes FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE core.login_codes IS 'Mã đăng nhập gửi qua email (0205 §5c): băm, một lần, 10 phút, tối đa 5 lần sai';
ALTER TABLE core.login_codes ADD CONSTRAINT login_codes_pkey PRIMARY KEY (id);
CREATE INDEX idx_login_codes_email ON core.login_codes USING btree (email, created_at DESC);
ALTER TABLE core.login_codes ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_login_codes ON core.login_codes USING (false);
ALTER TABLE core.login_codes ADD CONSTRAINT login_codes_client_id_fkey FOREIGN KEY (client_id) REFERENCES core.mcp_clients(client_id) ON DELETE CASCADE;

-- ── core.session_key ───────────────────────────────────────────────────────
CREATE TABLE core.session_key (
    id smallint NOT NULL,
    key bytea NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT session_key_id_check CHECK ((id = 1)),
    CONSTRAINT session_key_key_check CHECK ((octet_length(key) = 32))
);

ALTER TABLE core.session_key FORCE ROW LEVEL SECURITY;
ALTER TABLE core.session_key ADD CONSTRAINT session_key_pkey PRIMARY KEY (id);
ALTER TABLE core.session_key ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_owner_only ON core.session_key USING (false) WITH CHECK (false);

-- ── core.subject_kinds ─────────────────────────────────────────────────────
CREATE TABLE core.subject_kinds (
    kind text NOT NULL,
    visible_fn text NOT NULL,
    pack text DEFAULT 'base'::text NOT NULL,
    CONSTRAINT subject_kinds_kind_check CHECK ((kind ~ '^[a-z_]+\.[a-z_]+$'::text)),
    CONSTRAINT subject_kinds_visible_fn_check CHECK ((visible_fn ~ '^[a-z_]+\.[a-z_]+$'::text))
);

ALTER TABLE core.subject_kinds FORCE ROW LEVEL SECURITY;
ALTER TABLE core.subject_kinds ADD CONSTRAINT subject_kinds_pkey PRIMARY KEY (kind);
ALTER TABLE core.subject_kinds ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_read ON core.subject_kinds FOR SELECT USING (true);
CREATE TRIGGER t_compile AFTER INSERT OR DELETE OR UPDATE OR TRUNCATE ON core.subject_kinds FOR EACH STATEMENT EXECUTE FUNCTION core.subject_kinds_changed();
GRANT SELECT ON TABLE core.subject_kinds TO barista_app;

-- ── core.tenants ───────────────────────────────────────────────────────────
CREATE TABLE core.tenants (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    name text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    provisioned_by uuid,
    timezone text DEFAULT 'Asia/Ho_Chi_Minh'::text NOT NULL,
    import_rows_keep_days integer DEFAULT 90,
    idempotency_keep_days integer DEFAULT 90,
    country text DEFAULT 'VN'::text NOT NULL,
    CONSTRAINT tenants_country_check CHECK ((country ~ '^[A-Z]{2}$'::text)),
    CONSTRAINT tenants_idempotency_keep_days_check CHECK (((idempotency_keep_days IS NULL) OR ((idempotency_keep_days >= 7) AND (idempotency_keep_days <= 3650)))),
    CONSTRAINT tenants_import_rows_keep_days_check CHECK (((import_rows_keep_days IS NULL) OR ((import_rows_keep_days >= 1) AND (import_rows_keep_days <= 3650)))),
    CONSTRAINT tenants_name_check CHECK ((btrim(name) <> ''::text)),
    CONSTRAINT tenants_timezone_check CHECK (core.valid_tz(timezone))
);

ALTER TABLE core.tenants FORCE ROW LEVEL SECURITY;
COMMENT ON COLUMN core.tenants.timezone IS 'Múi giờ công ty (0169, tên IANA): ngày / giờ nghiệp vụ và hiển thị; lưu mốc vẫn là timestamptz';
COMMENT ON COLUMN core.tenants.import_rows_keep_days IS 'Số ngày giữ nội dung dòng của nhật ký nhập (0174); NULL = giữ mãi. Số đếm / kết quả / lỗi giữ mãi';
COMMENT ON COLUMN core.tenants.idempotency_keep_days IS 'Cửa sổ phát lại của khoá chống lặp (ngày, 0177); NULL = giữ mãi. Quá cửa sổ ⇒ vòng quét xoá khoá; sổ cái / nhật ký thao tác không bị xoá';
COMMENT ON COLUMN core.tenants.country IS 'Quốc gia công ty (0199, ISO 3166-1 alpha-2): cách HIỂN THỊ SĐT (lưu luôn E.164)';
ALTER TABLE core.tenants ADD CONSTRAINT tenants_pkey PRIMARY KEY (id);
ALTER TABLE core.tenants ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_tenant ON core.tenants USING ((id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.tenants ADD CONSTRAINT tenants_provisioned_by_fkey FOREIGN KEY (provisioned_by) REFERENCES core.tenants(id);
GRANT SELECT ON TABLE core.tenants TO barista_app;
GRANT UPDATE(timezone) ON TABLE core.tenants TO barista_app;
GRANT UPDATE(import_rows_keep_days) ON TABLE core.tenants TO barista_app;
GRANT UPDATE(idempotency_keep_days) ON TABLE core.tenants TO barista_app;
GRANT UPDATE(country) ON TABLE core.tenants TO barista_app;

-- ── core.agent_autoruns ────────────────────────────────────────────────────
CREATE TABLE core.agent_autoruns (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    command text NOT NULL,
    day date DEFAULT core.today() NOT NULL,
    runs integer DEFAULT 0 NOT NULL,
    money_vnd bigint DEFAULT 0 NOT NULL
);

ALTER TABLE core.agent_autoruns FORCE ROW LEVEL SECURITY;
ALTER TABLE core.agent_autoruns ADD CONSTRAINT agent_autoruns_pkey PRIMARY KEY (tenant_id, command, day);
ALTER TABLE core.agent_autoruns ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.agent_autoruns AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.agent_autoruns USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.agent_autoruns ADD CONSTRAINT agent_autoruns_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE core.agent_autoruns TO barista_app;

-- ── core.ai_spend ──────────────────────────────────────────────────────────
CREATE TABLE core.ai_spend (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    month date NOT NULL,
    usd numeric(14,6) DEFAULT 0 NOT NULL,
    warned_at timestamp with time zone,
    stopped_at timestamp with time zone,
    CONSTRAINT ai_spend_month_check CHECK ((month = (date_trunc('month'::text, (month)::timestamp with time zone))::date)),
    CONSTRAINT ai_spend_usd_check CHECK ((usd >= (0)::numeric))
);

ALTER TABLE core.ai_spend FORCE ROW LEVEL SECURITY;
ALTER TABLE core.ai_spend ADD CONSTRAINT ai_spend_pkey PRIMARY KEY (tenant_id, month);
ALTER TABLE core.ai_spend ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.ai_spend AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.ai_spend USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.ai_spend ADD CONSTRAINT ai_spend_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE core.ai_spend TO barista_app;

-- ── core.approval_chains ───────────────────────────────────────────────────
CREATE TABLE core.approval_chains (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    key text NOT NULL,
    label text NOT NULL,
    steps jsonb NOT NULL,
    CONSTRAINT approval_chains_key_check CHECK ((key ~ '^[a-z_]+$'::text)),
    CONSTRAINT approval_chains_steps_check CHECK (((jsonb_typeof(steps) = 'array'::text) AND (jsonb_array_length(steps) > 0)))
);

ALTER TABLE core.approval_chains FORCE ROW LEVEL SECURITY;
ALTER TABLE core.approval_chains ADD CONSTRAINT approval_chains_pkey PRIMARY KEY (tenant_id, key);
ALTER TABLE core.approval_chains ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.approval_chains AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.approval_chains USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.approval_chains ADD CONSTRAINT approval_chains_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE core.approval_chains TO barista_app;

-- ── core.approval_rules ────────────────────────────────────────────────────
CREATE TABLE core.approval_rules (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    command text NOT NULL,
    chain text NOT NULL
);

ALTER TABLE core.approval_rules FORCE ROW LEVEL SECURITY;
ALTER TABLE core.approval_rules ADD CONSTRAINT approval_rules_pkey PRIMARY KEY (tenant_id, command);
ALTER TABLE core.approval_rules ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.approval_rules AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.approval_rules USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.approval_rules ADD CONSTRAINT approval_rules_tenant_id_chain_fkey FOREIGN KEY (tenant_id, chain) REFERENCES core.approval_chains(tenant_id, key) ON DELETE CASCADE;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE core.approval_rules TO barista_app;

-- ── core.audit_log ─────────────────────────────────────────────────────────
CREATE TABLE core.audit_log (
    id bigint NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    user_id uuid,
    approved_by uuid[] DEFAULT '{}'::uuid[] NOT NULL,
    system boolean DEFAULT false NOT NULL,
    via text DEFAULT 'human'::text NOT NULL,
    command text NOT NULL,
    input jsonb DEFAULT '{}'::jsonb NOT NULL,
    status text NOT NULL,
    error text DEFAULT ''::text NOT NULL,
    ref text DEFAULT ''::text NOT NULL,
    trace text DEFAULT ''::text NOT NULL,
    subject_kind text,
    subject_id uuid,
    CONSTRAINT audit_log_status_check CHECK ((status = ANY (ARRAY['ok'::text, 'pending_approval'::text, 'proposed'::text, 'dismissed'::text, 'denied'::text, 'invalid'::text, 'not_found'::text, 'conflict'::text, 'error'::text]))),
    CONSTRAINT audit_log_subject_pair CHECK (((subject_kind IS NULL) = (subject_id IS NULL)))
);

ALTER TABLE core.audit_log FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE core.audit_log IS 'resource=core.audit';
CREATE SEQUENCE core.audit_log_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE core.audit_log_id_seq OWNED BY core.audit_log.id;
ALTER TABLE core.audit_log ALTER COLUMN id SET DEFAULT nextval('core.audit_log_id_seq'::regclass);
ALTER TABLE core.audit_log ADD CONSTRAINT audit_log_pkey PRIMARY KEY (id);
ALTER TABLE core.audit_log ADD CONSTRAINT audit_log_via_check CHECK ((via = ANY (ARRAY['human'::text, 'agent'::text, 'link'::text, 'app'::text]))) NOT VALID;
CREATE INDEX idx_audit_agent_trail ON core.audit_log USING btree (tenant_id, at DESC) WHERE ((via = 'agent'::text) OR (trace <> ''::text));
CREATE INDEX idx_audit_errors ON core.audit_log USING btree (tenant_id, at DESC) WHERE (status = 'error'::text);
CREATE INDEX idx_audit_subject ON core.audit_log USING btree (tenant_id, subject_kind, subject_id, at DESC) WHERE (subject_id IS NOT NULL);
CREATE INDEX idx_audit_tenant_at ON core.audit_log USING btree (tenant_id, at DESC);
CREATE INDEX idx_audit_trace ON core.audit_log USING btree (tenant_id, trace) WHERE (trace <> ''::text);
ALTER TABLE core.audit_log ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_read ON core.audit_log FOR SELECT USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('core.audit'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'unit'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'own'::text THEN ((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me)))
    ELSE false
END));
CREATE POLICY p_write ON core.audit_log FOR INSERT WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.audit_log ADD CONSTRAINT audit_log_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE core.audit_log TO barista_app;
GRANT USAGE ON SEQUENCE core.audit_log_id_seq TO barista_app;

-- ── core.docread_cache ─────────────────────────────────────────────────────
CREATE TABLE core.docread_cache (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    sha256 text NOT NULL,
    fingerprint text NOT NULL,
    doc jsonb NOT NULL,
    hits integer DEFAULT 0 NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    last_hit_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT docread_cache_sha256_check CHECK ((sha256 ~ '^[0-9a-f]{64}$'::text))
);

ALTER TABLE core.docread_cache FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE core.docread_cache IS 'Kết quả đọc tài liệu có tốn model theo (băm file, cấu hình đọc) — không trả tiền hai lần (0232); dọn theo last_hit_at';
ALTER TABLE core.docread_cache ADD CONSTRAINT docread_cache_pkey PRIMARY KEY (tenant_id, sha256, fingerprint);
CREATE INDEX idx_docread_cache_age ON core.docread_cache USING btree (last_hit_at);
ALTER TABLE core.docread_cache ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.docread_cache AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.docread_cache USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.docread_cache ADD CONSTRAINT docread_cache_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE core.docread_cache TO barista_app;

-- ── core.docread_profiles ──────────────────────────────────────────────────
CREATE TABLE core.docread_profiles (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    purpose text NOT NULL,
    profile jsonb DEFAULT '{}'::jsonb NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_by text DEFAULT ''::text NOT NULL,
    CONSTRAINT docread_profiles_purpose_check CHECK (((purpose = '*'::text) OR (purpose ~ '^[a-z][a-z0-9_]{1,39}$'::text)))
);

ALTER TABLE core.docread_profiles FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE core.docread_profiles IS 'Hồ sơ đọc tài liệu theo công ty × mục đích (0232) — nhà vận hành đặt; lớp chồng lên mặc định bản cài';
ALTER TABLE core.docread_profiles ADD CONSTRAINT docread_profiles_pkey PRIMARY KEY (tenant_id, purpose);
ALTER TABLE core.docread_profiles ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.docread_profiles AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.docread_profiles USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.docread_profiles ADD CONSTRAINT docread_profiles_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE core.docread_profiles TO barista_app;

-- ── core.embed_profiles ────────────────────────────────────────────────────
CREATE TABLE core.embed_profiles (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    profile jsonb NOT NULL,
    previous jsonb,
    model text GENERATED ALWAYS AS ((profile ->> 'model'::text)) STORED,
    dims integer GENERATED ALWAYS AS ((NULLIF((profile ->> 'dims'::text), ''::text))::integer) STORED,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_by text DEFAULT ''::text NOT NULL
);

ALTER TABLE core.embed_profiles FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE core.embed_profiles IS 'Hồ sơ nhúng (model, số chiều, máy chủ) theo công ty — nhà vận hành đặt; lớp chồng lên mặc định bản cài (0232)';
ALTER TABLE core.embed_profiles ADD CONSTRAINT embed_profiles_pkey PRIMARY KEY (tenant_id);
ALTER TABLE core.embed_profiles ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.embed_profiles AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.embed_profiles USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.embed_profiles ADD CONSTRAINT embed_profiles_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE core.embed_profiles TO barista_app;

-- ── core.events ────────────────────────────────────────────────────────────
CREATE TABLE core.events (
    id bigint NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    type text NOT NULL,
    payload jsonb DEFAULT '{}'::jsonb NOT NULL,
    actor uuid,
    created_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    historical boolean DEFAULT false NOT NULL,
    subject_kind text,
    subject_id uuid,
    CONSTRAINT events_subject_pair CHECK (((subject_kind IS NULL) = (subject_id IS NULL))),
    CONSTRAINT events_type_check CHECK ((type ~ '^[a-z_]+\.[a-z_]+$'::text))
);

ALTER TABLE core.events FORCE ROW LEVEL SECURITY;
COMMENT ON COLUMN core.events.historical IS 'Sự kiện của một lần nạp lịch sử từ hệ khác (0185): bên nghe chạy ở chế độ nạp lịch sử — không thông báo, không việc theo dõi';
CREATE SEQUENCE core.events_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE core.events_id_seq OWNED BY core.events.id;
ALTER TABLE core.events ALTER COLUMN id SET DEFAULT nextval('core.events_id_seq'::regclass);
ALTER TABLE core.events ADD CONSTRAINT events_pkey PRIMARY KEY (id);
ALTER TABLE core.events ADD CONSTRAINT events_tenant_id_id_key UNIQUE (tenant_id, id);
CREATE INDEX idx_events_subject ON core.events USING btree (tenant_id, subject_kind, subject_id, created_at DESC) WHERE (subject_id IS NOT NULL);
ALTER TABLE core.events ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_tenant ON core.events USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.events ADD CONSTRAINT events_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE core.events TO barista_app;
GRANT USAGE ON SEQUENCE core.events_id_seq TO barista_app;

-- ── core.idempotency ───────────────────────────────────────────────────────
CREATE TABLE core.idempotency (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    key text NOT NULL,
    command text NOT NULL,
    input_hash text NOT NULL,
    status text NOT NULL,
    output jsonb,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT idempotency_key_check CHECK (((length(key) >= 1) AND (length(key) <= 300)))
);

ALTER TABLE core.idempotency FORCE ROW LEVEL SECURITY;
ALTER TABLE core.idempotency ADD CONSTRAINT idempotency_pkey PRIMARY KEY (tenant_id, key);
CREATE INDEX idx_idempotency_created ON core.idempotency USING brin (created_at);
ALTER TABLE core.idempotency ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.idempotency AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.idempotency USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.idempotency ADD CONSTRAINT idempotency_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,DELETE ON TABLE core.idempotency TO barista_app;

-- ── core.identity_groups ───────────────────────────────────────────────────
CREATE TABLE core.identity_groups (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    group_email text NOT NULL,
    user_email text NOT NULL,
    synced_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT identity_groups_group_email_check CHECK ((group_email = lower(group_email))),
    CONSTRAINT identity_groups_user_email_check CHECK ((user_email = lower(user_email)))
);

ALTER TABLE core.identity_groups FORCE ROW LEVEL SECURITY;
ALTER TABLE core.identity_groups ADD CONSTRAINT identity_groups_pkey PRIMARY KEY (tenant_id, group_email, user_email);
ALTER TABLE core.identity_groups ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.identity_groups AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.identity_groups USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.identity_groups ADD CONSTRAINT identity_groups_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE core.identity_groups TO barista_app;

-- ── core.legal_entities ────────────────────────────────────────────────────
CREATE TABLE core.legal_entities (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    code text NOT NULL,
    name text NOT NULL,
    tax_code text DEFAULT ''::text NOT NULL,
    address text DEFAULT ''::text NOT NULL,
    is_default boolean DEFAULT false NOT NULL,
    active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    short_name text DEFAULT ''::text NOT NULL,
    phone text DEFAULT ''::text NOT NULL,
    city text DEFAULT ''::text NOT NULL,
    signer_title text DEFAULT ''::text NOT NULL,
    signer_name text DEFAULT ''::text NOT NULL,
    CONSTRAINT legal_entities_address_check CHECK ((length(address) <= 300)),
    CONSTRAINT legal_entities_city_check CHECK ((length(city) <= 60)),
    CONSTRAINT legal_entities_code_check CHECK ((code ~ '^[A-Z0-9_-]{1,20}$'::text)),
    CONSTRAINT legal_entities_name_check CHECK (((btrim(name) <> ''::text) AND (length(name) <= 200))),
    CONSTRAINT legal_entities_phone_check CHECK ((length(phone) <= 30)),
    CONSTRAINT legal_entities_short_name_check CHECK ((short_name ~ '^[A-ZĐ0-9]{0,10}$'::text)),
    CONSTRAINT legal_entities_signer_name_check CHECK ((length(signer_name) <= 120)),
    CONSTRAINT legal_entities_signer_title_check CHECK ((length(signer_title) <= 60)),
    CONSTRAINT legal_entities_tax_code_check CHECK ((tax_code ~ '^[0-9-]{0,20}$'::text))
);

ALTER TABLE core.legal_entities FORCE ROW LEVEL SECURITY;
ALTER TABLE core.legal_entities ADD CONSTRAINT legal_entities_pkey PRIMARY KEY (id);
ALTER TABLE core.legal_entities ADD CONSTRAINT legal_entities_tenant_id_code_key UNIQUE (tenant_id, code);
ALTER TABLE core.legal_entities ADD CONSTRAINT legal_entities_tenant_id_id_key UNIQUE (tenant_id, id);
CREATE UNIQUE INDEX uq_legal_entity_default ON core.legal_entities USING btree (tenant_id) WHERE is_default;
ALTER TABLE core.legal_entities ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.legal_entities AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.legal_entities USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.legal_entities ADD CONSTRAINT legal_entities_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE core.legal_entities TO barista_app;

-- ── core.pack_installs ─────────────────────────────────────────────────────
CREATE TABLE core.pack_installs (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    kind text NOT NULL,
    key text NOT NULL,
    pack text DEFAULT ''::text NOT NULL,
    version text,
    installed_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT pack_installs_kind_check CHECK ((kind = ANY (ARRAY['role'::text, 'grant'::text, 'team'::text, 'chain'::text, 'rule'::text, 'flow'::text, 'vocab'::text, 'setting'::text, 'record'::text])))
);

ALTER TABLE core.pack_installs FORCE ROW LEVEL SECURITY;
ALTER TABLE core.pack_installs ADD CONSTRAINT pack_installs_pkey PRIMARY KEY (tenant_id, kind, key);
ALTER TABLE core.pack_installs ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.pack_installs AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.pack_installs USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.pack_installs ADD CONSTRAINT pack_installs_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE core.pack_installs TO barista_app;

-- ── core.proposal_runs ─────────────────────────────────────────────────────
CREATE TABLE core.proposal_runs (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    day date NOT NULL,
    people integer DEFAULT 0 NOT NULL,
    cards integer DEFAULT 0 NOT NULL,
    at timestamp with time zone DEFAULT now() NOT NULL
);

ALTER TABLE core.proposal_runs FORCE ROW LEVEL SECURITY;
ALTER TABLE core.proposal_runs ADD CONSTRAINT proposal_runs_pkey PRIMARY KEY (tenant_id, day);
ALTER TABLE core.proposal_runs ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.proposal_runs AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.proposal_runs USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.proposal_runs ADD CONSTRAINT proposal_runs_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE core.proposal_runs TO barista_app;

-- ── core.teams ─────────────────────────────────────────────────────────────
CREATE TABLE core.teams (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    code text NOT NULL,
    name text NOT NULL,
    kind text NOT NULL,
    parent_id uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT teams_code_check CHECK ((code ~ '^[A-Za-z0-9_-]{1,30}$'::text)),
    CONSTRAINT teams_kind_check CHECK ((kind = ANY (ARRAY['company'::text, 'branch'::text, 'sales'::text, 'marketing'::text, 'accounting'::text, 'admin'::text, 'leasing'::text, 'department'::text]))),
    CONSTRAINT teams_name_check CHECK ((btrim(name) <> ''::text))
);

ALTER TABLE core.teams FORCE ROW LEVEL SECURITY;
ALTER TABLE core.teams ADD CONSTRAINT teams_pkey PRIMARY KEY (id);
ALTER TABLE core.teams ADD CONSTRAINT teams_tenant_id_code_key UNIQUE (tenant_id, code);
ALTER TABLE core.teams ADD CONSTRAINT teams_tenant_id_id_key UNIQUE (tenant_id, id);
ALTER TABLE core.teams ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.teams AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.teams USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
CREATE TRIGGER team_parent_sync AFTER INSERT OR UPDATE OF parent_id ON core.teams FOR EACH ROW EXECUTE FUNCTION core.team_parent_sync();
ALTER TABLE core.teams ADD CONSTRAINT teams_parent_id_fkey FOREIGN KEY (tenant_id, parent_id) REFERENCES core.teams(tenant_id, id);
ALTER TABLE core.teams ADD CONSTRAINT teams_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE core.teams TO barista_app;

-- ── core.team_parent_log ───────────────────────────────────────────────────
CREATE TABLE core.team_parent_log (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid NOT NULL,
    team_id uuid NOT NULL,
    parent_id uuid,
    valid_from date NOT NULL,
    valid_to date,
    since_unknown boolean DEFAULT false NOT NULL,
    edited_by uuid,
    edited_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT team_parent_log_check CHECK (((valid_to IS NULL) OR (valid_to > valid_from)))
);

ALTER TABLE core.team_parent_log FORCE ROW LEVEL SECURITY;
ALTER TABLE core.team_parent_log ADD CONSTRAINT team_parent_log_pkey PRIMARY KEY (id);
ALTER TABLE core.team_parent_log ADD CONSTRAINT team_parent_one_per_day EXCLUDE USING gist (tenant_id WITH =, team_id WITH =, daterange(valid_from, valid_to) WITH &&);
ALTER TABLE core.team_parent_log ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.team_parent_log AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.team_parent_log USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.team_parent_log ADD CONSTRAINT team_parent_log_parent_id_fkey FOREIGN KEY (tenant_id, parent_id) REFERENCES core.teams(tenant_id, id);
ALTER TABLE core.team_parent_log ADD CONSTRAINT team_parent_log_team_id_fkey FOREIGN KEY (tenant_id, team_id) REFERENCES core.teams(tenant_id, id) ON DELETE CASCADE;
ALTER TABLE core.team_parent_log ADD CONSTRAINT team_parent_log_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT ON TABLE core.team_parent_log TO barista_app;

-- ── core.tenant_entitlements ───────────────────────────────────────────────
CREATE TABLE core.tenant_entitlements (
    tenant_id uuid NOT NULL,
    pack text NOT NULL,
    granted_by text NOT NULL,
    note text DEFAULT ''::text NOT NULL,
    granted_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT tenant_entitlements_granted_by_check CHECK ((btrim(granted_by) <> ''::text))
);

ALTER TABLE core.tenant_entitlements FORCE ROW LEVEL SECURITY;
ALTER TABLE core.tenant_entitlements ADD CONSTRAINT tenant_entitlements_pkey PRIMARY KEY (tenant_id, pack);
ALTER TABLE core.tenant_entitlements ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.tenant_entitlements AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.tenant_entitlements USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.tenant_entitlements ADD CONSTRAINT tenant_entitlements_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT ON TABLE core.tenant_entitlements TO barista_app;

-- ── core.agent_policies ────────────────────────────────────────────────────
CREATE TABLE core.agent_policies (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    command text NOT NULL,
    mode text NOT NULL,
    daily_cap integer,
    money_cap_vnd bigint,
    basis jsonb,
    set_by uuid,
    set_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT agent_policies_daily_cap_check CHECK (((daily_cap IS NULL) OR (daily_cap >= 1))),
    CONSTRAINT agent_policies_mode_check CHECK ((mode = ANY (ARRAY['allow'::text, 'propose'::text, 'deny'::text]))),
    CONSTRAINT agent_policies_money_cap_vnd_check CHECK (((money_cap_vnd IS NULL) OR (money_cap_vnd >= 0)))
);

ALTER TABLE core.agent_policies FORCE ROW LEVEL SECURITY;
ALTER TABLE core.agent_policies ADD CONSTRAINT agent_policies_pkey PRIMARY KEY (tenant_id, command);
ALTER TABLE core.agent_policies ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.agent_policies AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.agent_policies USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.agent_policies ADD CONSTRAINT agent_policies_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE core.agent_policies TO barista_app;

-- ── core.agent_trust ───────────────────────────────────────────────────────
CREATE TABLE core.agent_trust (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    min_proposals integer DEFAULT 20 NOT NULL,
    min_approved_pct integer DEFAULT 95 NOT NULL,
    window_days integer DEFAULT 30 NOT NULL,
    max_errors_7d integer DEFAULT 3 NOT NULL,
    updated_by uuid,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    reverse_days integer DEFAULT 7 NOT NULL,
    autorun_low_risk boolean DEFAULT false NOT NULL,
    autorun_daily_cap integer DEFAULT 20 NOT NULL,
    CONSTRAINT agent_trust_autorun_daily_cap_check CHECK ((autorun_daily_cap >= 1)),
    CONSTRAINT agent_trust_max_errors_7d_check CHECK ((max_errors_7d >= 1)),
    CONSTRAINT agent_trust_min_approved_pct_check CHECK (((min_approved_pct >= 0) AND (min_approved_pct <= 100))),
    CONSTRAINT agent_trust_min_proposals_check CHECK ((min_proposals >= 1)),
    CONSTRAINT agent_trust_reverse_days_check CHECK (((reverse_days >= 1) AND (reverse_days <= 30))),
    CONSTRAINT agent_trust_window_days_check CHECK (((window_days >= 7) AND (window_days <= 365)))
);

ALTER TABLE core.agent_trust FORCE ROW LEVEL SECURITY;
ALTER TABLE core.agent_trust ADD CONSTRAINT agent_trust_pkey PRIMARY KEY (tenant_id);
ALTER TABLE core.agent_trust ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.agent_trust AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.agent_trust USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.agent_trust ADD CONSTRAINT agent_trust_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE core.agent_trust TO barista_app;

-- ── core.ai_choices ────────────────────────────────────────────────────────
CREATE TABLE core.ai_choices (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    user_id uuid NOT NULL,
    model text NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ai_choices_model_check CHECK ((model ~ '^[a-z][a-z0-9-]*:[^\s:]+$'::text))
);

ALTER TABLE core.ai_choices FORCE ROW LEVEL SECURITY;
ALTER TABLE core.ai_choices ADD CONSTRAINT ai_choices_pkey PRIMARY KEY (tenant_id, user_id);
ALTER TABLE core.ai_choices ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.ai_choices AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_own ON core.ai_choices AS RESTRICTIVE USING (((user_id = ( SELECT core.me() AS me)) OR ( SELECT core.is_system() AS is_system))) WITH CHECK (((user_id = ( SELECT core.me() AS me)) OR ( SELECT core.is_system() AS is_system)));
CREATE POLICY p_tenant ON core.ai_choices USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.ai_choices ADD CONSTRAINT ai_choices_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE core.ai_choices TO barista_app;

-- ── core.ai_skills ─────────────────────────────────────────────────────────
CREATE TABLE core.ai_skills (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    key text NOT NULL,
    version integer NOT NULL,
    title text NOT NULL,
    when_to_use text NOT NULL,
    roles text[] NOT NULL,
    instructions text NOT NULL,
    tools text[] DEFAULT '{}'::text[] NOT NULL,
    status text DEFAULT 'draft'::text NOT NULL,
    source text DEFAULT 'company'::text NOT NULL,
    pack text,
    author_id uuid,
    submitted_at timestamp with time zone,
    approved_by uuid,
    approved_at timestamp with time zone,
    retired_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ai_skills_check CHECK (((status <> 'active'::text) OR (source = 'pack'::text) OR ((approved_by IS NOT NULL) AND (approved_by IS DISTINCT FROM author_id)))),
    CONSTRAINT ai_skills_instructions_check CHECK (((btrim(instructions) <> ''::text) AND (length(instructions) <= 6000))),
    CONSTRAINT ai_skills_key_check CHECK ((key ~ '^[a-z][a-z0-9_]{1,59}$'::text)),
    CONSTRAINT ai_skills_roles_check CHECK ((cardinality(roles) > 0)),
    CONSTRAINT ai_skills_source_check CHECK ((source = ANY (ARRAY['pack'::text, 'company'::text]))),
    CONSTRAINT ai_skills_status_check CHECK ((status = ANY (ARRAY['draft'::text, 'active'::text, 'retired'::text]))),
    CONSTRAINT ai_skills_title_check CHECK (((btrim(title) <> ''::text) AND (length(title) <= 80))),
    CONSTRAINT ai_skills_version_check CHECK ((version > 0)),
    CONSTRAINT ai_skills_when_to_use_check CHECK (((btrim(when_to_use) <> ''::text) AND (length(when_to_use) <= 240)))
);

ALTER TABLE core.ai_skills FORCE ROW LEVEL SECURITY;
ALTER TABLE core.ai_skills ADD CONSTRAINT ai_skills_pkey PRIMARY KEY (tenant_id, key, version);
CREATE UNIQUE INDEX ai_skills_one_active ON core.ai_skills USING btree (tenant_id, key) WHERE (status = 'active'::text);
CREATE UNIQUE INDEX ai_skills_one_draft ON core.ai_skills USING btree (tenant_id, key) WHERE (status = 'draft'::text);
ALTER TABLE core.ai_skills ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.ai_skills AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.ai_skills USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.ai_skills ADD CONSTRAINT ai_skills_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE core.ai_skills TO barista_app;

-- ── core.ai_tiers ──────────────────────────────────────────────────────────
CREATE TABLE core.ai_tiers (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    key text NOT NULL,
    label text NOT NULL,
    model text,
    choices text[] DEFAULT '{}'::text[] NOT NULL,
    person_monthly_usd numeric(10,2),
    voice boolean DEFAULT false NOT NULL,
    is_default boolean DEFAULT false NOT NULL,
    sort integer DEFAULT 100 NOT NULL,
    updated_by uuid,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    person_monthly_tokens bigint,
    CONSTRAINT ai_tiers_key_check CHECK ((key ~ '^[a-z][a-z0-9_]{1,39}$'::text)),
    CONSTRAINT ai_tiers_label_check CHECK ((btrim(label) <> ''::text)),
    CONSTRAINT ai_tiers_model_check CHECK (((model IS NULL) OR (model ~ '^[a-z][a-z0-9-]*:[^\s:]+$'::text))),
    CONSTRAINT ai_tiers_person_monthly_tokens_check CHECK ((person_monthly_tokens > 0)),
    CONSTRAINT ai_tiers_person_monthly_usd_check CHECK ((person_monthly_usd > (0)::numeric))
);

ALTER TABLE core.ai_tiers FORCE ROW LEVEL SECURITY;
COMMENT ON COLUMN core.ai_tiers.person_monthly_usd IS 'Thôi dùng từ 082 (ADR 0193): hạn mức theo người tính bằng token — person_monthly_tokens';
COMMENT ON COLUMN core.ai_tiers.person_monthly_tokens IS 'Hạn mức token (input − cache đọc + output) của MỖI NGƯỜI trong hạng / tháng; NULL = không giới hạn. Nhà vận hành đặt';
ALTER TABLE core.ai_tiers ADD CONSTRAINT ai_tiers_pkey PRIMARY KEY (tenant_id, key);
CREATE UNIQUE INDEX ai_tiers_one_default ON core.ai_tiers USING btree (tenant_id) WHERE is_default;
ALTER TABLE core.ai_tiers ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.ai_tiers AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.ai_tiers USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.ai_tiers ADD CONSTRAINT ai_tiers_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE core.ai_tiers TO barista_app;

-- ── core.roles ─────────────────────────────────────────────────────────────
CREATE TABLE core.roles (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    key text NOT NULL,
    label text NOT NULL,
    entry boolean DEFAULT false NOT NULL,
    tools text[],
    rail text[],
    ai_tier text,
    CONSTRAINT roles_key_check CHECK ((key ~ '^[a-z_]{2,30}$'::text)),
    CONSTRAINT roles_label_check CHECK ((btrim(label) <> ''::text)),
    CONSTRAINT roles_rail_check CHECK (((cardinality(rail) >= 1) AND (cardinality(rail) <= 6))),
    CONSTRAINT roles_tools_check CHECK ((cardinality(tools) <= 200))
);

ALTER TABLE core.roles FORCE ROW LEVEL SECURITY;
COMMENT ON COLUMN core.roles.entry IS 'Vai nhập môn (0029): mời người mới với vai này không cần chủ tài khoản duyệt';
ALTER TABLE core.roles ADD CONSTRAINT roles_pkey PRIMARY KEY (tenant_id, key);
ALTER TABLE core.roles ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.roles AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.roles USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.roles ADD CONSTRAINT roles_ai_tier_fkey FOREIGN KEY (tenant_id, ai_tier) REFERENCES core.ai_tiers(tenant_id, key) ON DELETE SET NULL (ai_tier);
ALTER TABLE core.roles ADD CONSTRAINT roles_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE core.roles TO barista_app;

-- ── core.grants ────────────────────────────────────────────────────────────
CREATE TABLE core.grants (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    role text NOT NULL,
    resource text NOT NULL,
    scope text NOT NULL,
    actions text[] NOT NULL,
    CONSTRAINT grants_actions_check CHECK (((actions <@ ARRAY['read'::text, 'write'::text, 'approve'::text, 'manage'::text]) AND (cardinality(actions) > 0))),
    CONSTRAINT grants_resource_check CHECK ((resource ~ '^[a-z_]+(\.[a-z_]+)*$'::text)),
    CONSTRAINT grants_scope_check CHECK ((scope = ANY (ARRAY['own'::text, 'unit'::text, 'team'::text, 'all'::text])))
);

ALTER TABLE core.grants FORCE ROW LEVEL SECURITY;
ALTER TABLE core.grants ADD CONSTRAINT grants_pkey PRIMARY KEY (tenant_id, role, resource);
ALTER TABLE core.grants ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.grants AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.grants USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
CREATE TRIGGER grants_operator_only BEFORE INSERT OR UPDATE ON core.grants FOR EACH ROW EXECUTE FUNCTION core.grants_operator_only();
ALTER TABLE core.grants ADD CONSTRAINT grants_tenant_id_role_fkey FOREIGN KEY (tenant_id, role) REFERENCES core.roles(tenant_id, key) ON UPDATE CASCADE ON DELETE CASCADE;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE core.grants TO barista_app;

-- ── core.ai_usage ──────────────────────────────────────────────────────────
CREATE TABLE core.ai_usage (
    id bigint NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    user_id uuid NOT NULL,
    team_id uuid,
    at timestamp with time zone DEFAULT now() NOT NULL,
    surface text NOT NULL,
    category text NOT NULL,
    modules text[] DEFAULT '{}'::text[] NOT NULL,
    model text DEFAULT ''::text NOT NULL,
    requests integer DEFAULT 0 NOT NULL,
    tool_calls integer DEFAULT 0 NOT NULL,
    input_tokens bigint DEFAULT 0 NOT NULL,
    output_tokens bigint DEFAULT 0 NOT NULL,
    cache_read_tokens bigint DEFAULT 0 NOT NULL,
    cache_write_tokens bigint DEFAULT 0 NOT NULL,
    cost_usd numeric(12,6),
    ok boolean DEFAULT true NOT NULL,
    tools text[] DEFAULT '{}'::text[] NOT NULL,
    tool_errors text[] DEFAULT '{}'::text[] NOT NULL,
    duration_ms integer,
    error_class text,
    skills text[],
    CONSTRAINT ai_usage_category_check CHECK ((btrim(category) <> ''::text)),
    CONSTRAINT ai_usage_duration_ms_check CHECK ((duration_ms >= 0)),
    CONSTRAINT ai_usage_error_class_check CHECK ((error_class = ANY (ARRAY['rate_limit'::text, 'unavailable'::text, 'timeout'::text, 'config'::text, 'quota'::text, 'safety'::text, 'bad_request'::text]))),
    CONSTRAINT ai_usage_surface_check CHECK ((surface = ANY (ARRAY['chat'::text, 'voice'::text, 'resume'::text, 'work'::text, 'kb'::text, 'docread'::text])))
);

ALTER TABLE core.ai_usage FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE core.ai_usage IS 'resource=core.ai_usage';
CREATE SEQUENCE core.ai_usage_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE core.ai_usage_id_seq OWNED BY core.ai_usage.id;
ALTER TABLE core.ai_usage ALTER COLUMN id SET DEFAULT nextval('core.ai_usage_id_seq'::regclass);
ALTER TABLE core.ai_usage ADD CONSTRAINT ai_usage_pkey PRIMARY KEY (id);
CREATE INDEX idx_ai_usage_at ON core.ai_usage USING btree (tenant_id, at DESC);
ALTER TABLE core.ai_usage ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_read ON core.ai_usage FOR SELECT USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('core.ai_usage'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me)))
    ELSE false
END));
CREATE POLICY p_write ON core.ai_usage FOR INSERT WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (user_id = ( SELECT core.me() AS me))));
ALTER TABLE core.ai_usage ADD CONSTRAINT ai_usage_team_id_fkey FOREIGN KEY (tenant_id, team_id) REFERENCES core.teams(tenant_id, id);
ALTER TABLE core.ai_usage ADD CONSTRAINT ai_usage_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE core.ai_usage TO barista_app;
GRANT USAGE ON SEQUENCE core.ai_usage_id_seq TO barista_app;

-- ── core.ai_person_spend ───────────────────────────────────────────────────
CREATE TABLE core.ai_person_spend (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    user_id uuid NOT NULL,
    month date NOT NULL,
    usd numeric(14,6) DEFAULT 0 NOT NULL,
    stopped_at timestamp with time zone,
    tokens bigint DEFAULT 0 NOT NULL,
    CONSTRAINT ai_person_spend_month_check CHECK ((month = (date_trunc('month'::text, (month)::timestamp with time zone))::date)),
    CONSTRAINT ai_person_spend_tokens_check CHECK ((tokens >= 0)),
    CONSTRAINT ai_person_spend_usd_check CHECK ((usd >= (0)::numeric))
);

ALTER TABLE core.ai_person_spend FORCE ROW LEVEL SECURITY;
COMMENT ON COLUMN core.ai_person_spend.stopped_at IS 'Lúc người này chạm hạn mức token của tháng (đã báo nhà vận hành — một lần / người / tháng)';
ALTER TABLE core.ai_person_spend ADD CONSTRAINT ai_person_spend_pkey PRIMARY KEY (tenant_id, user_id, month);
ALTER TABLE core.ai_person_spend ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.ai_person_spend AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_person ON core.ai_person_spend AS RESTRICTIVE USING (((user_id = ( SELECT core.me() AS me)) OR ( SELECT core.is_system() AS is_system) OR (( SELECT core.scope('core.ai_usage'::text) AS scope) = 'all'::text))) WITH CHECK (((user_id = ( SELECT core.me() AS me)) OR ( SELECT core.is_system() AS is_system)));
CREATE POLICY p_tenant ON core.ai_person_spend USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.ai_person_spend ADD CONSTRAINT ai_person_spend_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE core.ai_person_spend TO barista_app;

-- ── core.approvals ─────────────────────────────────────────────────────────
CREATE TABLE core.approvals (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    chain text NOT NULL,
    command text NOT NULL,
    input jsonb NOT NULL,
    run_as text NOT NULL,
    on_reject text,
    summary text NOT NULL,
    requested_by uuid NOT NULL,
    steps jsonb NOT NULL,
    current_step integer DEFAULT 0 NOT NULL,
    approver_ids uuid[] DEFAULT '{}'::uuid[] NOT NULL,
    participant_ids uuid[] DEFAULT '{}'::uuid[] NOT NULL,
    status text DEFAULT 'pending'::text NOT NULL,
    decisions jsonb DEFAULT '[]'::jsonb NOT NULL,
    result jsonb,
    error text DEFAULT ''::text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    basis jsonb,
    preview jsonb,
    subject_kind text,
    subject_id uuid,
    CONSTRAINT approvals_run_as_check CHECK ((run_as = ANY (ARRAY['requester'::text, 'system'::text]))),
    CONSTRAINT approvals_status_check CHECK ((status = ANY (ARRAY['pending'::text, 'rejected'::text, 'executed'::text, 'failed'::text, 'stale'::text]))),
    CONSTRAINT approvals_subject_pair CHECK (((subject_kind IS NULL) = (subject_id IS NULL)))
);

ALTER TABLE core.approvals FORCE ROW LEVEL SECURITY;
ALTER TABLE core.approvals ADD CONSTRAINT approvals_pkey PRIMARY KEY (id);
CREATE INDEX idx_approvals_pending ON core.approvals USING btree (tenant_id, status);
CREATE INDEX idx_approvals_subject ON core.approvals USING btree (tenant_id, subject_kind, subject_id, created_at DESC) WHERE (subject_id IS NOT NULL);
ALTER TABLE core.approvals ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_approval ON core.approvals USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND ((requested_by = ( SELECT core.me() AS me)) OR (( SELECT core.me() AS me) = ANY (participant_ids)) OR (( SELECT core.scope('core.approvals'::text) AS scope) = 'all'::text)))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
CREATE TRIGGER approvals_immutable BEFORE INSERT OR UPDATE OF requested_by, run_as, tenant_id ON core.approvals FOR EACH ROW EXECUTE FUNCTION core.approvals_immutable();
CREATE TRIGGER approvals_separation_of_duties BEFORE UPDATE OF decisions ON core.approvals FOR EACH ROW EXECUTE FUNCTION core.approvals_separation_of_duties();
ALTER TABLE core.approvals ADD CONSTRAINT approvals_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE core.approvals TO barista_app;

-- ── core.background ────────────────────────────────────────────────────────
CREATE TABLE core.background (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    job text NOT NULL,
    enabled boolean NOT NULL,
    enabled_by uuid,
    enabled_at timestamp with time zone DEFAULT now() NOT NULL,
    last_run_at timestamp with time zone,
    CONSTRAINT background_job_check CHECK ((job ~ '^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$'::text))
);

ALTER TABLE core.background FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE core.background IS 'Việc tự chạy của công ty (ADR 0270 F): không có dòng = tắt; khoá khai trong code, bật / tắt là dữ liệu';
ALTER TABLE core.background ADD CONSTRAINT background_pkey PRIMARY KEY (tenant_id, job);
CREATE INDEX idx_background_on ON core.background USING btree (job, tenant_id) WHERE enabled;
ALTER TABLE core.background ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.background AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.background USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.background ADD CONSTRAINT background_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE core.background TO barista_app;
GRANT UPDATE(enabled) ON TABLE core.background TO barista_app;
GRANT UPDATE(enabled_by) ON TABLE core.background TO barista_app;
GRANT UPDATE(enabled_at) ON TABLE core.background TO barista_app;

-- ── core.chat_threads ──────────────────────────────────────────────────────
CREATE TABLE core.chat_threads (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    user_id uuid NOT NULL,
    title text DEFAULT ''::text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    mode text DEFAULT 'assistant'::text NOT NULL,
    CONSTRAINT chat_threads_mode_check CHECK ((mode = ANY (ARRAY['assistant'::text, 'builder'::text])))
);

ALTER TABLE core.chat_threads FORCE ROW LEVEL SECURITY;
ALTER TABLE core.chat_threads ADD CONSTRAINT chat_threads_pkey PRIMARY KEY (id);
ALTER TABLE core.chat_threads ADD CONSTRAINT chat_threads_tenant_id_id_key UNIQUE (tenant_id, id);
CREATE INDEX idx_chat_threads_user ON core.chat_threads USING btree (tenant_id, user_id, updated_at DESC);
ALTER TABLE core.chat_threads ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_own ON core.chat_threads USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (user_id = ( SELECT core.me() AS me)))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (user_id = ( SELECT core.me() AS me))));
ALTER TABLE core.chat_threads ADD CONSTRAINT chat_threads_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE core.chat_threads TO barista_app;

-- ── core.chat_turns ────────────────────────────────────────────────────────
CREATE TABLE core.chat_turns (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    thread_id uuid NOT NULL,
    seq integer NOT NULL,
    body jsonb NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT chat_turns_body_check CHECK ((jsonb_typeof(body) = 'object'::text)),
    CONSTRAINT chat_turns_seq_check CHECK ((seq >= 1))
);

ALTER TABLE core.chat_turns FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE core.chat_turns IS 'parent=core.chat_threads';
ALTER TABLE core.chat_turns ADD CONSTRAINT chat_turns_pkey PRIMARY KEY (thread_id, seq);
ALTER TABLE core.chat_turns ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON core.chat_turns USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM core.chat_threads p
  WHERE (p.id = chat_turns.thread_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM core.chat_threads p
  WHERE (p.id = chat_turns.thread_id)))));
ALTER TABLE core.chat_turns ADD CONSTRAINT chat_turns_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE core.chat_turns ADD CONSTRAINT chat_turns_tenant_id_thread_id_fkey FOREIGN KEY (tenant_id, thread_id) REFERENCES core.chat_threads(tenant_id, id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE core.chat_turns TO barista_app;
GRANT UPDATE(body) ON TABLE core.chat_turns TO barista_app;

-- ── core.deliveries ────────────────────────────────────────────────────────
CREATE TABLE core.deliveries (
    id bigint NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    event_id bigint NOT NULL,
    subscriber text NOT NULL,
    status text DEFAULT 'pending'::text NOT NULL,
    attempts integer DEFAULT 0 NOT NULL,
    next_at timestamp with time zone DEFAULT now() NOT NULL,
    last_error text DEFAULT ''::text NOT NULL,
    done_at timestamp with time zone,
    dismissed_by uuid,
    dismiss_reason text DEFAULT ''::text NOT NULL,
    CONSTRAINT deliveries_dismissed_check CHECK (((status = 'dismissed'::text) = ((dismissed_by IS NOT NULL) AND (btrim(dismiss_reason) <> ''::text)))),
    CONSTRAINT deliveries_status_check CHECK ((status = ANY (ARRAY['pending'::text, 'done'::text, 'dead'::text, 'dismissed'::text])))
);

ALTER TABLE core.deliveries FORCE ROW LEVEL SECURITY;
CREATE SEQUENCE core.deliveries_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE core.deliveries_id_seq OWNED BY core.deliveries.id;
ALTER TABLE core.deliveries ALTER COLUMN id SET DEFAULT nextval('core.deliveries_id_seq'::regclass);
ALTER TABLE core.deliveries ADD CONSTRAINT deliveries_event_id_subscriber_key UNIQUE (event_id, subscriber);
ALTER TABLE core.deliveries ADD CONSTRAINT deliveries_pkey PRIMARY KEY (id);
CREATE INDEX idx_deliveries_due ON core.deliveries USING btree (next_at) WHERE (status = 'pending'::text);
ALTER TABLE core.deliveries ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_tenant ON core.deliveries USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.deliveries ADD CONSTRAINT deliveries_event_id_fkey FOREIGN KEY (tenant_id, event_id) REFERENCES core.events(tenant_id, id) ON DELETE CASCADE;
ALTER TABLE core.deliveries ADD CONSTRAINT deliveries_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE core.deliveries TO barista_app;
GRANT USAGE ON SEQUENCE core.deliveries_id_seq TO barista_app;

-- ── core.devices ───────────────────────────────────────────────────────────
CREATE TABLE core.devices (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    user_id uuid NOT NULL,
    token text NOT NULL,
    platform text DEFAULT 'ios'::text NOT NULL,
    env text DEFAULT 'production'::text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    last_seen_at timestamp with time zone DEFAULT now() NOT NULL,
    disabled_at timestamp with time zone,
    CONSTRAINT devices_env_check CHECK ((env = ANY (ARRAY['sandbox'::text, 'production'::text]))),
    CONSTRAINT devices_platform_check CHECK ((platform = 'ios'::text)),
    CONSTRAINT devices_token_check CHECK ((token ~ '^[0-9a-f]{32,200}$'::text))
);

ALTER TABLE core.devices FORCE ROW LEVEL SECURITY;
ALTER TABLE core.devices ADD CONSTRAINT devices_pkey PRIMARY KEY (id);
ALTER TABLE core.devices ADD CONSTRAINT devices_tenant_id_user_id_token_key UNIQUE (tenant_id, user_id, token);
CREATE INDEX idx_devices_token ON core.devices USING btree (token, last_seen_at DESC);
ALTER TABLE core.devices ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_device_own ON core.devices USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (user_id = ( SELECT core.me() AS me)))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (user_id = ( SELECT core.me() AS me))));
ALTER TABLE core.devices ADD CONSTRAINT devices_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE core.devices TO barista_app;

-- ── core.field_changes ─────────────────────────────────────────────────────
CREATE TABLE core.field_changes (
    id bigint NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    subject_kind text NOT NULL,
    subject_id uuid NOT NULL,
    field text NOT NULL,
    old_value jsonb,
    new_value jsonb,
    user_id uuid,
    via text DEFAULT 'human'::text NOT NULL,
    system boolean DEFAULT false NOT NULL,
    command text DEFAULT ''::text NOT NULL,
    trace text DEFAULT ''::text NOT NULL,
    CONSTRAINT field_changes_field_check CHECK ((field ~ '^[a-z][a-z0-9_]*$'::text)),
    CONSTRAINT field_changes_subject_kind_check CHECK ((subject_kind ~ '^[a-z_]+\.[a-z_]+$'::text)),
    CONSTRAINT field_changes_via_check CHECK ((via = ANY (ARRAY['human'::text, 'agent'::text, 'link'::text, 'app'::text])))
);

ALTER TABLE core.field_changes FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE core.field_changes IS 'subject=core.subject_visible';
ALTER TABLE core.field_changes ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME core.field_changes_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);
ALTER TABLE core.field_changes ADD CONSTRAINT field_changes_pkey PRIMARY KEY (id);
CREATE INDEX idx_field_changes_subject ON core.field_changes USING btree (tenant_id, subject_kind, subject_id, at DESC);
ALTER TABLE core.field_changes ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_read ON core.field_changes FOR SELECT USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (( SELECT core.link_ref() AS link_ref) IS NULL) AND COALESCE((NOT (subject_kind = ANY (( SELECT core.kinds_off() AS kinds_off)::text[]))), true) AND core.subject_visible(subject_kind, subject_id)));
CREATE POLICY p_write ON core.field_changes FOR INSERT WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.field_changes ADD CONSTRAINT field_changes_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE core.field_changes TO barista_app;

-- ── core.field_defs ────────────────────────────────────────────────────────
CREATE TABLE core.field_defs (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    subject text NOT NULL,
    key text NOT NULL,
    label text NOT NULL,
    kind text NOT NULL,
    options jsonb DEFAULT '[]'::jsonb NOT NULL,
    help text DEFAULT ''::text NOT NULL,
    "position" integer DEFAULT 0 NOT NULL,
    active boolean DEFAULT true NOT NULL,
    updated_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT field_defs_help_check CHECK ((char_length(help) <= 300)),
    CONSTRAINT field_defs_key_check CHECK ((key ~ '^[a-z][a-z0-9_]{0,30}$'::text)),
    CONSTRAINT field_defs_kind_check CHECK ((kind = ANY (ARRAY['text'::text, 'number'::text, 'date'::text, 'choice'::text]))),
    CONSTRAINT field_defs_label_check CHECK (((btrim(label) <> ''::text) AND (char_length(label) <= 80))),
    CONSTRAINT field_defs_subject_check CHECK ((subject ~ '^[a-z][a-z0-9_]{0,40}$'::text))
);

ALTER TABLE core.field_defs FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE core.field_defs IS 'Định nghĩa trường tuỳ biến theo công ty (0060): giá trị ở cột extra của bảng đối tượng; quản trị sửa trong app';
ALTER TABLE core.field_defs ADD CONSTRAINT field_defs_pkey PRIMARY KEY (id);
ALTER TABLE core.field_defs ADD CONSTRAINT field_defs_tenant_id_subject_key_key UNIQUE (tenant_id, subject, key);
ALTER TABLE core.field_defs ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.field_defs AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.field_defs USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.field_defs ADD CONSTRAINT field_defs_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE core.field_defs TO barista_app;

-- ── core.files ─────────────────────────────────────────────────────────────
CREATE TABLE core.files (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    object_key text NOT NULL,
    filename text NOT NULL,
    content_type text NOT NULL,
    size_bytes bigint NOT NULL,
    sha256 text NOT NULL,
    module text NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    released_at timestamp with time zone,
    legal_hold boolean DEFAULT false NOT NULL,
    copied_from uuid,
    integrity_failed_at timestamp with time zone,
    CONSTRAINT files_filename_check CHECK (((btrim(filename) <> ''::text) AND (length(filename) <= 300))),
    CONSTRAINT files_module_check CHECK ((module ~ '^[a-z_]+$'::text)),
    CONSTRAINT files_object_key_check CHECK ((object_key ~ '^t/[0-9a-z-]{1,64}/[0-9a-f-]{36}$'::text)),
    CONSTRAINT files_sha256_check CHECK ((sha256 ~ '^[0-9a-f]{64}$'::text)),
    CONSTRAINT files_size_check CHECK ((size_bytes >= 0))
);

ALTER TABLE core.files FORCE ROW LEVEL SECURITY;
ALTER TABLE core.files ADD CONSTRAINT files_object_key_key UNIQUE (object_key);
ALTER TABLE core.files ADD CONSTRAINT files_pkey PRIMARY KEY (id);
ALTER TABLE core.files ADD CONSTRAINT files_tenant_id_id_key UNIQUE (tenant_id, id);
CREATE INDEX idx_files_copied_from ON core.files USING btree (copied_from) WHERE (copied_from IS NOT NULL);
CREATE INDEX idx_files_released ON core.files USING btree (tenant_id, released_at) WHERE (released_at IS NOT NULL);
CREATE INDEX idx_files_sha256 ON core.files USING btree (tenant_id, sha256);
ALTER TABLE core.files ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.files AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.files USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.files ADD CONSTRAINT files_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE core.files TO barista_app;
GRANT UPDATE(released_at) ON TABLE core.files TO barista_app;

-- ── core.file_copy_grants ──────────────────────────────────────────────────
CREATE TABLE core.file_copy_grants (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    file_id uuid NOT NULL,
    to_module text NOT NULL,
    granted_to uuid,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    used_at timestamp with time zone,
    copy_id uuid,
    by_reference boolean DEFAULT false NOT NULL,
    CONSTRAINT file_copy_grants_expiry_check CHECK (((expires_at > created_at) AND (expires_at <= (created_at + '00:10:00'::interval)))),
    CONSTRAINT file_copy_grants_module_check CHECK ((to_module ~ '^[a-z_]+$'::text)),
    CONSTRAINT file_copy_grants_reference_check CHECK (((NOT by_reference) OR ((used_at IS NOT NULL) AND (copy_id IS NULL))))
);

ALTER TABLE core.file_copy_grants FORCE ROW LEVEL SECURITY;
ALTER TABLE core.file_copy_grants ADD CONSTRAINT file_copy_grants_pkey PRIMARY KEY (id);
CREATE INDEX idx_file_copy_grants_file ON core.file_copy_grants USING btree (file_id);
CREATE INDEX idx_file_copy_grants_reference ON core.file_copy_grants USING btree (file_id, to_module) WHERE by_reference;
ALTER TABLE core.file_copy_grants ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.file_copy_grants AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.file_copy_grants USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.file_copy_grants ADD CONSTRAINT file_copy_grants_file_id_fkey FOREIGN KEY (tenant_id, file_id) REFERENCES core.files(tenant_id, id) ON DELETE CASCADE;
ALTER TABLE core.file_copy_grants ADD CONSTRAINT file_copy_grants_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE core.file_copy_grants TO barista_app;
GRANT UPDATE(used_at) ON TABLE core.file_copy_grants TO barista_app;
GRANT UPDATE(copy_id) ON TABLE core.file_copy_grants TO barista_app;
GRANT UPDATE(by_reference) ON TABLE core.file_copy_grants TO barista_app;

-- ── core.import_mappings ───────────────────────────────────────────────────
CREATE TABLE core.import_mappings (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    command text NOT NULL,
    signature text NOT NULL,
    name text DEFAULT ''::text NOT NULL,
    columns jsonb DEFAULT '{}'::jsonb NOT NULL,
    "values" jsonb DEFAULT '{}'::jsonb NOT NULL,
    uses integer DEFAULT 1 NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    last_used_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT import_mappings_command_check CHECK ((btrim(command) <> ''::text)),
    CONSTRAINT import_mappings_name_check CHECK ((char_length(name) <= 300)),
    CONSTRAINT import_mappings_signature_check CHECK ((signature ~ '^[0-9a-f]{40}$'::text)),
    CONSTRAINT import_mappings_uses_check CHECK ((uses >= 0))
);

ALTER TABLE core.import_mappings FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE core.import_mappings IS 'Ánh xạ cột nhập Excel đã xác nhận (0226): (lệnh, chữ ký tiêu đề) → trường; quản trị sửa / xoá trong cài đặt';
ALTER TABLE core.import_mappings ADD CONSTRAINT import_mappings_pkey PRIMARY KEY (id);
ALTER TABLE core.import_mappings ADD CONSTRAINT import_mappings_tenant_id_command_signature_key UNIQUE (tenant_id, command, signature);
CREATE INDEX idx_import_mappings_cmd ON core.import_mappings USING btree (tenant_id, command, last_used_at DESC);
ALTER TABLE core.import_mappings ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.import_mappings AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.import_mappings USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.import_mappings ADD CONSTRAINT import_mappings_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE core.import_mappings TO barista_app;

-- ── core.import_run_rows ───────────────────────────────────────────────────
CREATE TABLE core.import_run_rows (
    run_id uuid NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    line integer NOT NULL,
    status text NOT NULL,
    error text DEFAULT ''::text NOT NULL,
    data jsonb DEFAULT '{}'::jsonb NOT NULL,
    ref text DEFAULT ''::text NOT NULL,
    ext_ref text DEFAULT ''::text NOT NULL,
    CONSTRAINT import_run_rows_line_check CHECK ((line >= 0)),
    CONSTRAINT import_run_rows_status_check CHECK ((status = ANY (ARRAY['ok'::text, 'pending_approval'::text, 'proposed'::text, 'invalid'::text, 'conflict'::text, 'denied'::text, 'not_found'::text, 'error'::text, 'failed'::text])))
);

ALTER TABLE core.import_run_rows FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE core.import_run_rows IS 'Từng dòng của một lần nhập (0168): kết quả + lỗi + dòng như đã gửi';
ALTER TABLE core.import_run_rows ADD CONSTRAINT import_run_rows_pkey PRIMARY KEY (run_id, line);
CREATE INDEX idx_import_run_rows_bad ON core.import_run_rows USING btree (run_id) WHERE (status <> ALL (ARRAY['ok'::text, 'pending_approval'::text]));
ALTER TABLE core.import_run_rows ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.import_run_rows AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.import_run_rows USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.import_run_rows ADD CONSTRAINT import_run_rows_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE core.import_run_rows TO barista_app;
GRANT UPDATE(data) ON TABLE core.import_run_rows TO barista_app;

-- ── core.import_runs ───────────────────────────────────────────────────────
CREATE TABLE core.import_runs (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    command text NOT NULL,
    file_name text DEFAULT ''::text NOT NULL,
    file_sha256 text DEFAULT ''::text NOT NULL,
    total integer DEFAULT 0 NOT NULL,
    ok integer DEFAULT 0 NOT NULL,
    failed integer DEFAULT 0 NOT NULL,
    by_user uuid,
    by_ref text DEFAULT ''::text NOT NULL,
    started_at timestamp with time zone DEFAULT now() NOT NULL,
    finished_at timestamp with time zone,
    source text DEFAULT 'live'::text NOT NULL,
    origin text DEFAULT ''::text NOT NULL,
    ext_ref text DEFAULT ''::text NOT NULL,
    data jsonb DEFAULT '{}'::jsonb NOT NULL,
    rows_purged_at timestamp with time zone,
    CONSTRAINT import_runs_check CHECK (((source = 'live'::text) = ((origin = ''::text) AND (ext_ref = ''::text)))),
    CONSTRAINT import_runs_command_check CHECK ((btrim(command) <> ''::text)),
    CONSTRAINT import_runs_failed_check CHECK ((failed >= 0)),
    CONSTRAINT import_runs_file_sha256_check CHECK (((file_sha256 = ''::text) OR (file_sha256 ~ '^[0-9a-f]{64}$'::text))),
    CONSTRAINT import_runs_ok_check CHECK ((ok >= 0)),
    CONSTRAINT import_runs_origin_check CHECK (((origin = ''::text) OR (origin ~ '^[a-z][a-z0-9_]{1,39}$'::text))),
    CONSTRAINT import_runs_source_check CHECK ((source = ANY (ARRAY['live'::text, 'import'::text]))),
    CONSTRAINT import_runs_total_check CHECK ((total >= 0))
);

ALTER TABLE core.import_runs FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE core.import_runs IS 'Lần nhập file (0168): lệnh, file, người, số dòng vào / lỗi — lần nhập của hệ khác đánh dấu source=import';
COMMENT ON COLUMN core.import_runs.rows_purged_at IS 'Lúc nội dung dòng của lần nhập bị xoá theo hạn giữ của công ty (0174) — số đếm / lỗi vẫn còn';
ALTER TABLE core.import_runs ADD CONSTRAINT import_runs_pkey PRIMARY KEY (id);
ALTER TABLE core.import_runs ADD CONSTRAINT import_runs_tenant_id_id_key UNIQUE (tenant_id, id);
CREATE INDEX idx_import_runs_at ON core.import_runs USING btree (tenant_id, started_at DESC);
CREATE INDEX idx_import_runs_unpurged ON core.import_runs USING btree (tenant_id, started_at) WHERE (rows_purged_at IS NULL);
CREATE UNIQUE INDEX uq_import_runs_ext ON core.import_runs USING btree (tenant_id, origin, ext_ref) WHERE (source = 'import'::text);
ALTER TABLE core.import_runs ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.import_runs AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.import_runs USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.import_runs ADD CONSTRAINT import_runs_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE core.import_runs TO barista_app;

-- ── core.mcp_tokens ────────────────────────────────────────────────────────
CREATE TABLE core.mcp_tokens (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    kind text NOT NULL,
    token_hash text NOT NULL,
    client_id text NOT NULL,
    user_id uuid,
    tenant_id uuid,
    scopes text[] DEFAULT '{}'::text[] NOT NULL,
    params jsonb DEFAULT '{}'::jsonb NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    revoked_at timestamp with time zone,
    last_used_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT mcp_tokens_check CHECK (((kind = 'request'::text) OR ((user_id IS NOT NULL) AND (tenant_id IS NOT NULL)))),
    CONSTRAINT mcp_tokens_kind_check CHECK ((kind = ANY (ARRAY['request'::text, 'code'::text, 'access'::text, 'refresh'::text])))
);

ALTER TABLE core.mcp_tokens FORCE ROW LEVEL SECURITY;
ALTER TABLE core.mcp_tokens ADD CONSTRAINT mcp_tokens_pkey PRIMARY KEY (id);
ALTER TABLE core.mcp_tokens ADD CONSTRAINT mcp_tokens_token_hash_key UNIQUE (token_hash);
CREATE INDEX idx_mcp_tokens_user ON core.mcp_tokens USING btree (user_id) WHERE (revoked_at IS NULL);
ALTER TABLE core.mcp_tokens ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_mcp_tokens ON core.mcp_tokens USING ((user_id = ( SELECT core.me() AS me)));
ALTER TABLE core.mcp_tokens ADD CONSTRAINT mcp_tokens_client_id_fkey FOREIGN KEY (client_id) REFERENCES core.mcp_clients(client_id) ON DELETE CASCADE;
ALTER TABLE core.mcp_tokens ADD CONSTRAINT mcp_tokens_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT ON TABLE core.mcp_tokens TO barista_app;
GRANT UPDATE(revoked_at) ON TABLE core.mcp_tokens TO barista_app;

-- ── core.memberships ───────────────────────────────────────────────────────
CREATE TABLE core.memberships (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    user_id uuid NOT NULL,
    role text NOT NULL,
    active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    provided_by uuid,
    owner boolean DEFAULT false NOT NULL
);

ALTER TABLE core.memberships FORCE ROW LEVEL SECURITY;
COMMENT ON COLUMN core.memberships.owner IS 'Chủ tài khoản công ty (0029): duyệt thay đổi quyền / vai / luật duyệt; luôn còn ít nhất một người đang hoạt động';
ALTER TABLE core.memberships ADD CONSTRAINT memberships_pkey PRIMARY KEY (tenant_id, user_id);
ALTER TABLE core.memberships ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.memberships AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.memberships USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.memberships ADD CONSTRAINT memberships_provided_by_fkey FOREIGN KEY (provided_by) REFERENCES core.tenants(id) ON DELETE SET NULL;
ALTER TABLE core.memberships ADD CONSTRAINT memberships_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE core.memberships ADD CONSTRAINT memberships_tenant_id_role_fkey FOREIGN KEY (tenant_id, role) REFERENCES core.roles(tenant_id, key) ON UPDATE CASCADE;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE core.memberships TO barista_app;

-- ── core.users ─────────────────────────────────────────────────────────────
CREATE TABLE core.users (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    email text NOT NULL,
    name text DEFAULT ''::text NOT NULL,
    phone text DEFAULT ''::text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT users_email_check CHECK (((email = lower(email)) AND (POSITION(('@'::text) IN (email)) > 1)))
);

ALTER TABLE core.users FORCE ROW LEVEL SECURITY;
ALTER TABLE core.users ADD CONSTRAINT users_email_key UNIQUE (email);
ALTER TABLE core.users ADD CONSTRAINT users_pkey PRIMARY KEY (id);
ALTER TABLE core.users ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_member ON core.users FOR SELECT USING ((EXISTS ( SELECT 1
   FROM core.memberships m
  WHERE ((m.user_id = users.id) AND (m.tenant_id = ( SELECT core.tenant() AS tenant))))));
CREATE POLICY p_no_link ON core.users AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_update ON core.users FOR UPDATE USING (((id = ( SELECT core.me() AS me)) OR ((( SELECT core.scope('core.admin'::text) AS scope) = 'all'::text) AND (EXISTS ( SELECT 1
   FROM core.memberships m
  WHERE ((m.user_id = users.id) AND (m.tenant_id = ( SELECT core.tenant() AS tenant))))))));
GRANT SELECT ON TABLE core.users TO barista_app;
GRANT UPDATE(name) ON TABLE core.users TO barista_app;
GRANT UPDATE(phone) ON TABLE core.users TO barista_app;

-- ── core.identities ────────────────────────────────────────────────────────
CREATE TABLE core.identities (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    provider text NOT NULL,
    subject text NOT NULL,
    user_id uuid NOT NULL,
    email_at_link text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    last_login_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT identities_provider_check CHECK ((provider = 'google'::text)),
    CONSTRAINT identities_subject_check CHECK ((btrim(subject) <> ''::text))
);

ALTER TABLE core.identities FORCE ROW LEVEL SECURITY;
ALTER TABLE core.identities ADD CONSTRAINT identities_pkey PRIMARY KEY (id);
ALTER TABLE core.identities ADD CONSTRAINT identities_provider_subject_key UNIQUE (provider, subject);
ALTER TABLE core.identities ADD CONSTRAINT identities_user_id_provider_key UNIQUE (user_id, provider);
ALTER TABLE core.identities ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_identity ON core.identities USING (((user_id = ( SELECT core.me() AS me)) OR ((( SELECT core.scope('core.admin'::text) AS scope) = 'all'::text) AND (EXISTS ( SELECT 1
   FROM core.memberships m
  WHERE ((m.user_id = identities.user_id) AND (m.tenant_id = ( SELECT core.tenant() AS tenant))))))));
ALTER TABLE core.identities ADD CONSTRAINT identities_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id) ON DELETE CASCADE;
GRANT SELECT,DELETE ON TABLE core.identities TO barista_app;

-- ── core.notifications ─────────────────────────────────────────────────────
CREATE TABLE core.notifications (
    id bigint NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    user_id uuid NOT NULL,
    kind text NOT NULL,
    title text NOT NULL,
    body text DEFAULT ''::text NOT NULL,
    push text DEFAULT ''::text NOT NULL,
    open jsonb,
    dedupe_key text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    read_at timestamp with time zone,
    push_state text DEFAULT 'pending'::text NOT NULL,
    push_attempts integer DEFAULT 0 NOT NULL,
    CONSTRAINT notifications_kind_check CHECK ((btrim(kind) <> ''::text)),
    CONSTRAINT notifications_push_state_check CHECK ((push_state = ANY (ARRAY['pending'::text, 'sent'::text, 'skipped'::text, 'failed'::text]))),
    CONSTRAINT notifications_title_check CHECK ((btrim(title) <> ''::text))
);

ALTER TABLE core.notifications FORCE ROW LEVEL SECURITY;
CREATE SEQUENCE core.notifications_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE core.notifications_id_seq OWNED BY core.notifications.id;
ALTER TABLE core.notifications ALTER COLUMN id SET DEFAULT nextval('core.notifications_id_seq'::regclass);
ALTER TABLE core.notifications ADD CONSTRAINT notifications_pkey PRIMARY KEY (id);
CREATE INDEX idx_notifications_inbox ON core.notifications USING btree (tenant_id, user_id, created_at DESC);
CREATE INDEX idx_notifications_push ON core.notifications USING btree (id) WHERE (push_state = 'pending'::text);
CREATE UNIQUE INDEX uq_notifications_dedupe ON core.notifications USING btree (tenant_id, user_id, dedupe_key) WHERE (dedupe_key IS NOT NULL);
ALTER TABLE core.notifications ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_mark ON core.notifications FOR UPDATE USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (user_id = ( SELECT core.me() AS me)))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (user_id = ( SELECT core.me() AS me))));
CREATE POLICY p_mine ON core.notifications FOR SELECT USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (user_id = ( SELECT core.me() AS me))));
CREATE POLICY p_send ON core.notifications FOR INSERT WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM core.memberships m
  WHERE ((m.user_id = notifications.user_id) AND m.active)))));
CREATE TRIGGER trg_notifications_new AFTER INSERT ON core.notifications FOR EACH ROW EXECUTE FUNCTION core.notify_new();
ALTER TABLE core.notifications ADD CONSTRAINT notifications_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE core.notifications ADD CONSTRAINT notifications_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE core.notifications TO barista_app;
GRANT UPDATE(read_at) ON TABLE core.notifications TO barista_app;
GRANT USAGE ON SEQUENCE core.notifications_id_seq TO barista_app;

-- ── core.pack_requests ─────────────────────────────────────────────────────
CREATE TABLE core.pack_requests (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    pack text NOT NULL,
    requested_by uuid,
    requested_at timestamp with time zone DEFAULT now() NOT NULL,
    note text DEFAULT ''::text NOT NULL,
    CONSTRAINT pack_requests_note_check CHECK ((length(note) <= 500)),
    CONSTRAINT pack_requests_pack_check CHECK ((pack ~ '^[a-z][a-z0-9_]{0,40}$'::text))
);

ALTER TABLE core.pack_requests FORCE ROW LEVEL SECURITY;
ALTER TABLE core.pack_requests ADD CONSTRAINT pack_requests_pkey PRIMARY KEY (tenant_id, pack);
ALTER TABLE core.pack_requests ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.pack_requests AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.pack_requests USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.pack_requests ADD CONSTRAINT pack_requests_requested_by_fkey FOREIGN KEY (requested_by) REFERENCES core.users(id);
ALTER TABLE core.pack_requests ADD CONSTRAINT pack_requests_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE core.pack_requests TO barista_app;

-- ── core.proposals ─────────────────────────────────────────────────────────
CREATE TABLE core.proposals (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    user_id uuid NOT NULL,
    day date NOT NULL,
    key text NOT NULL,
    command text NOT NULL,
    title text NOT NULL,
    reason text DEFAULT ''::text NOT NULL,
    input jsonb NOT NULL,
    basis jsonb,
    rank integer DEFAULT 500 NOT NULL,
    status text DEFAULT 'open'::text NOT NULL,
    result jsonb,
    decided_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    preview jsonb,
    subject_kind text,
    subject_id uuid,
    CONSTRAINT proposals_status_check CHECK ((status = ANY (ARRAY['open'::text, 'running'::text, 'done'::text, 'dismissed'::text, 'expired'::text, 'failed'::text]))),
    CONSTRAINT proposals_subject_pair CHECK (((subject_kind IS NULL) = (subject_id IS NULL)))
);

ALTER TABLE core.proposals FORCE ROW LEVEL SECURITY;
ALTER TABLE core.proposals ADD CONSTRAINT proposals_pkey PRIMARY KEY (id);
ALTER TABLE core.proposals ADD CONSTRAINT proposals_tenant_id_user_id_day_key_key UNIQUE (tenant_id, user_id, day, key);
CREATE INDEX idx_proposals_open ON core.proposals USING btree (tenant_id, user_id, day) WHERE (status = 'open'::text);
CREATE INDEX idx_proposals_subject ON core.proposals USING btree (tenant_id, subject_kind, subject_id, created_at DESC) WHERE (subject_id IS NOT NULL);
ALTER TABLE core.proposals ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_own ON core.proposals USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (user_id = ( SELECT core.me() AS me)))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (user_id = ( SELECT core.me() AS me))));
ALTER TABLE core.proposals ADD CONSTRAINT proposals_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE core.proposals ADD CONSTRAINT proposals_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE core.proposals TO barista_app;

-- ── core.public_links ──────────────────────────────────────────────────────
CREATE TABLE core.public_links (
    token_hash bytea NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    target text NOT NULL,
    ref_id uuid NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    revoked_at timestamp with time zone,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    last_used_at timestamp with time zone,
    CONSTRAINT public_links_target_check CHECK ((target ~ '^[a-z_]+\.[a-z_]+$'::text))
);

ALTER TABLE core.public_links FORCE ROW LEVEL SECURITY;
ALTER TABLE core.public_links ADD CONSTRAINT public_links_pkey PRIMARY KEY (token_hash);
CREATE INDEX idx_public_links_ref ON core.public_links USING btree (tenant_id, target, ref_id);
ALTER TABLE core.public_links ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.public_links AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.public_links USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.public_links ADD CONSTRAINT public_links_created_by_fkey FOREIGN KEY (created_by) REFERENCES core.users(id);
ALTER TABLE core.public_links ADD CONSTRAINT public_links_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE core.public_links TO barista_app;

-- ── core.remote_apps ───────────────────────────────────────────────────────
CREATE TABLE core.remote_apps (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    client_id text NOT NULL,
    name text NOT NULL,
    service_user_id uuid NOT NULL,
    installed_by uuid,
    approved_by uuid[] DEFAULT '{}'::uuid[] NOT NULL,
    webhook_url text DEFAULT ''::text NOT NULL,
    secret_hash text,
    secret_version integer DEFAULT 0 NOT NULL,
    secret_claim_by uuid,
    secret_set_at timestamp with time zone,
    status text DEFAULT 'active'::text NOT NULL,
    revoked_at timestamp with time zone,
    revoked_by uuid,
    last_token_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    sponsor_role text,
    shadow boolean DEFAULT false NOT NULL,
    events text[] DEFAULT '{}'::text[] NOT NULL,
    CONSTRAINT remote_apps_check CHECK (((status = 'revoked'::text) = (revoked_at IS NOT NULL))),
    CONSTRAINT remote_apps_client_id_check CHECK ((client_id ~ '^bca_[A-Za-z0-9_-]{12,64}$'::text)),
    CONSTRAINT remote_apps_events_check CHECK (((cardinality(events) <= 100) AND (array_to_string(events, ' '::text) ~ '^([a-z]+\.[a-z_]+( |$))*$'::text))),
    CONSTRAINT remote_apps_name_check CHECK (((btrim(name) <> ''::text) AND (length(name) <= 80))),
    CONSTRAINT remote_apps_secret_version_check CHECK ((secret_version >= 0)),
    CONSTRAINT remote_apps_status_check CHECK ((status = ANY (ARRAY['active'::text, 'revoked'::text]))),
    CONSTRAINT remote_apps_webhook_url_check CHECK (((webhook_url = ''::text) OR (webhook_url ~ '^https?://[^\s]+$'::text)))
);

ALTER TABLE core.remote_apps FORCE ROW LEVEL SECURITY;
COMMENT ON COLUMN core.remote_apps.installed_by IS 'Người bảo lãnh (app cài trong app, qua duyệt): quyền app ≤ quyền hiện tại của người này. NULL ⇔ sponsor_role';
COMMENT ON COLUMN core.remote_apps.sponsor_role IS 'Vai bảo lãnh (app nhà vận hành cài — 0206): quyền app ≤ quyền hiện tại của vai này. NULL ⇔ installed_by';
COMMENT ON COLUMN core.remote_apps.shadow IS 'Chỉ ghi nhận (0207): lệnh của app chạy như nạp lịch sử — không báo, không tính hạn, không webhook';
ALTER TABLE core.remote_apps ADD CONSTRAINT remote_apps_client_id_key UNIQUE (client_id);
ALTER TABLE core.remote_apps ADD CONSTRAINT remote_apps_pkey PRIMARY KEY (id);
ALTER TABLE core.remote_apps ADD CONSTRAINT remote_apps_service_user_id_key UNIQUE (service_user_id);
ALTER TABLE core.remote_apps ADD CONSTRAINT remote_apps_tenant_id_id_key UNIQUE (tenant_id, id);
ALTER TABLE core.remote_apps ADD CONSTRAINT remote_apps_one_sponsor CHECK (((installed_by IS NULL) <> (sponsor_role IS NULL))) NOT VALID;
ALTER TABLE core.remote_apps ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.remote_apps AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.remote_apps USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.remote_apps ADD CONSTRAINT remote_apps_installed_by_fkey FOREIGN KEY (installed_by) REFERENCES core.users(id);
ALTER TABLE core.remote_apps ADD CONSTRAINT remote_apps_revoked_by_fkey FOREIGN KEY (revoked_by) REFERENCES core.users(id);
ALTER TABLE core.remote_apps ADD CONSTRAINT remote_apps_secret_claim_by_fkey FOREIGN KEY (secret_claim_by) REFERENCES core.users(id);
ALTER TABLE core.remote_apps ADD CONSTRAINT remote_apps_service_user_id_fkey FOREIGN KEY (service_user_id) REFERENCES core.users(id);
ALTER TABLE core.remote_apps ADD CONSTRAINT remote_apps_sponsor_role_fkey FOREIGN KEY (tenant_id, sponsor_role) REFERENCES core.roles(tenant_id, key) NOT VALID;
ALTER TABLE core.remote_apps ADD CONSTRAINT remote_apps_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE core.remote_apps TO barista_app;
GRANT UPDATE(installed_by) ON TABLE core.remote_apps TO barista_app;
GRANT UPDATE(approved_by) ON TABLE core.remote_apps TO barista_app;
GRANT UPDATE(webhook_url) ON TABLE core.remote_apps TO barista_app;
GRANT UPDATE(secret_hash) ON TABLE core.remote_apps TO barista_app;
GRANT UPDATE(secret_version) ON TABLE core.remote_apps TO barista_app;
GRANT UPDATE(secret_claim_by) ON TABLE core.remote_apps TO barista_app;
GRANT UPDATE(secret_set_at) ON TABLE core.remote_apps TO barista_app;
GRANT UPDATE(status) ON TABLE core.remote_apps TO barista_app;
GRANT UPDATE(revoked_at) ON TABLE core.remote_apps TO barista_app;
GRANT UPDATE(revoked_by) ON TABLE core.remote_apps TO barista_app;
GRANT UPDATE(shadow) ON TABLE core.remote_apps TO barista_app;
GRANT UPDATE(events) ON TABLE core.remote_apps TO barista_app;

-- ── core.remote_app_grants ─────────────────────────────────────────────────
CREATE TABLE core.remote_app_grants (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    app_id uuid NOT NULL,
    resource text NOT NULL,
    scope text NOT NULL,
    actions text[] NOT NULL,
    CONSTRAINT remote_app_grants_actions_check CHECK (((actions <> '{}'::text[]) AND (actions <@ ARRAY['read'::text, 'write'::text]))),
    CONSTRAINT remote_app_grants_resource_check CHECK ((resource <> 'core.admin'::text)),
    CONSTRAINT remote_app_grants_scope_check CHECK ((scope = ANY (ARRAY['own'::text, 'unit'::text, 'team'::text, 'all'::text])))
);

ALTER TABLE core.remote_app_grants FORCE ROW LEVEL SECURITY;
ALTER TABLE core.remote_app_grants ADD CONSTRAINT remote_app_grants_pkey PRIMARY KEY (app_id, resource);
ALTER TABLE core.remote_app_grants ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.remote_app_grants AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.remote_app_grants USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.remote_app_grants ADD CONSTRAINT remote_app_grants_app_id_fkey FOREIGN KEY (tenant_id, app_id) REFERENCES core.remote_apps(tenant_id, id) ON DELETE CASCADE;
ALTER TABLE core.remote_app_grants ADD CONSTRAINT remote_app_grants_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,DELETE ON TABLE core.remote_app_grants TO barista_app;

-- ── core.remote_app_tokens ─────────────────────────────────────────────────
CREATE TABLE core.remote_app_tokens (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    app_id uuid NOT NULL,
    token_hash text NOT NULL,
    scopes text[] DEFAULT '{}'::text[] NOT NULL,
    secret_version integer NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    revoked_at timestamp with time zone,
    last_used_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

ALTER TABLE core.remote_app_tokens FORCE ROW LEVEL SECURITY;
ALTER TABLE core.remote_app_tokens ADD CONSTRAINT remote_app_tokens_pkey PRIMARY KEY (id);
ALTER TABLE core.remote_app_tokens ADD CONSTRAINT remote_app_tokens_token_hash_key UNIQUE (token_hash);
CREATE INDEX idx_remote_app_tokens_app ON core.remote_app_tokens USING btree (app_id) WHERE (revoked_at IS NULL);
ALTER TABLE core.remote_app_tokens ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.remote_app_tokens AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.remote_app_tokens USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.remote_app_tokens ADD CONSTRAINT remote_app_tokens_app_id_fkey FOREIGN KEY (tenant_id, app_id) REFERENCES core.remote_apps(tenant_id, id) ON DELETE CASCADE;
ALTER TABLE core.remote_app_tokens ADD CONSTRAINT remote_app_tokens_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE core.remote_app_tokens TO barista_app;
GRANT UPDATE(revoked_at) ON TABLE core.remote_app_tokens TO barista_app;

-- ── core.role_hints ────────────────────────────────────────────────────────
CREATE TABLE core.role_hints (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    role text NOT NULL,
    key text NOT NULL,
    enabled boolean DEFAULT true NOT NULL,
    text text,
    tool text,
    updated_by uuid,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT role_hints_check CHECK (((key !~~ 'c:%'::text) OR ((tool IS NOT NULL) AND (text IS NOT NULL)))),
    CONSTRAINT role_hints_key_check CHECK (((length(key) >= 1) AND (length(key) <= 200))),
    CONSTRAINT role_hints_text_check CHECK (((text IS NULL) OR ((length(text) >= 3) AND (length(text) <= 300))))
);

ALTER TABLE core.role_hints FORCE ROW LEVEL SECURITY;
ALTER TABLE core.role_hints ADD CONSTRAINT role_hints_pkey PRIMARY KEY (tenant_id, role, key);
ALTER TABLE core.role_hints ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.role_hints AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.role_hints USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.role_hints ADD CONSTRAINT role_hints_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE core.role_hints ADD CONSTRAINT role_hints_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES core.users(id);
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE core.role_hints TO barista_app;

-- ── core.sessions ──────────────────────────────────────────────────────────
CREATE TABLE core.sessions (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    token_hash text NOT NULL,
    user_id uuid NOT NULL,
    provider text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    last_seen_at timestamp with time zone DEFAULT now() NOT NULL,
    revoked_at timestamp with time zone,
    client text DEFAULT ''::text NOT NULL
);

ALTER TABLE core.sessions FORCE ROW LEVEL SECURITY;
ALTER TABLE core.sessions ADD CONSTRAINT sessions_pkey PRIMARY KEY (id);
ALTER TABLE core.sessions ADD CONSTRAINT sessions_token_hash_key UNIQUE (token_hash);
CREATE INDEX idx_sessions_user ON core.sessions USING btree (user_id) WHERE (revoked_at IS NULL);
ALTER TABLE core.sessions ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_session ON core.sessions USING (((user_id = ( SELECT core.me() AS me)) OR ((( SELECT core.scope('core.admin'::text) AS scope) = 'all'::text) AND (EXISTS ( SELECT 1
   FROM core.memberships m
  WHERE ((m.user_id = sessions.user_id) AND (m.tenant_id = ( SELECT core.tenant() AS tenant))))))));
ALTER TABLE core.sessions ADD CONSTRAINT sessions_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id) ON DELETE CASCADE;
GRANT SELECT ON TABLE core.sessions TO barista_app;
GRANT UPDATE(revoked_at) ON TABLE core.sessions TO barista_app;

-- ── core.settings ──────────────────────────────────────────────────────────
CREATE TABLE core.settings (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    key text NOT NULL,
    enabled boolean NOT NULL,
    updated_by uuid,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT settings_key_check CHECK ((key ~ '^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$'::text))
);

ALTER TABLE core.settings FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE core.settings IS 'Cài đặt bật / tắt của công ty (0128): khoá khai trong code, giá trị là dữ liệu';
ALTER TABLE core.settings ADD CONSTRAINT settings_pkey PRIMARY KEY (tenant_id, key);
ALTER TABLE core.settings ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.settings AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.settings USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.settings ADD CONSTRAINT settings_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE core.settings ADD CONSTRAINT settings_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES core.users(id);
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE core.settings TO barista_app;

-- ── core.team_members ──────────────────────────────────────────────────────
CREATE TABLE core.team_members (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    user_id uuid NOT NULL,
    team_id uuid NOT NULL,
    is_lead boolean DEFAULT false NOT NULL,
    is_home boolean DEFAULT true NOT NULL
);

ALTER TABLE core.team_members FORCE ROW LEVEL SECURITY;
ALTER TABLE core.team_members ADD CONSTRAINT team_members_one_lead EXCLUDE USING gist (tenant_id WITH =, team_id WITH =) WHERE (is_lead) DEFERRABLE INITIALLY DEFERRED;
ALTER TABLE core.team_members ADD CONSTRAINT team_members_pkey PRIMARY KEY (tenant_id, user_id, team_id);
CREATE INDEX idx_team_members_team ON core.team_members USING btree (team_id);
CREATE UNIQUE INDEX uq_team_members_home ON core.team_members USING btree (tenant_id, user_id) WHERE is_home;
ALTER TABLE core.team_members ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.team_members AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.team_members USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
CREATE TRIGGER team_terms_sync AFTER INSERT OR DELETE OR UPDATE ON core.team_members FOR EACH ROW EXECUTE FUNCTION core.team_terms_sync();
ALTER TABLE core.team_members ADD CONSTRAINT team_members_team_id_fkey FOREIGN KEY (tenant_id, team_id) REFERENCES core.teams(tenant_id, id) ON DELETE CASCADE;
ALTER TABLE core.team_members ADD CONSTRAINT team_members_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE core.team_members ADD CONSTRAINT team_members_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE core.team_members TO barista_app;

-- ── core.team_terms ────────────────────────────────────────────────────────
CREATE TABLE core.team_terms (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    user_id uuid NOT NULL,
    team_id uuid NOT NULL,
    is_lead boolean DEFAULT false NOT NULL,
    is_home boolean DEFAULT true NOT NULL,
    valid_from date NOT NULL,
    valid_to date,
    since_unknown boolean DEFAULT false NOT NULL,
    head_role text,
    edited_by uuid,
    edited_at timestamp with time zone DEFAULT now() NOT NULL,
    backdate_reason text DEFAULT ''::text NOT NULL,
    home_by uuid,
    home_at timestamp with time zone DEFAULT now() NOT NULL,
    lead_by uuid,
    lead_at timestamp with time zone,
    CONSTRAINT team_terms_check CHECK (((valid_to IS NULL) OR (valid_to > valid_from))),
    CONSTRAINT team_terms_lead_mark CHECK ((is_lead OR ((lead_by IS NULL) AND (lead_at IS NULL))))
);

ALTER TABLE core.team_terms FORCE ROW LEVEL SECURITY;
ALTER TABLE core.team_terms ADD CONSTRAINT team_terms_one_home EXCLUDE USING gist (tenant_id WITH =, user_id WITH =, daterange(valid_from, valid_to) WITH &&) WHERE (is_home) DEFERRABLE INITIALLY DEFERRED;
ALTER TABLE core.team_terms ADD CONSTRAINT team_terms_one_lead EXCLUDE USING gist (tenant_id WITH =, team_id WITH =, daterange(valid_from, valid_to) WITH &&) WHERE (is_lead) DEFERRABLE INITIALLY DEFERRED;
ALTER TABLE core.team_terms ADD CONSTRAINT team_terms_one_row_per_day EXCLUDE USING gist (tenant_id WITH =, user_id WITH =, team_id WITH =, daterange(valid_from, valid_to) WITH &&) DEFERRABLE INITIALLY DEFERRED;
ALTER TABLE core.team_terms ADD CONSTRAINT team_terms_pkey PRIMARY KEY (id);
CREATE UNIQUE INDEX team_terms_open ON core.team_terms USING btree (tenant_id, user_id, team_id) WHERE (valid_to IS NULL);
CREATE INDEX team_terms_team ON core.team_terms USING btree (tenant_id, team_id, valid_from);
ALTER TABLE core.team_terms ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.team_terms AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.team_terms USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.team_terms ADD CONSTRAINT team_terms_team_id_fkey FOREIGN KEY (tenant_id, team_id) REFERENCES core.teams(tenant_id, id);
ALTER TABLE core.team_terms ADD CONSTRAINT team_terms_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE core.team_terms ADD CONSTRAINT team_terms_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id);
GRANT SELECT ON TABLE core.team_terms TO barista_app;

-- ── core.tenant_packs ──────────────────────────────────────────────────────
CREATE TABLE core.tenant_packs (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    pack text NOT NULL,
    enabled_by uuid,
    enabled_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT tenant_packs_pack_check CHECK ((pack <> 'base'::text))
);

ALTER TABLE core.tenant_packs FORCE ROW LEVEL SECURITY;
ALTER TABLE core.tenant_packs ADD CONSTRAINT tenant_packs_pkey PRIMARY KEY (tenant_id, pack);
ALTER TABLE core.tenant_packs ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_tenant ON core.tenant_packs USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.tenant_packs ADD CONSTRAINT tenant_packs_enabled_by_fkey FOREIGN KEY (enabled_by) REFERENCES core.users(id);
ALTER TABLE core.tenant_packs ADD CONSTRAINT tenant_packs_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,DELETE ON TABLE core.tenant_packs TO barista_app;

-- ── core.tenant_profile ────────────────────────────────────────────────────
CREATE TABLE core.tenant_profile (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    about text DEFAULT ''::text NOT NULL,
    updated_by uuid,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    ai_enabled boolean DEFAULT true NOT NULL,
    ai_monthly_usd numeric(10,2),
    ai_warn_pct integer DEFAULT 80 NOT NULL,
    file_retention_days integer,
    CONSTRAINT tenant_profile_about_check CHECK ((length(about) <= 600)),
    CONSTRAINT tenant_profile_ai_monthly_usd_check CHECK ((ai_monthly_usd > (0)::numeric)),
    CONSTRAINT tenant_profile_ai_warn_pct_check CHECK (((ai_warn_pct >= 1) AND (ai_warn_pct <= 100))),
    CONSTRAINT tenant_profile_file_retention_days_check CHECK ((file_retention_days > 0))
);

ALTER TABLE core.tenant_profile FORCE ROW LEVEL SECURITY;
ALTER TABLE core.tenant_profile ADD CONSTRAINT tenant_profile_pkey PRIMARY KEY (tenant_id);
ALTER TABLE core.tenant_profile ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.tenant_profile AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.tenant_profile USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.tenant_profile ADD CONSTRAINT tenant_profile_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE core.tenant_profile ADD CONSTRAINT tenant_profile_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES core.users(id);
GRANT SELECT,INSERT,UPDATE ON TABLE core.tenant_profile TO barista_app;

-- ── core.usage_reads ───────────────────────────────────────────────────────
CREATE TABLE core.usage_reads (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    day date NOT NULL,
    pack text DEFAULT ''::text NOT NULL,
    user_id uuid NOT NULL,
    via text NOT NULL,
    queries integer DEFAULT 0 NOT NULL,
    query text DEFAULT ''::text NOT NULL,
    CONSTRAINT usage_reads_pack_check CHECK ((length(pack) <= 41)),
    CONSTRAINT usage_reads_queries_check CHECK ((queries >= 0)),
    CONSTRAINT usage_reads_query_check CHECK ((length(query) <= 80)),
    CONSTRAINT usage_reads_via_check CHECK ((via = ANY (ARRAY['human'::text, 'agent'::text])))
);

ALTER TABLE core.usage_reads FORCE ROW LEVEL SECURITY;
ALTER TABLE core.usage_reads ADD CONSTRAINT usage_reads_pkey PRIMARY KEY (tenant_id, day, pack, user_id, via, query);
ALTER TABLE core.usage_reads ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.usage_reads AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.usage_reads USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.usage_reads ADD CONSTRAINT usage_reads_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE core.usage_reads ADD CONSTRAINT usage_reads_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id) ON DELETE CASCADE;
GRANT SELECT ON TABLE core.usage_reads TO barista_app;

-- ── core.user_pins ─────────────────────────────────────────────────────────
CREATE TABLE core.user_pins (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    user_id uuid DEFAULT core.me() NOT NULL,
    workspace text NOT NULL,
    key text NOT NULL,
    "position" integer DEFAULT 0 NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT user_pins_key_check CHECK ((key ~ '^([a-z0-9_-]{1,80})?$'::text)),
    CONSTRAINT user_pins_workspace_check CHECK ((workspace ~ '^[a-z_]+$'::text))
);

ALTER TABLE core.user_pins FORCE ROW LEVEL SECURITY;
ALTER TABLE core.user_pins ADD CONSTRAINT user_pins_pkey PRIMARY KEY (tenant_id, user_id, workspace, key);
ALTER TABLE core.user_pins ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_own ON core.user_pins USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (user_id = ( SELECT core.me() AS me)))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (user_id = ( SELECT core.me() AS me))));
ALTER TABLE core.user_pins ADD CONSTRAINT user_pins_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE core.user_pins ADD CONSTRAINT user_pins_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE core.user_pins TO barista_app;

-- ── core.vocabulary ────────────────────────────────────────────────────────
CREATE TABLE core.vocabulary (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    term text NOT NULL,
    label text NOT NULL,
    updated_by uuid,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT vocabulary_label_check CHECK (((btrim(label) <> ''::text) AND (length(label) <= 40) AND (POSITION(('[['::text) IN (label)) = 0))),
    CONSTRAINT vocabulary_term_check CHECK ((term ~ '^[a-z][a-z0-9_]*$'::text))
);

ALTER TABLE core.vocabulary FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE core.vocabulary IS 'Từ vựng công ty (0124): chỉ đổi chữ hiện ra, không đổi khoá / cột / tên lệnh';
ALTER TABLE core.vocabulary ADD CONSTRAINT vocabulary_pkey PRIMARY KEY (tenant_id, term);
ALTER TABLE core.vocabulary ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.vocabulary AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.vocabulary USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.vocabulary ADD CONSTRAINT vocabulary_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE core.vocabulary ADD CONSTRAINT vocabulary_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES core.users(id);
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE core.vocabulary TO barista_app;

-- ── core.webhook_deliveries ────────────────────────────────────────────────
CREATE TABLE core.webhook_deliveries (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    app_id uuid NOT NULL,
    event text NOT NULL,
    event_id bigint,
    data jsonb DEFAULT '{}'::jsonb NOT NULL,
    occurred_at timestamp with time zone NOT NULL,
    status text DEFAULT 'pending'::text NOT NULL,
    attempts integer DEFAULT 0 NOT NULL,
    next_at timestamp with time zone DEFAULT now() NOT NULL,
    last_status integer,
    last_error text DEFAULT ''::text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    done_at timestamp with time zone,
    CONSTRAINT webhook_deliveries_status_check CHECK ((status = ANY (ARRAY['pending'::text, 'done'::text, 'dead'::text, 'cancelled'::text])))
);

ALTER TABLE core.webhook_deliveries FORCE ROW LEVEL SECURITY;
ALTER TABLE core.webhook_deliveries ADD CONSTRAINT webhook_deliveries_pkey PRIMARY KEY (id);
CREATE INDEX idx_webhook_deliveries_app ON core.webhook_deliveries USING btree (app_id, created_at DESC);
CREATE INDEX idx_webhook_deliveries_due ON core.webhook_deliveries USING btree (next_at) WHERE (status = 'pending'::text);
ALTER TABLE core.webhook_deliveries ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.webhook_deliveries AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.webhook_deliveries USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.webhook_deliveries ADD CONSTRAINT webhook_deliveries_app_id_fkey FOREIGN KEY (tenant_id, app_id) REFERENCES core.remote_apps(tenant_id, id) ON DELETE CASCADE;
ALTER TABLE core.webhook_deliveries ADD CONSTRAINT webhook_deliveries_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE core.webhook_deliveries TO barista_app;
GRANT UPDATE(status) ON TABLE core.webhook_deliveries TO barista_app;
GRANT UPDATE(last_error) ON TABLE core.webhook_deliveries TO barista_app;
GRANT UPDATE(done_at) ON TABLE core.webhook_deliveries TO barista_app;

-- ── core.record_file_removals ──────────────────────────────────────────────
CREATE TABLE core.record_file_removals (
    record_file_id uuid NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    removed_by uuid,
    removed_at timestamp with time zone DEFAULT now() NOT NULL
);

ALTER TABLE core.record_file_removals FORCE ROW LEVEL SECURITY;
ALTER TABLE core.record_file_removals ADD CONSTRAINT record_file_removals_pkey PRIMARY KEY (record_file_id);
ALTER TABLE core.record_file_removals ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON core.record_file_removals AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON core.record_file_removals USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE core.record_file_removals ADD CONSTRAINT record_file_removals_removed_by_fkey FOREIGN KEY (removed_by) REFERENCES core.users(id);
ALTER TABLE core.record_file_removals ADD CONSTRAINT record_file_removals_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE core.record_file_removals TO barista_app;

-- ── core.record_files ──────────────────────────────────────────────────────
CREATE TABLE core.record_files (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    subject_kind text NOT NULL,
    subject_id uuid NOT NULL,
    file_id uuid NOT NULL,
    label text DEFAULT ''::text NOT NULL,
    added_by uuid,
    added_at timestamp with time zone DEFAULT now() NOT NULL,
    via text DEFAULT 'upload'::text NOT NULL,
    CONSTRAINT record_files_label_check CHECK ((length(label) <= 80)),
    CONSTRAINT record_files_subject_kind_check CHECK ((subject_kind ~ '^[a-z_]+\.[a-z_]+$'::text)),
    CONSTRAINT record_files_via_check CHECK ((via = ANY (ARRAY['upload'::text, 'reference'::text])))
);

ALTER TABLE core.record_files FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE core.record_files IS 'subject=core.subject_visible';
ALTER TABLE core.record_files ADD CONSTRAINT record_files_pkey PRIMARY KEY (id);
ALTER TABLE core.record_files ADD CONSTRAINT record_files_tenant_id_id_key UNIQUE (tenant_id, id);
CREATE INDEX idx_record_files_file ON core.record_files USING btree (file_id);
CREATE INDEX idx_record_files_subject ON core.record_files USING btree (tenant_id, subject_kind, subject_id, added_at DESC);
ALTER TABLE core.record_files ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_add ON core.record_files FOR INSERT WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (( SELECT core.link_ref() AS link_ref) IS NULL) AND COALESCE((NOT (subject_kind = ANY (( SELECT core.kinds_off() AS kinds_off)::text[]))), true) AND core.subject_visible(subject_kind, subject_id)));
CREATE POLICY p_read ON core.record_files FOR SELECT USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (( SELECT core.link_ref() AS link_ref) IS NULL) AND (NOT (EXISTS ( SELECT 1
   FROM core.record_file_removals x
  WHERE (x.record_file_id = record_files.id)))) AND COALESCE((NOT (subject_kind = ANY (( SELECT core.kinds_off() AS kinds_off)::text[]))), true) AND core.subject_visible(subject_kind, subject_id)));
ALTER TABLE core.record_files ADD CONSTRAINT record_files_added_by_fkey FOREIGN KEY (added_by) REFERENCES core.users(id);
ALTER TABLE core.record_files ADD CONSTRAINT record_files_file_id_fkey FOREIGN KEY (tenant_id, file_id) REFERENCES core.files(tenant_id, id);
ALTER TABLE core.record_files ADD CONSTRAINT record_files_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE core.record_files TO barista_app;

-- ── Hàm có chữ ký dùng kiểu dòng của bảng ────────────────────────────────────

REVOKE ALL ON FUNCTION core.ensure_user(p_email text, p_name text) FROM PUBLIC;
GRANT ALL ON FUNCTION core.ensure_user(p_email text, p_name text) TO barista_app;

REVOKE ALL ON FUNCTION core.open_session(claims text, mac text, ts bigint) FROM PUBLIC;
GRANT ALL ON FUNCTION core.open_session(claims text, mac text, ts bigint) TO barista_app;

GRANT ALL ON FUNCTION core.team_term_since(p_user uuid, p_team uuid, p_from date, p_reason text) TO barista_app;

GRANT ALL ON FUNCTION core.team_term_until(p_user uuid, p_team uuid, p_to date, p_reason text) TO barista_app;

-- ── Khoá ngoại / chính sách / trigger nhắc bảng tạo phía sau trong file ──────
ALTER TABLE core.agent_policies ADD CONSTRAINT agent_policies_set_by_fkey FOREIGN KEY (set_by) REFERENCES core.users(id);
ALTER TABLE core.agent_trust ADD CONSTRAINT agent_trust_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES core.users(id);
ALTER TABLE core.ai_choices ADD CONSTRAINT ai_choices_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id);
ALTER TABLE core.ai_skills ADD CONSTRAINT ai_skills_approved_by_fkey FOREIGN KEY (approved_by) REFERENCES core.users(id);
ALTER TABLE core.ai_skills ADD CONSTRAINT ai_skills_author_id_fkey FOREIGN KEY (author_id) REFERENCES core.users(id);
ALTER TABLE core.ai_tiers ADD CONSTRAINT ai_tiers_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES core.users(id);
ALTER TABLE core.ai_usage ADD CONSTRAINT ai_usage_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id);
ALTER TABLE core.ai_person_spend ADD CONSTRAINT ai_person_spend_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id);
ALTER TABLE core.approvals ADD CONSTRAINT approvals_requested_by_fkey FOREIGN KEY (requested_by) REFERENCES core.users(id);
ALTER TABLE core.background ADD CONSTRAINT background_enabled_by_fkey FOREIGN KEY (enabled_by) REFERENCES core.users(id);
ALTER TABLE core.chat_threads ADD CONSTRAINT chat_threads_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id) ON DELETE CASCADE;
ALTER TABLE core.deliveries ADD CONSTRAINT deliveries_dismissed_by_fkey FOREIGN KEY (dismissed_by) REFERENCES core.users(id);
ALTER TABLE core.devices ADD CONSTRAINT devices_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id) ON DELETE CASCADE;
ALTER TABLE core.field_changes ADD CONSTRAINT field_changes_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id);
ALTER TABLE core.field_defs ADD CONSTRAINT field_defs_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES core.users(id);
ALTER TABLE core.files ADD CONSTRAINT files_created_by_fkey FOREIGN KEY (created_by) REFERENCES core.users(id);
ALTER TABLE core.file_copy_grants ADD CONSTRAINT file_copy_grants_created_by_fkey FOREIGN KEY (created_by) REFERENCES core.users(id);
ALTER TABLE core.file_copy_grants ADD CONSTRAINT file_copy_grants_granted_to_fkey FOREIGN KEY (granted_to) REFERENCES core.users(id) ON DELETE CASCADE;
ALTER TABLE core.import_mappings ADD CONSTRAINT import_mappings_created_by_fkey FOREIGN KEY (created_by) REFERENCES core.users(id);
ALTER TABLE core.import_run_rows ADD CONSTRAINT import_run_rows_run_id_fkey FOREIGN KEY (tenant_id, run_id) REFERENCES core.import_runs(tenant_id, id) ON DELETE CASCADE;
ALTER TABLE core.import_runs ADD CONSTRAINT import_runs_by_user_fkey FOREIGN KEY (by_user) REFERENCES core.users(id);
ALTER TABLE core.mcp_tokens ADD CONSTRAINT mcp_tokens_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id) ON DELETE CASCADE;
ALTER TABLE core.memberships ADD CONSTRAINT memberships_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id) ON DELETE CASCADE;
ALTER TABLE core.record_file_removals ADD CONSTRAINT record_file_removals_record_file_id_fkey FOREIGN KEY (tenant_id, record_file_id) REFERENCES core.record_files(tenant_id, id) ON DELETE CASCADE;

-- ── Dòng hệ thống ────────────────────────────────────────────────────────────
INSERT INTO core.session_key (id, key) VALUES (1, decode(replace(gen_random_uuid()::text || gen_random_uuid()::text, '-', ''), 'hex'));

-- ── Khoá ký claims phiên: chỉ owner ──────────────────────────────────────────
-- barista_app không đọc được khoá (không GRANT nào, RLS đóng với mọi vai không phải chủ bảng); hàm DEFINER core.open_session đọc bằng quyền owner.
REVOKE ALL ON TABLE core.session_key FROM PUBLIC;

-- ── Cài đặt mức DB ───────────────────────────────────────────────────────────
-- App KHÔNG được tạo bảng tạm: bảng claims giả không tạo nổi (kể cả sau DISCARD TEMP), nên hàm đọc claims không phải kiểm chủ bảng mỗi lần gọi.
-- Hàm DEFINER chạy bằng owner (chủ DB) nên vẫn tạo được. Quyền cấp DB không đi theo CREATE DATABASE … TEMPLATE — nhân bản DB thì đặt lại (dev_reset.sh).
DO $$ BEGIN
    EXECUTE format('REVOKE TEMP ON DATABASE %I FROM PUBLIC, barista_app', current_database());
END $$;
