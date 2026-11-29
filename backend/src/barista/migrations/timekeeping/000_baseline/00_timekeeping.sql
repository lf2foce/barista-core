-- module: timekeeping
-- BẢN GỐC (ADR 0269 mục C): trạng thái schema của module sau toàn bộ chuỗi migration trước đó — sinh từ DB đã migrate, đã so khớp
-- với chuỗi cũ (scripts/schema_compare.py). Lịch sử + lý do từng thay đổi: docs/migrations-history.md. Thay đổi mới = file NNN_*.sql mới.
SET LOCAL check_function_bodies = off;

CREATE SCHEMA timekeeping;
GRANT USAGE ON SCHEMA timekeeping TO barista_app;

-- ── Hàm ──────────────────────────────────────────────────────────────────────

CREATE FUNCTION timekeeping.append_only() RETURNS trigger
    LANGUAGE plpgsql
    AS $$ BEGIN
 RAISE EXCEPTION 'Chấm công chỉ thêm: sửa = dòng mới (giờ bổ sung có duyệt, dòng xét, dòng điều chỉnh phép)' USING ERRCODE = 'restrict_violation';
END $$;

CREATE FUNCTION timekeeping.close_lines_guard() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog'
    AS $$
DECLARE closer uuid;
BEGIN
 IF TG_OP = 'DELETE' THEN RAISE EXCEPTION 'Bảng công đã chốt không xoá' USING ERRCODE = 'restrict_violation'; END IF;
 IF TG_OP = 'INSERT' THEN
  SELECT c.closed_by INTO closer FROM timekeeping.closes c WHERE c.tenant_id = NEW.tenant_id AND c.id = NEW.close_id;
  IF closer IS DISTINCT FROM NEW.closed_by THEN
   RAISE EXCEPTION 'Dòng bảng công phải mang đúng người chốt của lần chốt' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.user_id IS NOT NULL AND NEW.user_id = closer THEN
   RAISE EXCEPTION 'Không tự chốt bảng công của chính mình — nhờ quản lý khác' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.confirmed_at IS NOT NULL OR NEW.dispute <> '' THEN
   RAISE EXCEPTION 'Xác nhận bảng công là việc của người lao động' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
 END IF;
 IF (to_jsonb(NEW) - ARRAY['confirmed_at', 'dispute']) <> (to_jsonb(OLD) - ARRAY['confirmed_at', 'dispute']) THEN
  RAISE EXCEPTION 'Số liệu bảng công đã chốt không sửa — điều chỉnh ở kỳ sau' USING ERRCODE = 'restrict_violation';
 END IF;
 IF OLD.confirmed_at IS NOT NULL OR OLD.dispute <> '' THEN
  RAISE EXCEPTION 'Đã xác nhận / phản hồi bảng công này' USING ERRCODE = 'restrict_violation';
 END IF;
 IF NEW.user_id IS NULL OR NEW.user_id IS DISTINCT FROM core.me() THEN
  RAISE EXCEPTION 'Chỉ chính người lao động xác nhận bảng công của mình' USING ERRCODE = 'check_violation';
 END IF;
 RETURN NEW;
END $$;

CREATE FUNCTION timekeeping.enrolments_self() RETURNS trigger
    LANGUAGE plpgsql
    AS $$ BEGIN
 IF NEW.user_id = NEW.created_by THEN
  RAISE EXCEPTION 'Không tự gán cách chấm công cho chính mình' USING ERRCODE = 'check_violation';
 END IF;
 RETURN NEW;
END $$;

CREATE FUNCTION timekeeping.leave_ledger_self() RETURNS trigger
    LANGUAGE plpgsql
    AS $$ BEGIN
 IF NEW.kind IN ('grant', 'adjust') AND NEW.user_id = NEW.created_by THEN
  RAISE EXCEPTION 'Không tự cấp / điều chỉnh phép cho chính mình' USING ERRCODE = 'check_violation';
 END IF;
 RETURN NEW;
END $$;

CREATE FUNCTION timekeeping.month_closed(p_tenant uuid, p_user uuid, p_day date) RETURNS boolean
    LANGUAGE sql STABLE SECURITY DEFINER
    SET search_path TO 'pg_catalog'
    AS $$
 SELECT EXISTS (SELECT 1 FROM timekeeping.close_lines c WHERE c.tenant_id = p_tenant AND c.user_id = p_user AND c.period = date_trunc('month', p_day)::date)
$$;

CREATE FUNCTION timekeeping.punch_reviews_guard() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog'
    AS $$
DECLARE r record;
BEGIN
 SELECT p.user_id, p.at INTO r FROM timekeeping.punches p WHERE p.tenant_id = NEW.tenant_id AND p.id = NEW.punch_id;
 IF r.user_id IS NOT NULL AND r.user_id = NEW.reviewed_by THEN
  RAISE EXCEPTION 'Không tự xét giờ chấm của chính mình — nhờ quản lý khác' USING ERRCODE = 'check_violation';
 END IF;
 IF timekeeping.month_closed(NEW.tenant_id, r.user_id, (r.at AT TIME ZONE core.tz())::date) THEN
  RAISE EXCEPTION 'Tháng này của người này đã chốt bảng công' USING ERRCODE = 'restrict_violation';
 END IF;
 RETURN NEW;
END $$;

CREATE FUNCTION timekeeping.punches_guard() RETURNS trigger
    LANGUAGE plpgsql
    AS $$ BEGIN
 IF timekeeping.month_closed(NEW.tenant_id, NEW.user_id, (NEW.at AT TIME ZONE core.tz())::date) THEN
  RAISE EXCEPTION 'Tháng này của người này đã chốt bảng công — điều chỉnh vào kỳ sau' USING ERRCODE = 'restrict_violation';
 END IF;
 IF NEW.method = 'import' AND NEW.user_id = NEW.created_by THEN
  RAISE EXCEPTION 'Không tự nhập giờ chấm cho chính mình' USING ERRCODE = 'check_violation';
 END IF;
 IF NEW.method = 'correction' AND NEW.user_id IS NOT NULL AND NEW.user_id = ANY (NEW.approved_by) THEN
  RAISE EXCEPTION 'Không tự duyệt giờ bổ sung của chính mình' USING ERRCODE = 'check_violation';
 END IF;
 IF NEW.method = 'web' AND NEW.user_id IS DISTINCT FROM NEW.created_by THEN
  RAISE EXCEPTION 'Chấm công trên app là của chính người chấm' USING ERRCODE = 'check_violation';
 END IF;
 RETURN NEW;
END $$;

CREATE FUNCTION timekeeping.requests_guard() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
DECLARE d0 date; d1 date;
BEGIN
 IF TG_TABLE_NAME = 'leave_requests' THEN d0 := NEW.from_day; d1 := NEW.to_day; ELSE d0 := NEW.day; d1 := NEW.day; END IF;
 IF NEW.status = 'approved' AND (TG_OP = 'INSERT' OR OLD.status <> 'approved') THEN
  IF NEW.user_id = ANY (NEW.approved_by) OR cardinality(NEW.approved_by) = 0 THEN
   RAISE EXCEPTION 'Đơn cần người khác duyệt' USING ERRCODE = 'check_violation';
  END IF;
  IF timekeeping.month_closed(NEW.tenant_id, NEW.user_id, d0) OR timekeeping.month_closed(NEW.tenant_id, NEW.user_id, d1) THEN
   RAISE EXCEPTION 'Tháng của đơn này đã chốt bảng công' USING ERRCODE = 'restrict_violation';
  END IF;
 END IF;
 IF TG_OP = 'UPDATE' AND OLD.status <> 'requested' THEN
  RAISE EXCEPTION 'Đơn đã xử lý — không đổi trạng thái nữa' USING ERRCODE = 'restrict_violation';
 END IF;
 RETURN NEW;
END $$;

CREATE FUNCTION timekeeping.site_check(p_site uuid, p_ip inet) RETURNS text
    LANGUAGE sql STABLE SECURITY DEFINER
    SET search_path TO 'pg_catalog'
    AS $$
 SELECT CASE WHEN s.id IS NULL OR NOT s.active THEN 'no_site' WHEN p_ip IS NULL THEN 'ip_unknown'
             WHEN EXISTS (SELECT 1 FROM unnest(s.ip_ranges) r WHERE p_ip <<= r) THEN '' ELSE 'ip_outside' END
 FROM (SELECT 1) one LEFT JOIN timekeeping.sites s ON s.tenant_id = core.tenant() AND s.id = p_site
$$;

-- ── timekeeping.closes ─────────────────────────────────────────────────────
CREATE TABLE timekeeping.closes (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    period date NOT NULL,
    team_id uuid,
    confirm_by date NOT NULL,
    closed_by uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT closes_period_check CHECK ((EXTRACT(day FROM period) = (1)::numeric))
);

ALTER TABLE timekeeping.closes FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE timekeeping.closes IS 'resource=timekeeping';
ALTER TABLE timekeeping.closes ADD CONSTRAINT closes_pkey PRIMARY KEY (id);
ALTER TABLE timekeeping.closes ADD CONSTRAINT closes_tenant_id_id_key UNIQUE (tenant_id, id);
ALTER TABLE timekeeping.closes ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON timekeeping.closes USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('timekeeping'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((closed_by IS NOT NULL) AND (closed_by = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((closed_by IS NOT NULL) AND (closed_by = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((closed_by IS NOT NULL) AND (closed_by = ( SELECT core.me() AS me)))
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('timekeeping'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((closed_by IS NOT NULL) AND (closed_by = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((closed_by IS NOT NULL) AND (closed_by = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((closed_by IS NOT NULL) AND (closed_by = ( SELECT core.me() AS me)))
    ELSE false
END));
CREATE TRIGGER closes_append_only BEFORE DELETE OR UPDATE ON timekeeping.closes FOR EACH ROW EXECUTE FUNCTION timekeeping.append_only();
ALTER TABLE timekeeping.closes ADD CONSTRAINT closes_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE timekeeping.closes TO barista_app;

-- ── timekeeping.close_lines ────────────────────────────────────────────────
CREATE TABLE timekeeping.close_lines (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    close_id uuid NOT NULL,
    period date NOT NULL,
    user_id uuid NOT NULL,
    team_id uuid,
    totals jsonb NOT NULL,
    confirm_by date NOT NULL,
    closed_by uuid NOT NULL,
    inputs_hash text NOT NULL,
    confirmed_at timestamp with time zone,
    dispute text DEFAULT ''::text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT close_lines_dispute_check CHECK ((length(dispute) <= 500)),
    CONSTRAINT close_lines_inputs_hash_check CHECK ((length(inputs_hash) = 64)),
    CONSTRAINT close_lines_totals_check CHECK ((jsonb_typeof(totals) = 'object'::text))
);

ALTER TABLE timekeeping.close_lines FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE timekeeping.close_lines IS 'resource=timekeeping';
ALTER TABLE timekeeping.close_lines ADD CONSTRAINT close_lines_pkey PRIMARY KEY (id);
ALTER TABLE timekeeping.close_lines ADD CONSTRAINT close_lines_tenant_id_id_key UNIQUE (tenant_id, id);
ALTER TABLE timekeeping.close_lines ADD CONSTRAINT close_lines_tenant_id_user_id_period_key UNIQUE (tenant_id, user_id, period);
ALTER TABLE timekeeping.close_lines ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON timekeeping.close_lines USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('timekeeping'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me)))
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('timekeeping'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me)))
    ELSE false
END));
CREATE TRIGGER close_lines_guard BEFORE INSERT OR DELETE OR UPDATE ON timekeeping.close_lines FOR EACH ROW EXECUTE FUNCTION timekeeping.close_lines_guard();
ALTER TABLE timekeeping.close_lines ADD CONSTRAINT close_lines_tenant_id_close_id_fkey FOREIGN KEY (tenant_id, close_id) REFERENCES timekeeping.closes(tenant_id, id);
ALTER TABLE timekeeping.close_lines ADD CONSTRAINT close_lines_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE timekeeping.close_lines ADD CONSTRAINT close_lines_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id);
GRANT SELECT,INSERT ON TABLE timekeeping.close_lines TO barista_app;
GRANT UPDATE(confirmed_at) ON TABLE timekeeping.close_lines TO barista_app;
GRANT UPDATE(dispute) ON TABLE timekeeping.close_lines TO barista_app;

-- ── timekeeping.corrections ────────────────────────────────────────────────
CREATE TABLE timekeeping.corrections (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    user_id uuid NOT NULL,
    team_id uuid,
    at timestamp with time zone NOT NULL,
    direction text NOT NULL,
    reason text NOT NULL,
    status text DEFAULT 'requested'::text NOT NULL,
    approval_id uuid,
    punch_id uuid,
    requested_by uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT corrections_direction_check CHECK ((direction = ANY (ARRAY['in'::text, 'out'::text]))),
    CONSTRAINT corrections_reason_check CHECK (((btrim(reason) <> ''::text) AND (length(reason) <= 300))),
    CONSTRAINT corrections_status_check CHECK ((status = ANY (ARRAY['requested'::text, 'approved'::text, 'rejected'::text])))
);

ALTER TABLE timekeeping.corrections FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE timekeeping.corrections IS 'resource=timekeeping';
ALTER TABLE timekeeping.corrections ADD CONSTRAINT corrections_pkey PRIMARY KEY (id);
ALTER TABLE timekeeping.corrections ADD CONSTRAINT corrections_tenant_id_id_key UNIQUE (tenant_id, id);
ALTER TABLE timekeeping.corrections ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON timekeeping.corrections USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('timekeeping'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me)))
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('timekeeping'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me)))
    ELSE false
END));
ALTER TABLE timekeeping.corrections ADD CONSTRAINT corrections_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE timekeeping.corrections ADD CONSTRAINT corrections_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id);
GRANT SELECT,INSERT ON TABLE timekeeping.corrections TO barista_app;
GRANT UPDATE(status) ON TABLE timekeeping.corrections TO barista_app;
GRANT UPDATE(approval_id) ON TABLE timekeeping.corrections TO barista_app;
GRANT UPDATE(punch_id) ON TABLE timekeeping.corrections TO barista_app;

-- ── timekeeping.leave_ledger ───────────────────────────────────────────────
CREATE TABLE timekeeping.leave_ledger (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    user_id uuid NOT NULL,
    team_id uuid,
    leave_type text NOT NULL,
    year integer NOT NULL,
    days numeric(6,1) NOT NULL,
    kind text NOT NULL,
    request_id uuid,
    note text DEFAULT ''::text NOT NULL,
    key text NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT leave_ledger_check CHECK (((kind = 'taken'::text) = (request_id IS NOT NULL))),
    CONSTRAINT leave_ledger_check1 CHECK (((kind <> ALL (ARRAY['taken'::text, 'expire'::text])) OR (days < (0)::numeric))),
    CONSTRAINT leave_ledger_days_check CHECK ((days <> (0)::numeric)),
    CONSTRAINT leave_ledger_key_check CHECK ((btrim(key) <> ''::text)),
    CONSTRAINT leave_ledger_kind_check CHECK ((kind = ANY (ARRAY['grant'::text, 'taken'::text, 'adjust'::text, 'expire'::text, 'carry'::text]))),
    CONSTRAINT leave_ledger_note_check CHECK ((length(note) <= 300)),
    CONSTRAINT leave_ledger_year_check CHECK (((year >= 2000) AND (year <= 2100)))
);

ALTER TABLE timekeeping.leave_ledger FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE timekeeping.leave_ledger IS 'resource=timekeeping';
ALTER TABLE timekeeping.leave_ledger ADD CONSTRAINT leave_ledger_pkey PRIMARY KEY (id);
ALTER TABLE timekeeping.leave_ledger ADD CONSTRAINT leave_ledger_tenant_id_key_key UNIQUE (tenant_id, key);
CREATE INDEX leave_ledger_user ON timekeeping.leave_ledger USING btree (tenant_id, user_id, leave_type, year);
ALTER TABLE timekeeping.leave_ledger ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON timekeeping.leave_ledger USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('timekeeping'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me)))
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('timekeeping'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me)))
    ELSE false
END));
CREATE TRIGGER leave_ledger_append_only BEFORE DELETE OR UPDATE ON timekeeping.leave_ledger FOR EACH ROW EXECUTE FUNCTION timekeeping.append_only();
CREATE TRIGGER leave_ledger_self BEFORE INSERT ON timekeeping.leave_ledger FOR EACH ROW EXECUTE FUNCTION timekeeping.leave_ledger_self();
ALTER TABLE timekeeping.leave_ledger ADD CONSTRAINT leave_ledger_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE timekeeping.leave_ledger ADD CONSTRAINT leave_ledger_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id);
GRANT SELECT,INSERT ON TABLE timekeeping.leave_ledger TO barista_app;

-- ── timekeeping.leave_requests ─────────────────────────────────────────────
CREATE TABLE timekeeping.leave_requests (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    user_id uuid NOT NULL,
    team_id uuid,
    leave_type text NOT NULL,
    from_day date NOT NULL,
    to_day date NOT NULL,
    half_day boolean DEFAULT false NOT NULL,
    days numeric(6,1) NOT NULL,
    reason text DEFAULT ''::text NOT NULL,
    status text DEFAULT 'requested'::text NOT NULL,
    approval_id uuid,
    approved_by uuid[] DEFAULT '{}'::uuid[] NOT NULL,
    requested_by uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT leave_requests_check CHECK (((to_day >= from_day) AND ((to_day - from_day) <= 92))),
    CONSTRAINT leave_requests_check1 CHECK (((NOT half_day) OR (from_day = to_day))),
    CONSTRAINT leave_requests_days_check CHECK ((days > (0)::numeric)),
    CONSTRAINT leave_requests_reason_check CHECK ((length(reason) <= 300)),
    CONSTRAINT leave_requests_status_check CHECK ((status = ANY (ARRAY['requested'::text, 'approved'::text, 'rejected'::text, 'cancelled'::text])))
);

ALTER TABLE timekeeping.leave_requests FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE timekeeping.leave_requests IS 'resource=timekeeping';
ALTER TABLE timekeeping.leave_requests ADD CONSTRAINT leave_requests_pkey PRIMARY KEY (id);
ALTER TABLE timekeeping.leave_requests ADD CONSTRAINT leave_requests_tenant_id_id_key UNIQUE (tenant_id, id);
CREATE INDEX leave_requests_user ON timekeeping.leave_requests USING btree (tenant_id, user_id, from_day);
ALTER TABLE timekeeping.leave_requests ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON timekeeping.leave_requests USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('timekeeping'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me)))
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('timekeeping'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me)))
    ELSE false
END));
CREATE TRIGGER leave_requests_guard BEFORE INSERT OR UPDATE ON timekeeping.leave_requests FOR EACH ROW EXECUTE FUNCTION timekeeping.requests_guard();
ALTER TABLE timekeeping.leave_requests ADD CONSTRAINT leave_requests_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE timekeeping.leave_requests ADD CONSTRAINT leave_requests_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id);
GRANT SELECT,INSERT ON TABLE timekeeping.leave_requests TO barista_app;
GRANT UPDATE(status) ON TABLE timekeeping.leave_requests TO barista_app;
GRANT UPDATE(approval_id) ON TABLE timekeeping.leave_requests TO barista_app;
GRANT UPDATE(approved_by) ON TABLE timekeeping.leave_requests TO barista_app;

-- ── timekeeping.leave_types ────────────────────────────────────────────────
CREATE TABLE timekeeping.leave_types (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    code text NOT NULL,
    name text NOT NULL,
    paid_by text NOT NULL,
    uses_balance boolean DEFAULT false NOT NULL,
    active boolean DEFAULT true NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT leave_types_code_check CHECK ((code ~ '^[A-Z0-9][A-Z0-9_-]{0,29}$'::text)),
    CONSTRAINT leave_types_name_check CHECK (((btrim(name) <> ''::text) AND (length(name) <= 120))),
    CONSTRAINT leave_types_paid_by_check CHECK ((paid_by = ANY (ARRAY['company'::text, 'insurance'::text, 'none'::text])))
);

ALTER TABLE timekeeping.leave_types FORCE ROW LEVEL SECURITY;
ALTER TABLE timekeeping.leave_types ADD CONSTRAINT leave_types_pkey PRIMARY KEY (id);
ALTER TABLE timekeeping.leave_types ADD CONSTRAINT leave_types_tenant_id_code_key UNIQUE (tenant_id, code);
ALTER TABLE timekeeping.leave_types ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON timekeeping.leave_types AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON timekeeping.leave_types USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE timekeeping.leave_types ADD CONSTRAINT leave_types_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE timekeeping.leave_types TO barista_app;

-- ── timekeeping.overtime_requests ──────────────────────────────────────────
CREATE TABLE timekeeping.overtime_requests (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    user_id uuid NOT NULL,
    team_id uuid,
    day date NOT NULL,
    minutes integer NOT NULL,
    reason text NOT NULL,
    status text DEFAULT 'requested'::text NOT NULL,
    approval_id uuid,
    approved_by uuid[] DEFAULT '{}'::uuid[] NOT NULL,
    requested_by uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT overtime_requests_minutes_check CHECK (((minutes >= 15) AND (minutes <= 720))),
    CONSTRAINT overtime_requests_reason_check CHECK (((btrim(reason) <> ''::text) AND (length(reason) <= 300))),
    CONSTRAINT overtime_requests_status_check CHECK ((status = ANY (ARRAY['requested'::text, 'approved'::text, 'rejected'::text, 'cancelled'::text])))
);

ALTER TABLE timekeeping.overtime_requests FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE timekeeping.overtime_requests IS 'resource=timekeeping';
ALTER TABLE timekeeping.overtime_requests ADD CONSTRAINT overtime_requests_pkey PRIMARY KEY (id);
ALTER TABLE timekeeping.overtime_requests ADD CONSTRAINT overtime_requests_tenant_id_id_key UNIQUE (tenant_id, id);
CREATE INDEX overtime_user ON timekeeping.overtime_requests USING btree (tenant_id, user_id, day);
ALTER TABLE timekeeping.overtime_requests ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON timekeeping.overtime_requests USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('timekeeping'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me)))
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('timekeeping'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me)))
    ELSE false
END));
CREATE TRIGGER overtime_requests_guard BEFORE INSERT OR UPDATE ON timekeeping.overtime_requests FOR EACH ROW EXECUTE FUNCTION timekeeping.requests_guard();
ALTER TABLE timekeeping.overtime_requests ADD CONSTRAINT overtime_requests_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE timekeeping.overtime_requests ADD CONSTRAINT overtime_requests_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id);
GRANT SELECT,INSERT ON TABLE timekeeping.overtime_requests TO barista_app;
GRANT UPDATE(status) ON TABLE timekeeping.overtime_requests TO barista_app;
GRANT UPDATE(approval_id) ON TABLE timekeeping.overtime_requests TO barista_app;
GRANT UPDATE(approved_by) ON TABLE timekeeping.overtime_requests TO barista_app;

-- ── timekeeping.patterns ───────────────────────────────────────────────────
CREATE TABLE timekeeping.patterns (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    code text NOT NULL,
    name text NOT NULL,
    weekdays integer[] NOT NULL,
    starts time without time zone NOT NULL,
    ends time without time zone NOT NULL,
    break_minutes integer DEFAULT 60 NOT NULL,
    grace_minutes integer DEFAULT 0 NOT NULL,
    active boolean DEFAULT true NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT patterns_break_minutes_check CHECK (((break_minutes >= 0) AND (break_minutes <= 240))),
    CONSTRAINT patterns_check CHECK ((ends > starts)),
    CONSTRAINT patterns_code_check CHECK ((code ~ '^[A-Z0-9][A-Z0-9_-]{0,29}$'::text)),
    CONSTRAINT patterns_grace_minutes_check CHECK (((grace_minutes >= 0) AND (grace_minutes <= 120))),
    CONSTRAINT patterns_name_check CHECK (((btrim(name) <> ''::text) AND (length(name) <= 120))),
    CONSTRAINT patterns_weekdays_check CHECK (((cardinality(weekdays) BETWEEN 1 AND 7) AND (weekdays <@ ARRAY[1, 2, 3, 4, 5, 6, 7])))
);

ALTER TABLE timekeeping.patterns FORCE ROW LEVEL SECURITY;
ALTER TABLE timekeeping.patterns ADD CONSTRAINT patterns_pkey PRIMARY KEY (id);
ALTER TABLE timekeeping.patterns ADD CONSTRAINT patterns_tenant_id_code_key UNIQUE (tenant_id, code);
ALTER TABLE timekeeping.patterns ADD CONSTRAINT patterns_tenant_id_id_key UNIQUE (tenant_id, id);
ALTER TABLE timekeeping.patterns ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON timekeeping.patterns AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON timekeeping.patterns USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE timekeeping.patterns ADD CONSTRAINT patterns_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE timekeeping.patterns TO barista_app;

-- ── timekeeping.punches ────────────────────────────────────────────────────
CREATE TABLE timekeeping.punches (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    user_id uuid NOT NULL,
    team_id uuid,
    at timestamp with time zone NOT NULL,
    direction text NOT NULL,
    method text NOT NULL,
    site_id uuid,
    ip inet,
    flags text[] DEFAULT '{}'::text[] NOT NULL,
    note text DEFAULT ''::text NOT NULL,
    approved_by uuid[] DEFAULT '{}'::uuid[] NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT punches_check CHECK (((method <> 'correction'::text) OR (cardinality(approved_by) > 0))),
    CONSTRAINT punches_direction_check CHECK ((direction = ANY (ARRAY['in'::text, 'out'::text]))),
    CONSTRAINT punches_method_check CHECK ((method = ANY (ARRAY['web'::text, 'import'::text, 'correction'::text]))),
    CONSTRAINT punches_note_check CHECK ((length(note) <= 300))
);

ALTER TABLE timekeeping.punches FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE timekeeping.punches IS 'resource=timekeeping';
ALTER TABLE timekeeping.punches ADD CONSTRAINT punches_pkey PRIMARY KEY (id);
ALTER TABLE timekeeping.punches ADD CONSTRAINT punches_tenant_id_id_key UNIQUE (tenant_id, id);
CREATE INDEX punches_flagged ON timekeeping.punches USING btree (tenant_id, at) WHERE (flags <> '{}'::text[]);
CREATE INDEX punches_user_at ON timekeeping.punches USING btree (tenant_id, user_id, at);
ALTER TABLE timekeeping.punches ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON timekeeping.punches USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('timekeeping'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me)))
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('timekeeping'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me)))
    ELSE false
END));
CREATE TRIGGER punches_append_only BEFORE DELETE OR UPDATE ON timekeeping.punches FOR EACH ROW EXECUTE FUNCTION timekeeping.append_only();
CREATE TRIGGER punches_guard BEFORE INSERT ON timekeeping.punches FOR EACH ROW EXECUTE FUNCTION timekeeping.punches_guard();
ALTER TABLE timekeeping.punches ADD CONSTRAINT punches_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE timekeeping.punches ADD CONSTRAINT punches_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id);
GRANT SELECT,INSERT ON TABLE timekeeping.punches TO barista_app;

-- ── timekeeping.punch_reviews ──────────────────────────────────────────────
CREATE TABLE timekeeping.punch_reviews (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    punch_id uuid NOT NULL,
    decision text NOT NULL,
    note text DEFAULT ''::text NOT NULL,
    reviewed_by uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT punch_reviews_decision_check CHECK ((decision = ANY (ARRAY['accept'::text, 'reject'::text]))),
    CONSTRAINT punch_reviews_note_check CHECK ((length(note) <= 300))
);

ALTER TABLE timekeeping.punch_reviews FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE timekeeping.punch_reviews IS 'parent=timekeeping.punches';
ALTER TABLE timekeeping.punch_reviews ADD CONSTRAINT punch_reviews_pkey PRIMARY KEY (id);
ALTER TABLE timekeeping.punch_reviews ADD CONSTRAINT punch_reviews_tenant_id_punch_id_key UNIQUE (tenant_id, punch_id);
ALTER TABLE timekeeping.punch_reviews ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON timekeeping.punch_reviews USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM timekeeping.punches p
  WHERE (p.id = punch_reviews.punch_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM timekeeping.punches p
  WHERE (p.id = punch_reviews.punch_id)))));
CREATE TRIGGER punch_reviews_append_only BEFORE DELETE OR UPDATE ON timekeeping.punch_reviews FOR EACH ROW EXECUTE FUNCTION timekeeping.append_only();
CREATE TRIGGER punch_reviews_guard BEFORE INSERT ON timekeeping.punch_reviews FOR EACH ROW EXECUTE FUNCTION timekeeping.punch_reviews_guard();
ALTER TABLE timekeeping.punch_reviews ADD CONSTRAINT punch_reviews_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE timekeeping.punch_reviews ADD CONSTRAINT punch_reviews_tenant_id_punch_id_fkey FOREIGN KEY (tenant_id, punch_id) REFERENCES timekeeping.punches(tenant_id, id);
GRANT SELECT,INSERT ON TABLE timekeeping.punch_reviews TO barista_app;

-- ── timekeeping.sites ──────────────────────────────────────────────────────
CREATE TABLE timekeeping.sites (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    code text NOT NULL,
    name text NOT NULL,
    ip_ranges cidr[] DEFAULT '{}'::cidr[] NOT NULL,
    geo_lat numeric(9,6),
    geo_lng numeric(9,6),
    geo_radius_m integer,
    active boolean DEFAULT true NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT sites_check CHECK ((((geo_lat IS NULL) = (geo_lng IS NULL)) AND ((geo_lat IS NULL) = (geo_radius_m IS NULL)))),
    CONSTRAINT sites_code_check CHECK ((code ~ '^[A-Z0-9][A-Z0-9_-]{0,29}$'::text)),
    CONSTRAINT sites_geo_radius_m_check CHECK (((geo_radius_m IS NULL) OR ((geo_radius_m >= 20) AND (geo_radius_m <= 5000)))),
    CONSTRAINT sites_name_check CHECK (((btrim(name) <> ''::text) AND (length(name) <= 120)))
);

ALTER TABLE timekeeping.sites FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE timekeeping.sites IS 'resource=timekeeping.policy';
ALTER TABLE timekeeping.sites ADD CONSTRAINT sites_pkey PRIMARY KEY (id);
ALTER TABLE timekeeping.sites ADD CONSTRAINT sites_tenant_id_code_key UNIQUE (tenant_id, code);
ALTER TABLE timekeeping.sites ADD CONSTRAINT sites_tenant_id_id_key UNIQUE (tenant_id, id);
ALTER TABLE timekeeping.sites ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON timekeeping.sites USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('timekeeping.policy'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('timekeeping.policy'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END));
ALTER TABLE timekeeping.sites ADD CONSTRAINT sites_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE timekeeping.sites TO barista_app;

-- ── timekeeping.enrolments ─────────────────────────────────────────────────
CREATE TABLE timekeeping.enrolments (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    user_id uuid NOT NULL,
    team_id uuid,
    pattern_id uuid NOT NULL,
    site_id uuid,
    mode text NOT NULL,
    valid_from date NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT enrolments_mode_check CHECK ((mode = ANY (ARRAY['punch'::text, 'exception'::text, 'off'::text])))
);

ALTER TABLE timekeeping.enrolments FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE timekeeping.enrolments IS 'resource=timekeeping';
ALTER TABLE timekeeping.enrolments ADD CONSTRAINT enrolments_pkey PRIMARY KEY (id);
ALTER TABLE timekeeping.enrolments ADD CONSTRAINT enrolments_tenant_id_id_key UNIQUE (tenant_id, id);
ALTER TABLE timekeeping.enrolments ADD CONSTRAINT enrolments_tenant_id_user_id_valid_from_key UNIQUE (tenant_id, user_id, valid_from);
ALTER TABLE timekeeping.enrolments ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON timekeeping.enrolments USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('timekeeping'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me)))
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('timekeeping'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me)))
    ELSE false
END));
CREATE TRIGGER enrolments_append_only BEFORE DELETE OR UPDATE ON timekeeping.enrolments FOR EACH ROW EXECUTE FUNCTION timekeeping.append_only();
CREATE TRIGGER enrolments_self BEFORE INSERT ON timekeeping.enrolments FOR EACH ROW EXECUTE FUNCTION timekeeping.enrolments_self();
ALTER TABLE timekeeping.enrolments ADD CONSTRAINT enrolments_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE timekeeping.enrolments ADD CONSTRAINT enrolments_tenant_id_pattern_id_fkey FOREIGN KEY (tenant_id, pattern_id) REFERENCES timekeeping.patterns(tenant_id, id);
ALTER TABLE timekeeping.enrolments ADD CONSTRAINT enrolments_tenant_id_site_id_fkey FOREIGN KEY (tenant_id, site_id) REFERENCES timekeeping.sites(tenant_id, id);
ALTER TABLE timekeeping.enrolments ADD CONSTRAINT enrolments_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id);
GRANT SELECT,INSERT ON TABLE timekeeping.enrolments TO barista_app;

-- ── Hàm có chữ ký dùng kiểu dòng của bảng ────────────────────────────────────

REVOKE ALL ON FUNCTION timekeeping.site_check(p_site uuid, p_ip inet) FROM PUBLIC;
GRANT ALL ON FUNCTION timekeeping.site_check(p_site uuid, p_ip inet) TO barista_app;
