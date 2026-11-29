-- module: leadflow, crm — lý do: ba chính sách đọc / thêm của crm.leads gọi hàm leadflow.invited_leads / members_only / my_offerings (người được mời, dự án giới hạn thành viên) nên phải tạo SAU schema leadflow
-- BẢN GỐC (ADR 0269 mục C): trạng thái schema của module sau toàn bộ chuỗi migration trước đó — sinh từ DB đã migrate, đã so khớp
-- với chuỗi cũ (scripts/schema_compare.py). Lịch sử + lý do từng thay đổi: docs/migrations-history.md. Thay đổi mới = file NNN_*.sql mới.
SET LOCAL check_function_bodies = off;

CREATE SCHEMA leadflow;
GRANT USAGE ON SCHEMA leadflow TO barista_app;

-- ── Hàm ──────────────────────────────────────────────────────────────────────

CREATE FUNCTION leadflow.invited_leads() RETURNS uuid[]
    LANGUAGE sql STABLE
    AS $$ SELECT coalesce(array_agg(i.lead_id), '{}'::uuid[]) FROM leadflow.invites i
          WHERE i.tenant_id = core.tenant() AND i.user_id = core.me() AND i.status = 'open' AND i.until > now() $$;
COMMENT ON FUNCTION leadflow.invited_leads() IS 'Hợp đồng DB của leadflow (ADR 0264): mã lead người xem đang được mời nhận — chính sách đọc riêng của crm.leads';

CREATE FUNCTION leadflow.members_only() RETURNS boolean
    LANGUAGE sql STABLE
    AS $$ SELECT core.scope('leadflow') = 'own' AND core.setting_on('leadflow.members_only', false) $$;
COMMENT ON FUNCTION leadflow.members_only() IS 'Hợp đồng DB của leadflow (0152): người xem đang bị giới hạn theo thành viên offering không — gói khác dùng trong chính sách hạn chế';

CREATE FUNCTION leadflow.my_offerings() RETURNS text[]
    LANGUAGE sql STABLE
    AS $$ SELECT coalesce(array_agg(m.offering_code), '{}'::text[]) FROM leadflow.members m
          WHERE m.tenant_id = core.tenant() AND m.user_id = core.me() AND m.active $$;
COMMENT ON FUNCTION leadflow.my_offerings() IS 'Hợp đồng DB của leadflow (0152): mã offering người xem là thành viên';

-- ── leadflow.external_refs ─────────────────────────────────────────────────
CREATE TABLE leadflow.external_refs (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    provider text NOT NULL,
    ref text NOT NULL,
    lead_id uuid NOT NULL,
    at timestamp with time zone DEFAULT now() NOT NULL,
    party_id uuid,
    CONSTRAINT external_refs_provider_check CHECK ((btrim(provider) <> ''::text)),
    CONSTRAINT external_refs_ref_check CHECK ((btrim(ref) <> ''::text))
);

ALTER TABLE leadflow.external_refs FORCE ROW LEVEL SECURITY;
COMMENT ON COLUMN leadflow.external_refs.party_id IS 'Người (danh bạ) của lead lúc nạp — trả lại cho bên gửi khi gửi lặp (0140)';
ALTER TABLE leadflow.external_refs ADD CONSTRAINT external_refs_pkey PRIMARY KEY (tenant_id, provider, ref);
ALTER TABLE leadflow.external_refs ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON leadflow.external_refs AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON leadflow.external_refs USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE leadflow.external_refs ADD CONSTRAINT external_refs_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE leadflow.external_refs TO barista_app;

-- ── leadflow.history ───────────────────────────────────────────────────────
CREATE TABLE leadflow.history (
    id bigint NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    lead_id uuid NOT NULL,
    kind text NOT NULL,
    user_id uuid,
    user_ref text DEFAULT ''::text NOT NULL,
    at timestamp with time zone NOT NULL,
    until timestamp with time zone,
    started text DEFAULT ''::text NOT NULL,
    ended text DEFAULT ''::text NOT NULL,
    source text DEFAULT 'import'::text NOT NULL,
    origin text NOT NULL,
    ext_ref text NOT NULL,
    import_ref text DEFAULT ''::text NOT NULL,
    data jsonb DEFAULT '{}'::jsonb NOT NULL,
    imported_by uuid,
    imported_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT history_check CHECK (((until IS NULL) OR (until >= at))),
    CONSTRAINT history_check1 CHECK (((kind = 'held'::text) OR ((until IS NULL) AND (started = ''::text) AND (ended = ''::text)))),
    CONSTRAINT history_ended_check CHECK ((ended = ANY (ARRAY[''::text, 'recalled'::text, 'handed_over'::text, 'ended'::text]))),
    CONSTRAINT history_ext_ref_check CHECK ((btrim(ext_ref) <> ''::text)),
    CONSTRAINT history_kind_check CHECK ((kind = ANY (ARRAY['held'::text, 'recalled'::text, 'assigned'::text, 'handed_over'::text, 'queued'::text, 'first_call_met'::text, 'first_call_breached'::text, 'followup_breached'::text]))),
    CONSTRAINT history_origin_check CHECK ((origin ~ '^[a-z][a-z0-9_]{1,39}$'::text)),
    CONSTRAINT history_source_check CHECK ((source = 'import'::text)),
    CONSTRAINT history_started_check CHECK ((started = ANY (ARRAY[''::text, 'rule'::text, 'designated'::text, 'manual'::text, 'retry'::text])))
);

ALTER TABLE leadflow.history FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE leadflow.history IS 'parent=crm.leads';
COMMENT ON COLUMN leadflow.history.kind IS 'held = một khoảng giữ lead (at → until); còn lại là sự kiện lẻ không gắn được vào khoảng giữ nào (0168)';
ALTER TABLE leadflow.history ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME leadflow.history_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);
ALTER TABLE leadflow.history ADD CONSTRAINT history_pkey PRIMARY KEY (id);
ALTER TABLE leadflow.history ADD CONSTRAINT history_tenant_id_origin_ext_ref_key UNIQUE (tenant_id, origin, ext_ref);
CREATE INDEX idx_history_lead ON leadflow.history USING btree (lead_id, at);
CREATE INDEX idx_history_user ON leadflow.history USING btree (tenant_id, user_id, at DESC) WHERE (user_id IS NOT NULL);
ALTER TABLE leadflow.history ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON leadflow.history USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM crm.leads p
  WHERE (p.id = history.lead_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM crm.leads p
  WHERE (p.id = history.lead_id)))));
ALTER TABLE leadflow.history ADD CONSTRAINT history_imported_by_fkey FOREIGN KEY (imported_by) REFERENCES core.users(id);
ALTER TABLE leadflow.history ADD CONSTRAINT history_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE leadflow.history ADD CONSTRAINT history_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id);
GRANT SELECT,INSERT ON TABLE leadflow.history TO barista_app;

-- ── leadflow.invites ───────────────────────────────────────────────────────
CREATE TABLE leadflow.invites (
    id bigint NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    lead_id uuid NOT NULL,
    user_id uuid NOT NULL,
    step_seq smallint NOT NULL,
    round smallint DEFAULT 1 NOT NULL,
    at timestamp with time zone DEFAULT now() NOT NULL,
    until timestamp with time zone NOT NULL,
    status text DEFAULT 'open'::text NOT NULL,
    closed_at timestamp with time zone,
    CONSTRAINT invites_status_check CHECK ((status = ANY (ARRAY['open'::text, 'claimed'::text, 'closed'::text, 'expired'::text])))
);

ALTER TABLE leadflow.invites FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE leadflow.invites IS 'Lời mời nhận lead (ADR 0264): chưa phải người giữ; người đầu tiên bấm nhận thành người giữ, lời mời còn lại đóng';
ALTER TABLE leadflow.invites ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME leadflow.invites_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);
ALTER TABLE leadflow.invites ADD CONSTRAINT invites_pkey PRIMARY KEY (id);
CREATE INDEX idx_invites_lead ON leadflow.invites USING btree (lead_id, status);
CREATE INDEX idx_invites_open ON leadflow.invites USING btree (tenant_id, user_id) WHERE (status = 'open'::text);
ALTER TABLE leadflow.invites ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON leadflow.invites AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_own_invites ON leadflow.invites AS RESTRICTIVE USING (((user_id = ( SELECT core.me() AS me)) OR (( SELECT core.scope('leadflow'::text) AS scope) = ANY (ARRAY['team'::text, 'all'::text])))) WITH CHECK (((user_id = ( SELECT core.me() AS me)) OR (( SELECT core.scope('leadflow'::text) AS scope) = ANY (ARRAY['team'::text, 'all'::text]))));
CREATE POLICY p_tenant ON leadflow.invites USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE leadflow.invites ADD CONSTRAINT invites_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE leadflow.invites ADD CONSTRAINT invites_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id);
GRANT SELECT,INSERT ON TABLE leadflow.invites TO barista_app;
GRANT UPDATE(status) ON TABLE leadflow.invites TO barista_app;
GRANT UPDATE(closed_at) ON TABLE leadflow.invites TO barista_app;

-- ── leadflow.lead_state ────────────────────────────────────────────────────
CREATE TABLE leadflow.lead_state (
    lead_id uuid NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    offering_code text DEFAULT ''::text NOT NULL,
    status text NOT NULL,
    holder_id uuid,
    holders uuid[] DEFAULT '{}'::uuid[] NOT NULL,
    rule_id uuid,
    rule jsonb DEFAULT '{}'::jsonb NOT NULL,
    assigned_at timestamp with time zone,
    first_call_due timestamp with time zone,
    first_call_at timestamp with time zone,
    first_call_ok boolean,
    recalls integer DEFAULT 0 NOT NULL,
    followup_due timestamp with time zone,
    followup_flagged timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    source text DEFAULT ''::text NOT NULL,
    queue_reason text DEFAULT ''::text NOT NULL,
    accept_due timestamp with time zone,
    accepted_at timestamp with time zone,
    remind_at timestamp with time zone,
    reminded_at timestamp with time zone,
    breached_at timestamp with time zone,
    recall_at timestamp with time zone,
    followup_reminded timestamp with time zone,
    duty boolean DEFAULT false NOT NULL,
    qualified_by uuid,
    returns integer DEFAULT 0 NOT NULL,
    returned_at timestamp with time zone,
    queued_at timestamp with time zone,
    queue_team_id uuid,
    queue_escalated_at timestamp with time zone,
    queue_escalations integer DEFAULT 0 NOT NULL,
    checked_at timestamp with time zone,
    via_team_id uuid,
    via_members boolean DEFAULT false NOT NULL,
    imported_at timestamp with time zone,
    plan_code text DEFAULT ''::text NOT NULL,
    step_seq smallint,
    step_since timestamp with time zone,
    hold_until timestamp with time zone,
    CONSTRAINT lead_state_status_check CHECK ((status = ANY (ARRAY['offered'::text, 'waiting'::text, 'queued'::text, 'contacted'::text, 'closed'::text])))
);

ALTER TABLE leadflow.lead_state FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE leadflow.lead_state IS 'parent=crm.leads';
COMMENT ON COLUMN leadflow.lead_state.imported_at IS 'Lead ĐỖ: trạng thái chia nạp từ hệ khác / ghi trong lần nạp lịch sử (0168, 0185) — tham chiếu, vòng quét bỏ qua. NULL = Barista tự chia (lead sống)';
COMMENT ON COLUMN leadflow.lead_state.hold_until IS 'Hết hạn giữ của bậc hiện tại (ADR 0264) — vòng quét đẩy sang bậc kế. NULL = luật không có bậc / bậc không hạn';
ALTER TABLE leadflow.lead_state ADD CONSTRAINT lead_state_pkey PRIMARY KEY (lead_id);
CREATE INDEX idx_lead_state_hold ON leadflow.lead_state USING btree (tenant_id, hold_until) WHERE ((hold_until IS NOT NULL) AND (imported_at IS NULL));
CREATE INDEX idx_lead_state_holder ON leadflow.lead_state USING btree (tenant_id, holder_id) WHERE (holder_id IS NOT NULL);
CREATE INDEX idx_lead_state_live ON leadflow.lead_state USING btree (tenant_id, checked_at NULLS FIRST, assigned_at) WHERE ((imported_at IS NULL) AND (status = ANY (ARRAY['offered'::text, 'waiting'::text, 'contacted'::text, 'queued'::text])));
CREATE INDEX idx_lead_state_open ON leadflow.lead_state USING btree (tenant_id, status, first_call_due) WHERE (status = ANY (ARRAY['offered'::text, 'waiting'::text, 'queued'::text, 'contacted'::text]));
CREATE INDEX idx_lead_state_sweep ON leadflow.lead_state USING btree (tenant_id, checked_at NULLS FIRST) WHERE (status = ANY (ARRAY['offered'::text, 'waiting'::text, 'queued'::text, 'contacted'::text]));
ALTER TABLE leadflow.lead_state ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON leadflow.lead_state USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM crm.leads p
  WHERE (p.id = lead_state.lead_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM crm.leads p
  WHERE (p.id = lead_state.lead_id)))));
ALTER TABLE leadflow.lead_state ADD CONSTRAINT lead_state_qualified_by_fkey FOREIGN KEY (qualified_by) REFERENCES core.users(id);
ALTER TABLE leadflow.lead_state ADD CONSTRAINT lead_state_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE leadflow.lead_state TO barista_app;

-- ── leadflow.members ───────────────────────────────────────────────────────
CREATE TABLE leadflow.members (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    offering_code text NOT NULL,
    user_id uuid NOT NULL,
    tier smallint DEFAULT 1 NOT NULL,
    weight smallint DEFAULT 1 NOT NULL,
    active boolean DEFAULT true NOT NULL,
    note text DEFAULT ''::text NOT NULL,
    updated_by uuid,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    plan_code text DEFAULT ''::text NOT NULL,
    step smallint,
    team_id uuid,
    CONSTRAINT members_offering_code_check CHECK ((btrim(offering_code) <> ''::text)),
    CONSTRAINT members_plan_code_check CHECK ((plan_code ~ '^[A-Z0-9_-]{0,40}$'::text)),
    CONSTRAINT members_step_check CHECK (((step >= 1) AND (step <= 9))),
    CONSTRAINT members_tier_check CHECK (((tier >= 1) AND (tier <= 9))),
    CONSTRAINT members_weight_check CHECK (((weight >= 1) AND (weight <= 100)))
);

ALTER TABLE leadflow.members FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE leadflow.members IS 'Ai nhận lead / bán thứ gì (offering — dự án, khoá học…) (0152): hạng + trọng số — luật chia "theo thành viên" và công tắc chỉ thành viên đọc bảng này';
COMMENT ON COLUMN leadflow.members.step IS 'Bậc thành viên nhận lead (ADR 0264) — NULL = mọi bậc. Chỉ áp cho luật có bậc chọn người nhận "Thành viên"';
COMMENT ON COLUMN leadflow.members.team_id IS 'Chi nhánh / đội của thành viên trong [[offering|l]] này (ADR 0264) — dữ liệu hiện trên danh sách thành viên';
ALTER TABLE leadflow.members ADD CONSTRAINT members_pkey PRIMARY KEY (tenant_id, offering_code, plan_code, user_id);
CREATE INDEX idx_members_user ON leadflow.members USING btree (tenant_id, user_id) WHERE active;
ALTER TABLE leadflow.members ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON leadflow.members AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON leadflow.members USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE leadflow.members ADD CONSTRAINT members_team_id_fkey FOREIGN KEY (tenant_id, team_id) REFERENCES core.teams(tenant_id, id) ON DELETE SET NULL (team_id);
ALTER TABLE leadflow.members ADD CONSTRAINT members_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE leadflow.members ADD CONSTRAINT members_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES core.users(id);
ALTER TABLE leadflow.members ADD CONSTRAINT members_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id);
GRANT SELECT,INSERT,UPDATE ON TABLE leadflow.members TO barista_app;

-- ── leadflow.receivers ─────────────────────────────────────────────────────
CREATE TABLE leadflow.receivers (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    user_id uuid NOT NULL,
    paused_until timestamp with time zone,
    note text DEFAULT ''::text NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);

ALTER TABLE leadflow.receivers FORCE ROW LEVEL SECURITY;
ALTER TABLE leadflow.receivers ADD CONSTRAINT receivers_pkey PRIMARY KEY (tenant_id, user_id);
ALTER TABLE leadflow.receivers ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON leadflow.receivers AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON leadflow.receivers USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE leadflow.receivers ADD CONSTRAINT receivers_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE leadflow.receivers TO barista_app;

-- ── leadflow.rules ─────────────────────────────────────────────────────────
CREATE TABLE leadflow.rules (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    name text NOT NULL,
    offering_code text DEFAULT ''::text NOT NULL,
    effective_from date NOT NULL,
    team_id uuid,
    roles text[] DEFAULT ARRAY['sale'::text] NOT NULL,
    strategy text DEFAULT 'rotate'::text NOT NULL,
    cap_uncalled integer DEFAULT 0 NOT NULL,
    first_call_min integer DEFAULT 15 NOT NULL,
    followup_hours integer DEFAULT 48 NOT NULL,
    max_recalls integer DEFAULT 2 NOT NULL,
    work_days smallint[] DEFAULT ARRAY[(1)::smallint, (2)::smallint, (3)::smallint, (4)::smallint, (5)::smallint, (6)::smallint] NOT NULL,
    work_open_min integer DEFAULT 510 NOT NULL,
    work_close_min integer DEFAULT 1080 NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    source text DEFAULT ''::text NOT NULL,
    mode text DEFAULT 'auto'::text NOT NULL,
    coord_team_id uuid,
    calendar text DEFAULT ''::text NOT NULL,
    contact_proof text[] DEFAULT ARRAY['any'::text] NOT NULL,
    min_talk_s integer DEFAULT 0 NOT NULL,
    remind_before_min integer DEFAULT 0 NOT NULL,
    escalate boolean DEFAULT false NOT NULL,
    grace_min integer DEFAULT 0 NOT NULL,
    off_hours text DEFAULT 'defer'::text NOT NULL,
    duty_team_id uuid,
    duty_days smallint[] DEFAULT ARRAY[(1)::smallint, (2)::smallint, (3)::smallint, (4)::smallint, (5)::smallint, (6)::smallint, (7)::smallint] NOT NULL,
    duty_open_min integer DEFAULT 1080 NOT NULL,
    duty_close_min integer DEFAULT 1320 NOT NULL,
    accept_min integer DEFAULT 0 NOT NULL,
    receivers text DEFAULT 'team'::text NOT NULL,
    reopen_lost boolean DEFAULT true NOT NULL,
    queue_escalate_min integer DEFAULT 240 NOT NULL,
    plan_code text DEFAULT ''::text NOT NULL,
    hide_contact boolean DEFAULT false NOT NULL,
    release_free boolean DEFAULT false NOT NULL,
    max_open integer DEFAULT 0 NOT NULL,
    CONSTRAINT rules_accept_min_check CHECK (((accept_min >= 0) AND (accept_min <= 240))),
    CONSTRAINT rules_cap_uncalled_check CHECK ((cap_uncalled >= 0)),
    CONSTRAINT rules_check CHECK ((work_open_min < work_close_min)),
    CONSTRAINT rules_contact_proof_check CHECK (((cardinality(contact_proof) > 0) AND (contact_proof <@ ARRAY['any'::text, 'call'::text, 'connected'::text, 'meeting'::text, 'message'::text, 'pbx'::text]))),
    CONSTRAINT rules_coord_team CHECK (((mode = 'auto'::text) OR (coord_team_id IS NOT NULL))),
    CONSTRAINT rules_duty_hours_check CHECK (((duty_open_min BETWEEN 0 AND 1439) AND ((duty_close_min >= 1) AND (duty_close_min <= 1440)) AND (duty_open_min < duty_close_min) AND (cardinality(duty_days) > 0))),
    CONSTRAINT rules_first_call_min_check CHECK (((first_call_min >= 1) AND (first_call_min <= 10080))),
    CONSTRAINT rules_followup_hours_check CHECK (((followup_hours >= 1) AND (followup_hours <= 2160))),
    CONSTRAINT rules_grace_min_check CHECK (((grace_min >= 0) AND (grace_min <= 1440))),
    CONSTRAINT rules_max_open_check CHECK (((max_open >= 0) AND (max_open <= 500))),
    CONSTRAINT rules_max_recalls_check CHECK (((max_recalls >= 0) AND (max_recalls <= 10))),
    CONSTRAINT rules_min_talk_s_check CHECK (((min_talk_s >= 0) AND (min_talk_s <= 3600))),
    CONSTRAINT rules_mode_check CHECK ((mode = ANY (ARRAY['auto'::text, 'coordinator'::text]))),
    CONSTRAINT rules_name_check CHECK ((btrim(name) <> ''::text)),
    CONSTRAINT rules_off_hours_check CHECK (((off_hours = ANY (ARRAY['defer'::text, 'duty'::text])) AND ((off_hours = 'defer'::text) OR (duty_team_id IS NOT NULL)))),
    CONSTRAINT rules_plan_code_check CHECK ((plan_code ~ '^[A-Z0-9_-]{0,40}$'::text)),
    CONSTRAINT rules_queue_escalate_min_check CHECK (((queue_escalate_min >= 1) AND (queue_escalate_min <= 10080))),
    CONSTRAINT rules_receivers_check CHECK ((receivers = ANY (ARRAY['team'::text, 'members'::text]))),
    CONSTRAINT rules_remind_before_min_check CHECK (((remind_before_min >= 0) AND (remind_before_min <= 1440))),
    CONSTRAINT rules_roles_check CHECK ((cardinality(roles) > 0)),
    CONSTRAINT rules_source_check CHECK ((source = ANY (ARRAY[''::text, 'ads'::text, 'telesales'::text, 'self'::text, 'referral'::text, 'event'::text, 'import'::text]))),
    CONSTRAINT rules_strategy_check CHECK ((strategy = ANY (ARRAY['rotate'::text, 'least_loaded'::text]))),
    CONSTRAINT rules_work_close_min_check CHECK (((work_close_min >= 1) AND (work_close_min <= 1440))),
    CONSTRAINT rules_work_open_min_check CHECK (((work_open_min >= 0) AND (work_open_min <= 1439)))
);

ALTER TABLE leadflow.rules FORCE ROW LEVEL SECURITY;
COMMENT ON COLUMN leadflow.rules.contact_proof IS 'Thế nào là ĐÃ LIÊN HỆ (0152): any · call · connected · meeting · message · pbx (cuộc gọi tổng đài nghe máy ≥ min_talk_s)';
COMMENT ON COLUMN leadflow.rules.queue_escalate_min IS 'Lead nằm hàng chờ (kể cả hết số lần thu hồi) quá ngần này phút làm việc ⇒ báo trưởng đội sở hữu hàng chờ, lặp lại mỗi chừng ấy phút (0153) — không có giá trị "tắt"';
COMMENT ON COLUMN leadflow.rules.max_open IS 'Trần lead ĐANG GIỮ chưa chốt mỗi người (ADR 0264) — 0 = không trần. Khác cap_uncalled (chỉ đếm lead chưa gọi)';
ALTER TABLE leadflow.rules ADD CONSTRAINT rules_pkey PRIMARY KEY (id);
ALTER TABLE leadflow.rules ADD CONSTRAINT rules_scope_day UNIQUE (tenant_id, offering_code, source, plan_code, effective_from);
ALTER TABLE leadflow.rules ADD CONSTRAINT rules_tenant_id_id_key UNIQUE (tenant_id, id);
ALTER TABLE leadflow.rules ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON leadflow.rules AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON leadflow.rules USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE leadflow.rules ADD CONSTRAINT rules_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE leadflow.rules TO barista_app;

-- ── leadflow.sla_events ────────────────────────────────────────────────────
CREATE TABLE leadflow.sla_events (
    id bigint NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    lead_id uuid NOT NULL,
    kind text NOT NULL,
    user_id uuid,
    at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    data jsonb DEFAULT '{}'::jsonb NOT NULL,
    CONSTRAINT sla_events_kind_check CHECK ((kind = ANY (ARRAY['assigned'::text, 'queued'::text, 'first_call_met'::text, 'first_call_breached'::text, 'recalled'::text, 'followup_breached'::text, 'reminded'::text, 'escalated'::text, 'accepted'::text, 'accept_missed'::text, 'returned'::text, 'reopened'::text, 'handed_over'::text, 'stepped'::text, 'invited'::text, 'claimed'::text, 'released'::text])))
);

ALTER TABLE leadflow.sla_events FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE leadflow.sla_events IS 'parent=crm.leads';
CREATE SEQUENCE leadflow.sla_events_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE leadflow.sla_events_id_seq OWNED BY leadflow.sla_events.id;
ALTER TABLE leadflow.sla_events ALTER COLUMN id SET DEFAULT nextval('leadflow.sla_events_id_seq'::regclass);
ALTER TABLE leadflow.sla_events ADD CONSTRAINT sla_events_pkey PRIMARY KEY (id);
CREATE INDEX idx_sla_events_kind ON leadflow.sla_events USING btree (tenant_id, kind, at DESC);
CREATE INDEX idx_sla_events_lead ON leadflow.sla_events USING btree (lead_id, at);
CREATE INDEX idx_sla_events_user ON leadflow.sla_events USING btree (tenant_id, user_id, at DESC) WHERE (user_id IS NOT NULL);
ALTER TABLE leadflow.sla_events ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON leadflow.sla_events USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM crm.leads p
  WHERE (p.id = sla_events.lead_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM crm.leads p
  WHERE (p.id = sla_events.lead_id)))));
ALTER TABLE leadflow.sla_events ADD CONSTRAINT sla_events_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE leadflow.sla_events TO barista_app;
GRANT USAGE ON SEQUENCE leadflow.sla_events_id_seq TO barista_app;

-- ── leadflow.steps ─────────────────────────────────────────────────────────
CREATE TABLE leadflow.steps (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    rule_id uuid NOT NULL,
    seq smallint NOT NULL,
    label text NOT NULL,
    after_days smallint DEFAULT 0 NOT NULL,
    day_kind text DEFAULT 'working'::text NOT NULL,
    include_contacted boolean DEFAULT true NOT NULL,
    invite_n smallint DEFAULT 1 NOT NULL,
    invite_min integer DEFAULT 30 NOT NULL,
    updated_by uuid,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT steps_after_days_check CHECK (((after_days >= 0) AND (after_days <= 365))),
    CONSTRAINT steps_day_kind_check CHECK ((day_kind = ANY (ARRAY['working'::text, 'calendar'::text]))),
    CONSTRAINT steps_invite_min_check CHECK (((invite_min >= 1) AND (invite_min <= 1440))),
    CONSTRAINT steps_invite_n_check CHECK (((invite_n >= 1) AND (invite_n <= 3))),
    CONSTRAINT steps_label_check CHECK ((btrim(label) <> ''::text)),
    CONSTRAINT steps_seq_check CHECK (((seq >= 1) AND (seq <= 9)))
);

ALTER TABLE leadflow.steps FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE leadflow.steps IS 'Bậc của luật chia (ADR 0264): lead ở bậc quá after_days (0 = không hạn) chưa chốt ⇒ sang bậc kế, không lùi. invite_n > 1 ⇒ mời nhiều người, ai nhận trước giữ';
ALTER TABLE leadflow.steps ADD CONSTRAINT steps_pkey PRIMARY KEY (tenant_id, rule_id, seq);
ALTER TABLE leadflow.steps ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON leadflow.steps AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON leadflow.steps USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE leadflow.steps ADD CONSTRAINT steps_rule_id_fkey FOREIGN KEY (tenant_id, rule_id) REFERENCES leadflow.rules(tenant_id, id) ON DELETE CASCADE;
ALTER TABLE leadflow.steps ADD CONSTRAINT steps_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE leadflow.steps ADD CONSTRAINT steps_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES core.users(id);
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE leadflow.steps TO barista_app;

-- ── Phần của module đứng trước phải chờ bảng / hàm của module này ────────────
CREATE POLICY p_invited_read ON crm.leads FOR SELECT USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (id = ANY (( SELECT leadflow.invited_leads() AS invited_leads)::uuid[]))));
CREATE POLICY p_members_only_new ON crm.leads AS RESTRICTIVE FOR INSERT WITH CHECK (((NOT ( SELECT leadflow.members_only() AS members_only)) OR (offering_code = ''::text) OR (offering_code = ANY (( SELECT leadflow.my_offerings() AS my_offerings)::text[]))));
CREATE POLICY p_members_only_read ON crm.leads AS RESTRICTIVE FOR SELECT USING (((NOT ( SELECT leadflow.members_only() AS members_only)) OR (owner_id = ( SELECT core.me() AS me)) OR (offering_code = ''::text) OR (offering_code = ANY (( SELECT leadflow.my_offerings() AS my_offerings)::text[]))));
