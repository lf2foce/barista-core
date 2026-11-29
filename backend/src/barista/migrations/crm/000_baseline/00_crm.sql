-- module: crm, parties — lý do: khách của crm là một định danh ở Danh mục — hàm trigger parties.ensure_for_customer (tạo / nối định danh khi thêm khách) do gói Khách hàng đặt ở schema parties, chạy bằng quyền owner
-- BẢN GỐC (ADR 0269 mục C): trạng thái schema của module sau toàn bộ chuỗi migration trước đó — sinh từ DB đã migrate, đã so khớp
-- với chuỗi cũ (scripts/schema_compare.py). Lịch sử + lý do từng thay đổi: docs/migrations-history.md. Thay đổi mới = file NNN_*.sql mới.
SET LOCAL check_function_bodies = off;

CREATE SCHEMA crm;
GRANT USAGE ON SCHEMA crm TO barista_app;

-- ── Hàm ──────────────────────────────────────────────────────────────────────

CREATE FUNCTION crm.pipeline_follows_phase() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    IF (TG_OP = 'INSERT' AND NEW.pipeline_stage IS NULL)
       OR (TG_OP = 'UPDATE' AND NEW.stage IS DISTINCT FROM OLD.stage AND NEW.pipeline_stage IS NOT DISTINCT FROM OLD.pipeline_stage) THEN
        NEW.pipeline_stage := (SELECT s.key FROM crm.stages s WHERE s.tenant_id = NEW.tenant_id AND s.phase = NEW.stage AND s.active
                               ORDER BY s.sort, s.key LIMIT 1);
    END IF;
    RETURN NEW;
END $$;

CREATE FUNCTION crm.subject_visible_lead(id uuid) RETURNS boolean
    LANGUAGE sql STABLE
    AS $_$ SELECT EXISTS (SELECT 1 FROM crm.leads l WHERE l.id = $1) $_$;

-- ── Hàm gói này đặt ở schema của gói khác ────────────────────────────────────
CREATE FUNCTION parties.ensure_for_customer() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog'
    AS $$
DECLARE found UUID;
BEGIN
 IF NEW.party_id IS NOT NULL THEN RETURN NEW; END IF;
 IF NEW.phone IS NOT NULL THEN
  SELECT party_id INTO found FROM parties.identifiers WHERE tenant_id = NEW.tenant_id AND kind = 'phone' AND value = NEW.phone;
 END IF;
 IF found IS NULL THEN
  INSERT INTO parties.parties (tenant_id, kind, display_name, listed) VALUES (NEW.tenant_id, 'person', NEW.name, false) RETURNING id INTO found;
  IF NEW.phone IS NOT NULL THEN
   INSERT INTO parties.identifiers (tenant_id, party_id, kind, value, source) VALUES (NEW.tenant_id, found, 'phone', NEW.phone, 'crm');
  END IF;
 END IF;
 NEW.party_id := found;
 RETURN NEW;
END $$;

-- ── crm.lost_reasons ───────────────────────────────────────────────────────
CREATE TABLE crm.lost_reasons (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    key text NOT NULL,
    label text NOT NULL,
    sort smallint DEFAULT 100 NOT NULL,
    needs_note boolean DEFAULT false NOT NULL,
    active boolean DEFAULT true NOT NULL,
    updated_by uuid,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT lost_reasons_key_check CHECK ((key ~ '^[a-z][a-z0-9_]{1,39}$'::text)),
    CONSTRAINT lost_reasons_label_check CHECK (((btrim(label) <> ''::text) AND (length(label) <= 80)))
);

ALTER TABLE crm.lost_reasons FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE crm.lost_reasons IS 'Lý do mất khách do công ty đặt (ADR 0246): chọn khi đánh dấu lead mất; bộ mặc định đi kèm gói (Pack.records)';
ALTER TABLE crm.lost_reasons ADD CONSTRAINT lost_reasons_pkey PRIMARY KEY (tenant_id, key);
ALTER TABLE crm.lost_reasons ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON crm.lost_reasons AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON crm.lost_reasons USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE crm.lost_reasons ADD CONSTRAINT lost_reasons_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE crm.lost_reasons ADD CONSTRAINT lost_reasons_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES core.users(id);
GRANT SELECT,INSERT ON TABLE crm.lost_reasons TO barista_app;
GRANT UPDATE(label) ON TABLE crm.lost_reasons TO barista_app;
GRANT UPDATE(sort) ON TABLE crm.lost_reasons TO barista_app;
GRANT UPDATE(needs_note) ON TABLE crm.lost_reasons TO barista_app;
GRANT UPDATE(active) ON TABLE crm.lost_reasons TO barista_app;
GRANT UPDATE(updated_by) ON TABLE crm.lost_reasons TO barista_app;
GRANT UPDATE(updated_at) ON TABLE crm.lost_reasons TO barista_app;

-- ── crm.stage_moves ────────────────────────────────────────────────────────
CREATE TABLE crm.stage_moves (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    from_stage text NOT NULL,
    to_stage text NOT NULL,
    roles text[] DEFAULT '{}'::text[] NOT NULL,
    active boolean DEFAULT true NOT NULL,
    updated_by uuid,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT stage_moves_check CHECK ((from_stage <> to_stage)),
    CONSTRAINT stage_moves_from_stage_check CHECK ((from_stage ~ '^[a-z][a-z0-9_]{1,39}$'::text)),
    CONSTRAINT stage_moves_to_stage_check CHECK ((to_stage ~ '^[a-z][a-z0-9_]{1,39}$'::text))
);

ALTER TABLE crm.stage_moves FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE crm.stage_moves IS 'Chuyển chặng được phép (ADR 0264): công ty khai ⇒ crm.set_stage chỉ cho cặp đã khai (roles rỗng = mọi vai). Không dòng nào đang dùng ⇒ như cũ';
ALTER TABLE crm.stage_moves ADD CONSTRAINT stage_moves_pkey PRIMARY KEY (tenant_id, from_stage, to_stage);
ALTER TABLE crm.stage_moves ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON crm.stage_moves AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON crm.stage_moves USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE crm.stage_moves ADD CONSTRAINT stage_moves_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE crm.stage_moves ADD CONSTRAINT stage_moves_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES core.users(id);
GRANT SELECT,INSERT ON TABLE crm.stage_moves TO barista_app;
GRANT UPDATE(roles) ON TABLE crm.stage_moves TO barista_app;
GRANT UPDATE(active) ON TABLE crm.stage_moves TO barista_app;
GRANT UPDATE(updated_by) ON TABLE crm.stage_moves TO barista_app;
GRANT UPDATE(updated_at) ON TABLE crm.stage_moves TO barista_app;

-- ── crm.stages ─────────────────────────────────────────────────────────────
CREATE TABLE crm.stages (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    key text NOT NULL,
    label text NOT NULL,
    phase text NOT NULL,
    sort smallint DEFAULT 100 NOT NULL,
    tone text DEFAULT ''::text NOT NULL,
    active boolean DEFAULT true NOT NULL,
    updated_by uuid,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    idle_days smallint,
    CONSTRAINT stages_idle_days_check CHECK (((idle_days >= 1) AND (idle_days <= 365))),
    CONSTRAINT stages_key_check CHECK ((key ~ '^[a-z][a-z0-9_]{1,39}$'::text)),
    CONSTRAINT stages_label_check CHECK ((btrim(label) <> ''::text)),
    CONSTRAINT stages_phase_check CHECK ((phase = ANY (ARRAY['lead'::text, 'prospect'::text, 'deal'::text, 'lost'::text]))),
    CONSTRAINT stages_tone_check CHECK ((tone = ANY (ARRAY[''::text, 'blue'::text, 'purple'::text, 'green'::text, 'gray'::text, 'orange'::text, 'red'::text, 'teal'::text])))
);

ALTER TABLE crm.stages FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE crm.stages IS 'Chặng của lead do công ty đặt (0153): mỗi chặng thuộc MỘT giai đoạn; bộ mặc định đi kèm gói (Pack.records)';
COMMENT ON COLUMN crm.stages.idle_days IS 'Lead nằm ở chặng này quá ngần này ngày mà không chuyển chặng, không chăm sóc ⇒ "nằm im" (ADR 0246). NULL = không đặt ngưỡng';
ALTER TABLE crm.stages ADD CONSTRAINT stages_pkey PRIMARY KEY (tenant_id, key);
ALTER TABLE crm.stages ADD CONSTRAINT stages_tenant_id_key_phase_key UNIQUE (tenant_id, key, phase);
ALTER TABLE crm.stages ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON crm.stages AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON crm.stages USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE crm.stages ADD CONSTRAINT stages_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE crm.stages ADD CONSTRAINT stages_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES core.users(id);
GRANT SELECT,INSERT ON TABLE crm.stages TO barista_app;
GRANT UPDATE(label) ON TABLE crm.stages TO barista_app;
GRANT UPDATE(sort) ON TABLE crm.stages TO barista_app;
GRANT UPDATE(tone) ON TABLE crm.stages TO barista_app;
GRANT UPDATE(active) ON TABLE crm.stages TO barista_app;
GRANT UPDATE(updated_by) ON TABLE crm.stages TO barista_app;
GRANT UPDATE(updated_at) ON TABLE crm.stages TO barista_app;
GRANT UPDATE(idle_days) ON TABLE crm.stages TO barista_app;

-- ── crm.activities ─────────────────────────────────────────────────────────
CREATE TABLE crm.activities (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    lead_id uuid NOT NULL,
    kind text NOT NULL,
    note text DEFAULT ''::text NOT NULL,
    by_user uuid,
    at timestamp with time zone DEFAULT now() NOT NULL,
    outcome text DEFAULT ''::text NOT NULL,
    source text DEFAULT 'live'::text NOT NULL,
    origin text DEFAULT ''::text NOT NULL,
    ext_ref text DEFAULT ''::text NOT NULL,
    author_ref text DEFAULT ''::text NOT NULL,
    data jsonb DEFAULT '{}'::jsonb NOT NULL,
    imported_by uuid,
    imported_at timestamp with time zone,
    CONSTRAINT activities_import_marked CHECK ((((source = 'live'::text) AND (origin = ''::text) AND (ext_ref = ''::text) AND (imported_at IS NULL)) OR ((source = 'import'::text) AND (origin ~ '^[a-z][a-z0-9_]{1,39}$'::text) AND (btrim(ext_ref) <> ''::text) AND (imported_at IS NOT NULL)))),
    CONSTRAINT activities_kind_check CHECK ((kind = ANY (ARRAY['call'::text, 'meet'::text, 'zalo'::text, 'email'::text, 'visit'::text, 'send_profile'::text, 'note'::text]))),
    CONSTRAINT activities_outcome_check CHECK ((outcome = ANY (ARRAY[''::text, 'connected'::text, 'no_answer'::text, 'busy'::text, 'wrong_number'::text]))),
    CONSTRAINT activities_source_check CHECK ((source = ANY (ARRAY['live'::text, 'import'::text])))
);

ALTER TABLE crm.activities FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE crm.activities IS 'parent=crm.leads';
COMMENT ON COLUMN crm.activities.source IS 'live = ghi trong Barista (giờ ghi); import = nạp từ hệ khác giữ giờ gốc + người làm (0174)';
COMMENT ON COLUMN crm.activities.author_ref IS 'Mã người làm ở hệ nguồn khi không khớp thành viên (by_user trống) — 0174';
ALTER TABLE crm.activities ADD CONSTRAINT activities_pkey PRIMARY KEY (id);
CREATE INDEX idx_activities_at ON crm.activities USING btree (tenant_id, at);
CREATE INDEX idx_activities_lead ON crm.activities USING btree (lead_id, at DESC);
CREATE UNIQUE INDEX uq_activities_import ON crm.activities USING btree (tenant_id, origin, ext_ref) WHERE (source = 'import'::text);
ALTER TABLE crm.activities ENABLE ROW LEVEL SECURITY;
ALTER TABLE crm.activities ADD CONSTRAINT activities_by_user_fkey FOREIGN KEY (by_user) REFERENCES core.users(id);
ALTER TABLE crm.activities ADD CONSTRAINT activities_imported_by_fkey FOREIGN KEY (imported_by) REFERENCES core.users(id);
ALTER TABLE crm.activities ADD CONSTRAINT activities_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE crm.activities TO barista_app;

-- ── crm.appointments ───────────────────────────────────────────────────────
CREATE TABLE crm.appointments (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    lead_id uuid NOT NULL,
    kind text NOT NULL,
    place text DEFAULT ''::text NOT NULL,
    note text DEFAULT ''::text NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    outcome text DEFAULT ''::text NOT NULL,
    CONSTRAINT appointments_kind_check CHECK ((kind = ANY (ARRAY['meet'::text, 'visit'::text, 'call'::text]))),
    CONSTRAINT appointments_outcome_check CHECK ((outcome = ANY (ARRAY[''::text, 'done'::text, 'missed'::text])))
);

ALTER TABLE crm.appointments FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE crm.appointments IS 'parent=crm.leads';
COMMENT ON COLUMN crm.appointments.outcome IS 'Kết quả gặp do CRM ghi (phần riêng của CRM). Trạng thái sắp tới / đã xong / đã huỷ và giờ hẹn đọc từ lịch chung (schedule.events) — ADR 0270';
ALTER TABLE crm.appointments ADD CONSTRAINT appointments_pkey PRIMARY KEY (id);
CREATE INDEX idx_appointments_lead ON crm.appointments USING btree (lead_id, created_at DESC);
ALTER TABLE crm.appointments ENABLE ROW LEVEL SECURITY;
ALTER TABLE crm.appointments ADD CONSTRAINT appointments_created_by_fkey FOREIGN KEY (created_by) REFERENCES core.users(id);
ALTER TABLE crm.appointments ADD CONSTRAINT appointments_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE crm.appointments TO barista_app;

-- ── crm.customers ──────────────────────────────────────────────────────────
CREATE TABLE crm.customers (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    name text NOT NULL,
    phone text,
    owner_id uuid,
    team_id uuid,
    note text DEFAULT ''::text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    party_id uuid NOT NULL,
    CONSTRAINT customers_name_check CHECK ((btrim(name) <> ''::text)),
    CONSTRAINT customers_phone_check CHECK ((phone ~ '^\+[1-9][0-9]{7,14}$'::text))
);

ALTER TABLE crm.customers FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE crm.customers IS 'resource=crm';
ALTER TABLE crm.customers ADD CONSTRAINT customers_pkey PRIMARY KEY (id);
ALTER TABLE crm.customers ADD CONSTRAINT customers_tenant_id_id_key UNIQUE (tenant_id, id);
ALTER TABLE crm.customers ADD CONSTRAINT customers_tenant_id_phone_key UNIQUE (tenant_id, phone);
ALTER TABLE crm.customers ADD CONSTRAINT customers_tenant_party_key UNIQUE (tenant_id, party_id);
ALTER TABLE crm.customers ENABLE ROW LEVEL SECURITY;
CREATE TRIGGER customer_has_party BEFORE INSERT ON crm.customers FOR EACH ROW EXECUTE FUNCTION parties.ensure_for_customer();
ALTER TABLE crm.customers ADD CONSTRAINT customers_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES core.users(id);
ALTER TABLE crm.customers ADD CONSTRAINT customers_team_id_fkey FOREIGN KEY (tenant_id, team_id) REFERENCES core.teams(tenant_id, id);
ALTER TABLE crm.customers ADD CONSTRAINT customers_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE crm.customers TO barista_app;

-- ── crm.leads ──────────────────────────────────────────────────────────────
CREATE TABLE crm.leads (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    customer_id uuid NOT NULL,
    offering_id uuid,
    offering_code text DEFAULT ''::text NOT NULL,
    stage text DEFAULT 'lead'::text NOT NULL,
    source text DEFAULT 'self'::text NOT NULL,
    campaign_id uuid,
    interest jsonb DEFAULT '{}'::jsonb NOT NULL,
    owner_id uuid,
    team_id uuid,
    next_follow_up date,
    last_activity_at timestamp with time zone,
    lost_reason text DEFAULT ''::text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    captured_at timestamp with time zone,
    pipeline_stage text,
    loaded_at timestamp with time zone,
    ad_id uuid,
    extra jsonb DEFAULT '{}'::jsonb NOT NULL,
    lost_reason_key text,
    CONSTRAINT leads_source_check CHECK ((source = ANY (ARRAY['ads'::text, 'telesales'::text, 'self'::text, 'referral'::text, 'event'::text, 'import'::text]))),
    CONSTRAINT leads_stage_check CHECK ((stage = ANY (ARRAY['lead'::text, 'prospect'::text, 'deal'::text, 'lost'::text])))
);

ALTER TABLE crm.leads FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE crm.leads IS 'resource=crm';
COMMENT ON COLUMN crm.leads.loaded_at IS 'Lead tạo trong một lần nạp lịch sử từ hệ khác (0185) — tham chiếu: không hẹn gọi lại lúc tạo, vòng quét không tự chuyển khi người phụ trách đã nghỉ. NULL = lead tạo ở Barista';
COMMENT ON COLUMN crm.leads.ad_id IS 'Mẫu quảng cáo đưa khách tới (mkt.ads.id, 0210) — trống = không biết mẫu';
COMMENT ON COLUMN crm.leads.lost_reason_key IS 'Lý do (danh mục crm.lost_reasons) của lần mất GẦN NHẤT — giữ khi lead mở lại; lead đang mất hay không xem ở stage (ADR 0246)';
ALTER TABLE crm.leads ADD CONSTRAINT leads_pkey PRIMARY KEY (id);
ALTER TABLE crm.leads ADD CONSTRAINT leads_tenant_id_id_key UNIQUE (tenant_id, id);
CREATE INDEX idx_leads_ad ON crm.leads USING btree (ad_id) WHERE (ad_id IS NOT NULL);
CREATE INDEX idx_leads_campaign ON crm.leads USING btree (campaign_id) WHERE (campaign_id IS NOT NULL);
CREATE INDEX idx_leads_created_at ON crm.leads USING btree (tenant_id, created_at);
CREATE INDEX idx_leads_owner ON crm.leads USING btree (tenant_id, owner_id, stage);
CREATE UNIQUE INDEX uq_leads_customer_offering ON crm.leads USING btree (tenant_id, customer_id, COALESCE((offering_id)::text, offering_code));
ALTER TABLE crm.leads ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON crm.leads USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('crm'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me)))
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('crm'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me)))
    ELSE false
END));
CREATE TRIGGER t_pipeline_follows_phase BEFORE INSERT OR UPDATE OF stage, pipeline_stage ON crm.leads FOR EACH ROW EXECUTE FUNCTION crm.pipeline_follows_phase();
ALTER TABLE crm.leads ADD CONSTRAINT leads_customer_id_fkey FOREIGN KEY (tenant_id, customer_id) REFERENCES crm.customers(tenant_id, id) ON DELETE CASCADE;
ALTER TABLE crm.leads ADD CONSTRAINT leads_lost_reason_key_fkey FOREIGN KEY (tenant_id, lost_reason_key) REFERENCES crm.lost_reasons(tenant_id, key);
ALTER TABLE crm.leads ADD CONSTRAINT leads_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES core.users(id);
ALTER TABLE crm.leads ADD CONSTRAINT leads_pipeline_stage_fkey FOREIGN KEY (tenant_id, pipeline_stage, stage) REFERENCES crm.stages(tenant_id, key, phase);
ALTER TABLE crm.leads ADD CONSTRAINT leads_team_id_fkey FOREIGN KEY (tenant_id, team_id) REFERENCES core.teams(tenant_id, id);
ALTER TABLE crm.leads ADD CONSTRAINT leads_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE crm.leads TO barista_app;

-- ── crm.stage_events ───────────────────────────────────────────────────────
CREATE TABLE crm.stage_events (
    id bigint NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    lead_id uuid NOT NULL,
    kind text NOT NULL,
    from_stage text,
    to_stage text,
    at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    by_user uuid,
    reason text DEFAULT ''::text NOT NULL,
    data jsonb DEFAULT '{}'::jsonb NOT NULL,
    CONSTRAINT stage_events_kind_check CHECK ((kind = ANY (ARRAY['created'::text, 'stage'::text, 'assigned'::text, 'pipeline'::text])))
);

ALTER TABLE crm.stage_events FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE crm.stage_events IS 'parent=crm.leads';
CREATE SEQUENCE crm.stage_events_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE crm.stage_events_id_seq OWNED BY crm.stage_events.id;
ALTER TABLE crm.stage_events ALTER COLUMN id SET DEFAULT nextval('crm.stage_events_id_seq'::regclass);
ALTER TABLE crm.stage_events ADD CONSTRAINT stage_events_pkey PRIMARY KEY (id);
CREATE INDEX idx_stage_events_lead ON crm.stage_events USING btree (lead_id, at);
ALTER TABLE crm.stage_events ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON crm.stage_events USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM crm.leads p
  WHERE (p.id = stage_events.lead_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM crm.leads p
  WHERE (p.id = stage_events.lead_id)))));
ALTER TABLE crm.stage_events ADD CONSTRAINT stage_events_by_user_fkey FOREIGN KEY (by_user) REFERENCES core.users(id);
ALTER TABLE crm.stage_events ADD CONSTRAINT stage_events_lead_id_fkey FOREIGN KEY (tenant_id, lead_id) REFERENCES crm.leads(tenant_id, id) ON DELETE CASCADE;
ALTER TABLE crm.stage_events ADD CONSTRAINT stage_events_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE crm.stage_events TO barista_app;
GRANT USAGE ON SEQUENCE crm.stage_events_id_seq TO barista_app;

-- ── Khoá ngoại / chính sách / trigger nhắc bảng tạo phía sau trong file ──────
CREATE POLICY p_scope ON crm.activities USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM crm.leads p
  WHERE (p.id = activities.lead_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM crm.leads p
  WHERE (p.id = activities.lead_id)))));
ALTER TABLE crm.activities ADD CONSTRAINT activities_lead_id_fkey FOREIGN KEY (tenant_id, lead_id) REFERENCES crm.leads(tenant_id, id) ON DELETE CASCADE;
CREATE POLICY p_scope ON crm.appointments USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM crm.leads p
  WHERE (p.id = appointments.lead_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM crm.leads p
  WHERE (p.id = appointments.lead_id)))));
ALTER TABLE crm.appointments ADD CONSTRAINT appointments_lead_id_fkey FOREIGN KEY (tenant_id, lead_id) REFERENCES crm.leads(tenant_id, id) ON DELETE CASCADE;
CREATE POLICY p_scope ON crm.customers USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (
CASE ( SELECT core.scope('crm'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me)))
    ELSE false
END OR (EXISTS ( SELECT 1
   FROM crm.leads l
  WHERE (l.customer_id = customers.id)))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (
CASE ( SELECT core.scope('crm'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me)))
    ELSE false
END OR (EXISTS ( SELECT 1
   FROM crm.leads l
  WHERE (l.customer_id = customers.id))))));

-- ── Phần gói này đặt ở schema của gói khác ───────────────────────────────────

-- ── Dòng hệ thống ────────────────────────────────────────────────────────────
INSERT INTO core.subject_kinds (kind, visible_fn, pack) VALUES ('crm.lead', 'crm.subject_visible_lead', 'crm');
