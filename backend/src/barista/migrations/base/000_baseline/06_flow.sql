-- module: flow
-- BẢN GỐC (ADR 0269 mục C): trạng thái schema của module sau toàn bộ chuỗi migration trước đó — sinh từ DB đã migrate, đã so khớp
-- với chuỗi cũ (scripts/schema_compare.py). Lịch sử + lý do từng thay đổi: docs/migrations-history.md. Thay đổi mới = file NNN_*.sql mới.
SET LOCAL check_function_bodies = off;

CREATE SCHEMA flow;
GRANT USAGE ON SCHEMA flow TO barista_app;

-- ── Hàm ──────────────────────────────────────────────────────────────────────

CREATE FUNCTION flow.case_on(cid uuid) RETURNS boolean
    LANGUAGE sql STABLE SECURITY DEFINER
    SET search_path TO 'pg_catalog', 'public'
    AS $$ SELECT core.subject_on((SELECT c.subject_kind FROM flow.cases c WHERE c.id = cid)) $$;

CREATE FUNCTION flow.cases_all_on() RETURNS boolean
    LANGUAGE sql STABLE SECURITY DEFINER
    SET search_path TO 'pg_catalog', 'public'
    AS $$ SELECT NOT EXISTS (SELECT 1 FROM core.subject_kinds s
                             WHERE NOT core.subject_on(s.kind)
                               AND EXISTS (SELECT 1 FROM flow.cases c WHERE c.tenant_id = core.tenant() AND c.subject_kind = s.kind)) $$;
REVOKE ALL ON FUNCTION flow.cases_all_on() FROM PUBLIC;
GRANT ALL ON FUNCTION flow.cases_all_on() TO barista_app;

CREATE FUNCTION flow.subject_visible_case(id uuid) RETURNS boolean
    LANGUAGE sql STABLE
    AS $_$ SELECT EXISTS (SELECT 1 FROM flow.cases c WHERE c.id = $1) $_$;

CREATE FUNCTION flow.subject_visible_plan(id uuid) RETURNS boolean
    LANGUAGE sql STABLE
    AS $_$ SELECT EXISTS (SELECT 1 FROM flow.plans p WHERE p.id = $1) $_$;

CREATE FUNCTION flow.subject_visible_request(id uuid) RETURNS boolean
    LANGUAGE sql STABLE
    AS $_$ SELECT EXISTS (SELECT 1 FROM flow.requests r WHERE r.id = $1) $_$;

CREATE FUNCTION flow.subject_visible_task(id uuid) RETURNS boolean
    LANGUAGE sql STABLE
    AS $_$ SELECT EXISTS (SELECT 1 FROM flow.tasks t WHERE t.id = $1) $_$;

CREATE FUNCTION flow.task_done_guard() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
DECLARE
    sys boolean := core.is_system();
BEGIN
    IF TG_OP = 'UPDATE' AND OLD.done_check IS NOT NULL AND (NEW.done_check IS DISTINCT FROM OLD.done_check OR NEW.done_args <> OLD.done_args
            OR NEW.subject_kind IS DISTINCT FROM OLD.subject_kind OR NEW.subject_id IS DISTINCT FROM OLD.subject_id) THEN
        RAISE EXCEPTION 'Điều kiện xong của việc không đổi được sau khi giao — huỷ việc và giao việc mới' USING ERRCODE = 'check_violation';
    END IF;
    IF NOT sys AND (
        (TG_OP = 'INSERT' AND (NEW.check_status IS NOT NULL OR NEW.check_value <> '' OR NEW.checked_at IS NOT NULL OR NEW.evidence_lost_at IS NOT NULL
                               OR NEW.override_reason <> '' OR NEW.override_asked_by IS NOT NULL OR cardinality(NEW.override_by) > 0))
        OR (TG_OP = 'UPDATE' AND (NEW.check_status IS DISTINCT FROM OLD.check_status OR NEW.check_value IS DISTINCT FROM OLD.check_value
                                  OR NEW.checked_at IS DISTINCT FROM OLD.checked_at OR NEW.evidence_lost_at IS DISTINCT FROM OLD.evidence_lost_at
                                  OR NEW.override_reason IS DISTINCT FROM OLD.override_reason OR NEW.override_asked_by IS DISTINCT FROM OLD.override_asked_by
                                  OR NEW.override_by IS DISTINCT FROM OLD.override_by))) THEN
        RAISE EXCEPTION 'Kết quả kiểm và dữ liệu ngoại lệ của việc chỉ hệ thống ghi' USING ERRCODE = 'check_violation';
    END IF;
    -- huỷ việc có bộ kiểm cũng là "không làm mà đóng": chỉ qua phiếu duyệt hoặc quyền hệ thống (huỷ cả kế hoạch, đối tượng bị huỷ)
    IF NEW.status = 'cancelled' AND NEW.done_check IS NOT NULL AND NOT sys AND (TG_OP = 'INSERT' OR OLD.status <> 'cancelled') THEN
        RAISE EXCEPTION 'Huỷ việc có bộ kiểm cần qua phiếu duyệt' USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.status <> 'done' THEN
        NEW.done_by := NULL;
    ELSIF NEW.done_by IS NULL THEN
        NEW.done_by := 'self';
    END IF;
    IF NEW.status = 'done' AND (TG_OP = 'INSERT' OR OLD.status <> 'done' OR NEW.done_by IS DISTINCT FROM OLD.done_by) THEN
        IF NEW.done_by = 'self' THEN
            IF NEW.done_check IS NOT NULL THEN
                RAISE EXCEPTION 'Việc này xong khi bộ kiểm % đạt — không tự đánh dấu xong được', NEW.done_check USING ERRCODE = 'check_violation';
            END IF;
        ELSIF NEW.done_by = 'evidence' THEN
            IF NOT sys OR NEW.done_check IS NULL OR NEW.check_status IS DISTINCT FROM 'verified' THEN
                RAISE EXCEPTION 'Đóng bằng bằng chứng chỉ khi bộ kiểm vừa báo đạt' USING ERRCODE = 'check_violation';
            END IF;
        ELSIF NEW.done_by = 'override' THEN
            IF NOT sys OR NEW.done_check IS NULL OR NEW.override_asked_by IS NULL OR cardinality(NEW.override_by) = 0
                    OR NEW.override_asked_by = ANY (NEW.override_by) THEN
                RAISE EXCEPTION 'Đóng ngoại lệ chỉ sau phiếu duyệt, người duyệt khác người xin' USING ERRCODE = 'check_violation';
            END IF;
        ELSE
            RAISE EXCEPTION 'Cách đóng việc không hợp lệ: %', NEW.done_by USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN NEW;
END $$;

-- ── flow.automations ───────────────────────────────────────────────────────
CREATE TABLE flow.automations (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    name text NOT NULL,
    trigger text,
    conditions jsonb DEFAULT '[]'::jsonb NOT NULL,
    action text NOT NULL,
    team_id uuid,
    leads_only boolean DEFAULT false NOT NULL,
    user_id uuid,
    message text NOT NULL,
    due_days integer,
    daily_cap integer DEFAULT 20 NOT NULL,
    active boolean DEFAULT true NOT NULL,
    owner_id uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    trial boolean DEFAULT true NOT NULL,
    date_source text,
    offset_days integer DEFAULT 0 NOT NULL,
    command text,
    params jsonb DEFAULT '{}'::jsonb NOT NULL,
    to_owner boolean DEFAULT false NOT NULL,
    swept_at timestamp with time zone,
    schedule text,
    run_at time without time zone,
    next_run_at timestamp with time zone,
    tools jsonb DEFAULT '[]'::jsonb NOT NULL,
    CONSTRAINT automations_action_check CHECK ((action = ANY (ARRAY['notify'::text, 'task'::text, 'command'::text, 'propose'::text, 'draft'::text, 'digest'::text]))),
    CONSTRAINT automations_action_command_check CHECK (((action = ANY (ARRAY['command'::text, 'propose'::text])) = (command IS NOT NULL))),
    CONSTRAINT automations_command_check CHECK ((command ~ '^[a-z_]+\.[a-z_]+$'::text)),
    CONSTRAINT automations_daily_cap_check CHECK (((daily_cap >= 1) AND (daily_cap <= 500))),
    CONSTRAINT automations_date_source_check CHECK ((date_source ~ '^[a-z_]+\.[a-z_]+$'::text)),
    CONSTRAINT automations_due_days_check CHECK (((due_days >= 0) AND (due_days <= 60))),
    CONSTRAINT automations_message_check CHECK (((btrim(message) <> ''::text) AND (length(message) <= 500))),
    CONSTRAINT automations_name_check CHECK (((btrim(name) <> ''::text) AND (length(name) <= 120))),
    CONSTRAINT automations_offset_days_check CHECK (((offset_days >= '-60'::integer) AND (offset_days <= 365))),
    CONSTRAINT automations_params_check CHECK ((jsonb_typeof(params) = 'object'::text)),
    CONSTRAINT automations_schedule_check CHECK ((schedule ~ '^FREQ=(DAILY|WEEKLY|MONTHLY)(;[A-Z]+=[A-Z0-9,-]+)*$'::text)),
    CONSTRAINT automations_schedule_pair_check CHECK ((((schedule IS NULL) = (run_at IS NULL)) AND ((schedule IS NOT NULL) OR (next_run_at IS NULL)))),
    CONSTRAINT automations_target_check CHECK (
CASE
    WHEN (action = 'command'::text) THEN ((team_id IS NULL) AND (user_id IS NULL) AND (NOT to_owner))
    ELSE ((num_nonnulls(team_id, user_id) + (to_owner)::integer) = 1)
END),
    CONSTRAINT automations_tools_check CHECK ((jsonb_typeof(tools) = 'array'::text)),
    CONSTRAINT automations_trigger_check CHECK ((trigger ~ '^[a-z_]+\.[a-z_]+$'::text)),
    CONSTRAINT automations_when_check CHECK ((num_nonnulls(trigger, date_source, schedule) = 1))
);

ALTER TABLE flow.automations FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE flow.automations IS 'resource=flow.automations';
ALTER TABLE flow.automations ADD CONSTRAINT automations_pkey PRIMARY KEY (id);
ALTER TABLE flow.automations ADD CONSTRAINT automations_tenant_id_id_key UNIQUE (tenant_id, id);
CREATE INDEX idx_automations_dated ON flow.automations USING btree (tenant_id) WHERE (active AND (date_source IS NOT NULL));
CREATE INDEX idx_automations_scheduled ON flow.automations USING btree (next_run_at) WHERE (active AND (schedule IS NOT NULL));
ALTER TABLE flow.automations ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON flow.automations USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('flow.automations'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'unit'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'own'::text THEN ((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me)))
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('flow.automations'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'unit'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'own'::text THEN ((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me)))
    ELSE false
END));
ALTER TABLE flow.automations ADD CONSTRAINT automations_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES core.users(id);
ALTER TABLE flow.automations ADD CONSTRAINT automations_team_id_fkey FOREIGN KEY (tenant_id, team_id) REFERENCES core.teams(tenant_id, id);
ALTER TABLE flow.automations ADD CONSTRAINT automations_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE flow.automations ADD CONSTRAINT automations_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id);
GRANT SELECT,INSERT,UPDATE ON TABLE flow.automations TO barista_app;

-- ── flow.automation_runs ───────────────────────────────────────────────────
CREATE TABLE flow.automation_runs (
    id bigint NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    automation_id uuid NOT NULL,
    event_id bigint,
    status text NOT NULL,
    note text DEFAULT ''::text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    ref text,
    on_date date,
    slot_at timestamp with time zone,
    job jsonb,
    lease_until timestamp with time zone,
    CONSTRAINT automation_runs_job_check CHECK (((job IS NULL) OR (jsonb_typeof(job) = 'object'::text))),
    CONSTRAINT automation_runs_ref_check CHECK (((length(ref) >= 1) AND (length(ref) <= 100))),
    CONSTRAINT automation_runs_status_check CHECK ((status = ANY (ARRAY['done'::text, 'skipped'::text, 'failed'::text, 'trial'::text, 'queued'::text]))),
    CONSTRAINT automation_runs_what_check CHECK ((((event_id IS NOT NULL) AND (ref IS NULL) AND (on_date IS NULL) AND (slot_at IS NULL)) OR ((event_id IS NULL) AND (ref IS NOT NULL) AND (on_date IS NOT NULL) AND (slot_at IS NULL)) OR ((event_id IS NULL) AND (ref IS NULL) AND (on_date IS NULL) AND (slot_at IS NOT NULL))))
);

ALTER TABLE flow.automation_runs FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE flow.automation_runs IS 'parent=flow.automations';
CREATE SEQUENCE flow.automation_runs_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE flow.automation_runs_id_seq OWNED BY flow.automation_runs.id;
ALTER TABLE flow.automation_runs ALTER COLUMN id SET DEFAULT nextval('flow.automation_runs_id_seq'::regclass);
ALTER TABLE flow.automation_runs ADD CONSTRAINT automation_runs_automation_id_event_id_key UNIQUE (automation_id, event_id);
ALTER TABLE flow.automation_runs ADD CONSTRAINT automation_runs_pkey PRIMARY KEY (id);
CREATE UNIQUE INDEX automation_runs_record_day ON flow.automation_runs USING btree (automation_id, ref, on_date) WHERE (ref IS NOT NULL);
CREATE UNIQUE INDEX automation_runs_slot ON flow.automation_runs USING btree (automation_id, slot_at) WHERE (slot_at IS NOT NULL);
CREATE INDEX idx_automation_runs_day ON flow.automation_runs USING btree (automation_id, created_at DESC);
CREATE INDEX idx_automation_runs_drafts ON flow.automation_runs USING btree (tenant_id) WHERE ((status = 'queued'::text) AND (job IS NOT NULL));
ALTER TABLE flow.automation_runs ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON flow.automation_runs USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM flow.automations p
  WHERE (p.id = automation_runs.automation_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM flow.automations p
  WHERE (p.id = automation_runs.automation_id)))));
ALTER TABLE flow.automation_runs ADD CONSTRAINT automation_runs_automation_id_fkey FOREIGN KEY (tenant_id, automation_id) REFERENCES flow.automations(tenant_id, id) ON DELETE CASCADE;
ALTER TABLE flow.automation_runs ADD CONSTRAINT automation_runs_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE flow.automation_runs TO barista_app;
GRANT USAGE ON SEQUENCE flow.automation_runs_id_seq TO barista_app;

-- ── flow.templates ─────────────────────────────────────────────────────────
CREATE TABLE flow.templates (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    key text NOT NULL,
    version integer NOT NULL,
    name text NOT NULL,
    subject_kind text DEFAULT ''::text NOT NULL,
    auto_open boolean DEFAULT false NOT NULL,
    source text NOT NULL,
    stages jsonb NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    follow boolean DEFAULT false NOT NULL,
    CONSTRAINT templates_key_check CHECK ((key ~ '^[a-z][a-z0-9_]{1,40}$'::text)),
    CONSTRAINT templates_name_check CHECK ((btrim(name) <> ''::text)),
    CONSTRAINT templates_stages_check CHECK (((jsonb_typeof(stages) = 'array'::text) AND (jsonb_array_length(stages) > 0))),
    CONSTRAINT templates_version_check CHECK ((version >= 1))
);

ALTER TABLE flow.templates FORCE ROW LEVEL SECURITY;
ALTER TABLE flow.templates ADD CONSTRAINT templates_pkey PRIMARY KEY (id);
ALTER TABLE flow.templates ADD CONSTRAINT templates_tenant_id_id_key UNIQUE (tenant_id, id);
ALTER TABLE flow.templates ADD CONSTRAINT templates_tenant_id_key_version_key UNIQUE (tenant_id, key, version);
CREATE UNIQUE INDEX uq_flow_templates_active ON flow.templates USING btree (tenant_id, key) WHERE is_active;
CREATE UNIQUE INDEX uq_flow_templates_auto ON flow.templates USING btree (tenant_id, subject_kind) WHERE (is_active AND auto_open);
ALTER TABLE flow.templates ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON flow.templates AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON flow.templates USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE flow.templates ADD CONSTRAINT templates_created_by_fkey FOREIGN KEY (created_by) REFERENCES core.users(id);
ALTER TABLE flow.templates ADD CONSTRAINT templates_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE flow.templates TO barista_app;

-- ── flow.cases ─────────────────────────────────────────────────────────────
CREATE TABLE flow.cases (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    template_id uuid NOT NULL,
    subject_kind text DEFAULT ''::text NOT NULL,
    subject_id uuid,
    title text NOT NULL,
    stage_key text,
    status text DEFAULT 'open'::text NOT NULL,
    owner_id uuid,
    team_id uuid,
    opened_at timestamp with time zone DEFAULT now() NOT NULL,
    stage_since timestamp with time zone DEFAULT now() NOT NULL,
    closed_at timestamp with time zone,
    historical boolean DEFAULT false NOT NULL,
    CONSTRAINT cases_status_check CHECK ((status = ANY (ARRAY['open'::text, 'done'::text, 'cancelled'::text]))),
    CONSTRAINT cases_title_check CHECK ((btrim(title) <> ''::text))
);

ALTER TABLE flow.cases FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE flow.cases IS 'resource=flow';
COMMENT ON COLUMN flow.cases.historical IS 'Hồ sơ mở trong một lần nạp lịch sử từ hệ khác (0185) — tham chiếu, không báo kẹt chặng';
ALTER TABLE flow.cases ADD CONSTRAINT cases_pkey PRIMARY KEY (id);
ALTER TABLE flow.cases ADD CONSTRAINT cases_tenant_id_id_key UNIQUE (tenant_id, id);
CREATE INDEX idx_flow_cases_board ON flow.cases USING btree (tenant_id, template_id, status, stage_key);
CREATE INDEX idx_flow_cases_subject ON flow.cases USING btree (tenant_id, subject_kind, subject_id);
CREATE UNIQUE INDEX uq_flow_cases_subject ON flow.cases USING btree (tenant_id, template_id, subject_kind, subject_id) WHERE (subject_id IS NOT NULL);
ALTER TABLE flow.cases ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_pack_on ON flow.cases AS RESTRICTIVE USING (COALESCE((NOT (subject_kind = ANY (( SELECT core.kinds_off() AS kinds_off)::text[]))), true));
CREATE POLICY p_scope ON flow.cases USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('flow'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me)))
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('flow'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me)))
    ELSE false
END));
ALTER TABLE flow.cases ADD CONSTRAINT cases_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES core.users(id);
ALTER TABLE flow.cases ADD CONSTRAINT cases_team_id_fkey FOREIGN KEY (tenant_id, team_id) REFERENCES core.teams(tenant_id, id);
ALTER TABLE flow.cases ADD CONSTRAINT cases_template_id_fkey FOREIGN KEY (tenant_id, template_id) REFERENCES flow.templates(tenant_id, id) ON DELETE RESTRICT;
ALTER TABLE flow.cases ADD CONSTRAINT cases_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE flow.cases TO barista_app;

-- ── flow.case_events ───────────────────────────────────────────────────────
CREATE TABLE flow.case_events (
    id bigint NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    case_id uuid NOT NULL,
    kind text NOT NULL,
    at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    by_user uuid,
    data jsonb DEFAULT '{}'::jsonb NOT NULL,
    CONSTRAINT case_events_kind_check CHECK ((kind = ANY (ARRAY['opened'::text, 'item'::text, 'stage'::text, 'returned'::text, 'closed'::text, 'cancelled'::text, 'overdue'::text])))
);

ALTER TABLE flow.case_events FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE flow.case_events IS 'parent=flow.cases';
CREATE SEQUENCE flow.case_events_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE flow.case_events_id_seq OWNED BY flow.case_events.id;
ALTER TABLE flow.case_events ALTER COLUMN id SET DEFAULT nextval('flow.case_events_id_seq'::regclass);
ALTER TABLE flow.case_events ADD CONSTRAINT case_events_pkey PRIMARY KEY (id);
CREATE INDEX idx_flow_case_events_case ON flow.case_events USING btree (case_id, at);
ALTER TABLE flow.case_events ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON flow.case_events USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM flow.cases p
  WHERE (p.id = case_events.case_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM flow.cases p
  WHERE (p.id = case_events.case_id)))));
ALTER TABLE flow.case_events ADD CONSTRAINT case_events_by_user_fkey FOREIGN KEY (by_user) REFERENCES core.users(id);
ALTER TABLE flow.case_events ADD CONSTRAINT case_events_case_id_fkey FOREIGN KEY (tenant_id, case_id) REFERENCES flow.cases(tenant_id, id) ON DELETE CASCADE;
ALTER TABLE flow.case_events ADD CONSTRAINT case_events_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE flow.case_events TO barista_app;
GRANT USAGE ON SEQUENCE flow.case_events_id_seq TO barista_app;

-- ── flow.case_items ────────────────────────────────────────────────────────
CREATE TABLE flow.case_items (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    case_id uuid NOT NULL,
    item_key text NOT NULL,
    status text NOT NULL,
    note text DEFAULT ''::text NOT NULL,
    by_user uuid,
    at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT case_items_status_check CHECK ((status = ANY (ARRAY['received'::text, 'verified'::text, 'rejected'::text])))
);

ALTER TABLE flow.case_items FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE flow.case_items IS 'parent=flow.cases';
ALTER TABLE flow.case_items ADD CONSTRAINT case_items_pkey PRIMARY KEY (case_id, item_key);
ALTER TABLE flow.case_items ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON flow.case_items USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM flow.cases p
  WHERE (p.id = case_items.case_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM flow.cases p
  WHERE (p.id = case_items.case_id)))));
ALTER TABLE flow.case_items ADD CONSTRAINT case_items_by_user_fkey FOREIGN KEY (by_user) REFERENCES core.users(id);
ALTER TABLE flow.case_items ADD CONSTRAINT case_items_case_id_fkey FOREIGN KEY (tenant_id, case_id) REFERENCES flow.cases(tenant_id, id) ON DELETE CASCADE;
ALTER TABLE flow.case_items ADD CONSTRAINT case_items_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE flow.case_items TO barista_app;

-- ── flow.work_calendars ────────────────────────────────────────────────────
CREATE TABLE flow.work_calendars (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    team_id uuid,
    calendar text NOT NULL,
    CONSTRAINT work_calendars_calendar_check CHECK ((btrim(calendar) <> ''::text))
);

ALTER TABLE flow.work_calendars FORCE ROW LEVEL SECURITY;
ALTER TABLE flow.work_calendars ADD CONSTRAINT work_calendars_pkey PRIMARY KEY (id);
ALTER TABLE flow.work_calendars ADD CONSTRAINT work_calendars_tenant_id_team_id_key UNIQUE NULLS NOT DISTINCT (tenant_id, team_id);
ALTER TABLE flow.work_calendars ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON flow.work_calendars AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON flow.work_calendars USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE flow.work_calendars ADD CONSTRAINT work_calendars_team_id_fkey FOREIGN KEY (tenant_id, team_id) REFERENCES core.teams(tenant_id, id) ON DELETE CASCADE;
ALTER TABLE flow.work_calendars ADD CONSTRAINT work_calendars_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE flow.work_calendars TO barista_app;

-- ── flow.plans ─────────────────────────────────────────────────────────────
CREATE TABLE flow.plans (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    title text NOT NULL,
    goal text DEFAULT ''::text NOT NULL,
    owner_id uuid,
    team_id uuid,
    due_on date,
    status text DEFAULT 'open'::text NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    closed_at timestamp with time zone,
    closed_note text DEFAULT ''::text NOT NULL,
    goal_metric text,
    goal_target integer,
    goal_context text DEFAULT ''::text CONSTRAINT plans_goal_project_not_null NOT NULL,
    goal_value integer,
    goal_measured_at timestamp with time zone,
    goal_alerted_on date,
    CONSTRAINT plan_goal_pair CHECK (((goal_metric IS NULL) = (goal_target IS NULL))),
    CONSTRAINT plans_goal_target_check CHECK ((goal_target > 0)),
    CONSTRAINT plans_status_check CHECK ((status = ANY (ARRAY['open'::text, 'done'::text, 'cancelled'::text]))),
    CONSTRAINT plans_title_check CHECK ((btrim(title) <> ''::text))
);

ALTER TABLE flow.plans FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE flow.plans IS 'resource=flow';
ALTER TABLE flow.plans ADD CONSTRAINT plans_pkey PRIMARY KEY (id);
ALTER TABLE flow.plans ADD CONSTRAINT plans_tenant_id_id_key UNIQUE (tenant_id, id);
ALTER TABLE flow.plans ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON flow.plans USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('flow'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me)))
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('flow'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me)))
    ELSE false
END));
ALTER TABLE flow.plans ADD CONSTRAINT plans_created_by_fkey FOREIGN KEY (created_by) REFERENCES core.users(id);
ALTER TABLE flow.plans ADD CONSTRAINT plans_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES core.users(id);
ALTER TABLE flow.plans ADD CONSTRAINT plans_team_id_fkey FOREIGN KEY (tenant_id, team_id) REFERENCES core.teams(tenant_id, id);
ALTER TABLE flow.plans ADD CONSTRAINT plans_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE flow.plans TO barista_app;

-- ── flow.tasks ─────────────────────────────────────────────────────────────
CREATE TABLE flow.tasks (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    title text NOT NULL,
    notes text DEFAULT ''::text NOT NULL,
    status text DEFAULT 'todo'::text NOT NULL,
    assignee_id uuid,
    team_id uuid,
    due_on date,
    case_id uuid,
    stage_key text,
    origin text DEFAULT 'manual'::text NOT NULL,
    blocked_reason text DEFAULT ''::text NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    done_at timestamp with time zone,
    plan_id uuid,
    subject_kind text,
    subject_id uuid,
    done_check text,
    done_args jsonb DEFAULT '{}'::jsonb NOT NULL,
    done_by text,
    check_status text,
    check_value text DEFAULT ''::text NOT NULL,
    checked_at timestamp with time zone,
    evidence_lost_at timestamp with time zone,
    override_reason text DEFAULT ''::text NOT NULL,
    override_asked_by uuid,
    override_by uuid[] DEFAULT '{}'::uuid[] NOT NULL,
    source_kind text,
    source_ref text,
    start_on date,
    phase text DEFAULT ''::text NOT NULL,
    depends_on uuid[] DEFAULT '{}'::uuid[] NOT NULL,
    plan_ref text,
    CONSTRAINT tasks_check CHECK (((assignee_id IS NOT NULL) OR (team_id IS NOT NULL))),
    CONSTRAINT tasks_check1 CHECK (((status = 'done'::text) = (done_at IS NOT NULL))),
    CONSTRAINT tasks_check_needs_subject CHECK (((done_check IS NULL) OR (subject_id IS NOT NULL))),
    CONSTRAINT tasks_check_status_check CHECK ((check_status = ANY (ARRAY['missing'::text, 'received'::text, 'verified'::text, 'unknown'::text]))),
    CONSTRAINT tasks_depends_len CHECK ((cardinality(depends_on) <= 20)),
    CONSTRAINT tasks_done_by_check CHECK ((done_by = ANY (ARRAY['self'::text, 'evidence'::text, 'override'::text]))),
    CONSTRAINT tasks_done_by_when CHECK (((status = 'done'::text) = (done_by IS NOT NULL))),
    CONSTRAINT tasks_origin_check CHECK ((origin = ANY (ARRAY['manual'::text, 'stage'::text, 'returned'::text, 'assistant'::text, 'overdue'::text, 'module'::text]))),
    CONSTRAINT tasks_phase_len CHECK ((char_length(phase) <= 60)),
    CONSTRAINT tasks_plan_ref_len CHECK (((plan_ref IS NULL) OR (char_length(plan_ref) <= 60))),
    CONSTRAINT tasks_source_pair CHECK (((source_kind IS NULL) = (source_ref IS NULL))),
    CONSTRAINT tasks_start_before_due CHECK (((start_on IS NULL) OR (due_on IS NULL) OR (start_on <= due_on))),
    CONSTRAINT tasks_status_check CHECK ((status = ANY (ARRAY['todo'::text, 'doing'::text, 'blocked'::text, 'done'::text, 'cancelled'::text]))),
    CONSTRAINT tasks_subject_pair CHECK (((subject_kind IS NULL) = (subject_id IS NULL))),
    CONSTRAINT tasks_title_check CHECK ((btrim(title) <> ''::text))
);

ALTER TABLE flow.tasks FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE flow.tasks IS 'resource=flow';
ALTER TABLE flow.tasks ADD CONSTRAINT tasks_pkey PRIMARY KEY (id);
ALTER TABLE flow.tasks ADD CONSTRAINT tasks_tenant_id_id_key UNIQUE (tenant_id, id);
CREATE INDEX idx_flow_tasks_case ON flow.tasks USING btree (case_id) WHERE (case_id IS NOT NULL);
CREATE INDEX idx_flow_tasks_checked ON flow.tasks USING btree (tenant_id, checked_at) WHERE (done_check IS NOT NULL);
CREATE INDEX idx_flow_tasks_mine ON flow.tasks USING btree (tenant_id, assignee_id, status, due_on);
CREATE INDEX idx_flow_tasks_plan ON flow.tasks USING btree (plan_id) WHERE (plan_id IS NOT NULL);
CREATE INDEX idx_flow_tasks_source ON flow.tasks USING btree (tenant_id, source_kind, source_ref) WHERE (source_ref IS NOT NULL);
CREATE INDEX idx_flow_tasks_subject ON flow.tasks USING btree (tenant_id, subject_kind, subject_id) WHERE (subject_id IS NOT NULL);
CREATE INDEX idx_flow_tasks_team ON flow.tasks USING btree (tenant_id, team_id, status);
CREATE INDEX tasks_plan_ref_idx ON flow.tasks USING btree (plan_id, plan_ref) WHERE (plan_ref IS NOT NULL);
CREATE UNIQUE INDEX uq_flow_tasks_overdue ON flow.tasks USING btree (case_id, stage_key) WHERE ((origin = 'overdue'::text) AND (status = ANY (ARRAY['todo'::text, 'doing'::text, 'blocked'::text])));
CREATE UNIQUE INDEX uq_flow_tasks_source_open ON flow.tasks USING btree (tenant_id, source_kind, source_ref) WHERE ((origin = 'module'::text) AND (status = ANY (ARRAY['todo'::text, 'doing'::text, 'blocked'::text])));
ALTER TABLE flow.tasks ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_pack_on ON flow.tasks AS RESTRICTIVE USING (((case_id IS NULL) OR ( SELECT flow.cases_all_on() AS cases_all_on) OR flow.case_on(case_id)));
CREATE POLICY p_scope ON flow.tasks USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('flow'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((assignee_id IS NOT NULL) AND (assignee_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((assignee_id IS NOT NULL) AND (assignee_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((assignee_id IS NOT NULL) AND (assignee_id = ( SELECT core.me() AS me)))
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('flow'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((assignee_id IS NOT NULL) AND (assignee_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((assignee_id IS NOT NULL) AND (assignee_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((assignee_id IS NOT NULL) AND (assignee_id = ( SELECT core.me() AS me)))
    ELSE false
END));
CREATE POLICY p_team_pool ON flow.tasks FOR SELECT USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (( SELECT core.scope('flow'::text) AS scope) <> 'none'::text) AND (assignee_id IS NULL) AND (team_id IN ( SELECT tm.team_id
   FROM core.team_members tm
  WHERE (tm.user_id = ( SELECT core.me() AS me))))));
CREATE POLICY p_team_take ON flow.tasks FOR UPDATE USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (( SELECT core.scope('flow'::text) AS scope) <> 'none'::text) AND (assignee_id IS NULL) AND (team_id IN ( SELECT tm.team_id
   FROM core.team_members tm
  WHERE (tm.user_id = ( SELECT core.me() AS me)))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (assignee_id = ( SELECT core.me() AS me))));
CREATE TRIGGER task_done_guard BEFORE INSERT OR UPDATE ON flow.tasks FOR EACH ROW EXECUTE FUNCTION flow.task_done_guard();
ALTER TABLE flow.tasks ADD CONSTRAINT tasks_assignee_id_fkey FOREIGN KEY (assignee_id) REFERENCES core.users(id);
ALTER TABLE flow.tasks ADD CONSTRAINT tasks_case_id_fkey FOREIGN KEY (tenant_id, case_id) REFERENCES flow.cases(tenant_id, id) ON DELETE CASCADE;
ALTER TABLE flow.tasks ADD CONSTRAINT tasks_created_by_fkey FOREIGN KEY (created_by) REFERENCES core.users(id);
ALTER TABLE flow.tasks ADD CONSTRAINT tasks_plan_id_fkey FOREIGN KEY (tenant_id, plan_id) REFERENCES flow.plans(tenant_id, id) ON DELETE CASCADE;
ALTER TABLE flow.tasks ADD CONSTRAINT tasks_team_id_fkey FOREIGN KEY (tenant_id, team_id) REFERENCES core.teams(tenant_id, id);
ALTER TABLE flow.tasks ADD CONSTRAINT tasks_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE flow.tasks TO barista_app;

-- ── flow.requests ──────────────────────────────────────────────────────────
CREATE TABLE flow.requests (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    kind text NOT NULL,
    plan_id uuid,
    title text NOT NULL,
    notes text DEFAULT ''::text NOT NULL,
    requested_by uuid NOT NULL,
    to_team uuid,
    due_on date,
    status text DEFAULT 'open'::text NOT NULL,
    task_id uuid,
    decided_by uuid,
    decided_at timestamp with time zone,
    decision_note text DEFAULT ''::text NOT NULL,
    budget_vnd bigint,
    vendor_name text DEFAULT ''::text NOT NULL,
    escalated_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT requests_budget_vnd_check CHECK ((budget_vnd > 0)),
    CONSTRAINT requests_check CHECK (((kind = 'team'::text) = (to_team IS NOT NULL))),
    CONSTRAINT requests_check1 CHECK (((kind = 'team'::text) OR (budget_vnd IS NOT NULL))),
    CONSTRAINT requests_kind_check CHECK ((kind = ANY (ARRAY['team'::text, 'vendor'::text]))),
    CONSTRAINT requests_status_check CHECK ((status = ANY (ARRAY['open'::text, 'accepted'::text, 'declined'::text]))),
    CONSTRAINT requests_title_check CHECK ((btrim(title) <> ''::text))
);

ALTER TABLE flow.requests FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE flow.requests IS 'resource=flow';
ALTER TABLE flow.requests ADD CONSTRAINT requests_pkey PRIMARY KEY (id);
CREATE INDEX idx_flow_requests_open ON flow.requests USING btree (tenant_id, to_team) WHERE (status = 'open'::text);
ALTER TABLE flow.requests ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON flow.requests USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('flow'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((requested_by IS NOT NULL) AND (requested_by = ( SELECT core.me() AS me))) OR ((to_team IS NOT NULL) AND (to_team = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((requested_by IS NOT NULL) AND (requested_by = ( SELECT core.me() AS me))) OR ((to_team IS NOT NULL) AND (to_team = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((requested_by IS NOT NULL) AND (requested_by = ( SELECT core.me() AS me)))
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('flow'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((requested_by IS NOT NULL) AND (requested_by = ( SELECT core.me() AS me))) OR ((to_team IS NOT NULL) AND (to_team = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((requested_by IS NOT NULL) AND (requested_by = ( SELECT core.me() AS me))) OR ((to_team IS NOT NULL) AND (to_team = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((requested_by IS NOT NULL) AND (requested_by = ( SELECT core.me() AS me)))
    ELSE false
END));
ALTER TABLE flow.requests ADD CONSTRAINT requests_decided_by_fkey FOREIGN KEY (decided_by) REFERENCES core.users(id);
ALTER TABLE flow.requests ADD CONSTRAINT requests_plan_id_fkey FOREIGN KEY (tenant_id, plan_id) REFERENCES flow.plans(tenant_id, id) ON DELETE CASCADE;
ALTER TABLE flow.requests ADD CONSTRAINT requests_requested_by_fkey FOREIGN KEY (requested_by) REFERENCES core.users(id);
ALTER TABLE flow.requests ADD CONSTRAINT requests_task_id_fkey FOREIGN KEY (tenant_id, task_id) REFERENCES flow.tasks(tenant_id, id) ON DELETE SET NULL (task_id);
ALTER TABLE flow.requests ADD CONSTRAINT requests_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE flow.requests ADD CONSTRAINT requests_to_team_fkey FOREIGN KEY (tenant_id, to_team) REFERENCES core.teams(tenant_id, id);
GRANT SELECT,INSERT,UPDATE ON TABLE flow.requests TO barista_app;

-- ── Khoá ngoại / chính sách / trigger nhắc bảng tạo phía sau trong file ──────
CREATE POLICY p_via_task ON flow.plans FOR SELECT USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM flow.tasks t
  WHERE (t.plan_id = plans.id)))));

-- ── Dòng hệ thống ────────────────────────────────────────────────────────────
INSERT INTO core.subject_kinds (kind, visible_fn, pack) VALUES ('flow.case', 'flow.subject_visible_case', 'base');
INSERT INTO core.subject_kinds (kind, visible_fn, pack) VALUES ('flow.request', 'flow.subject_visible_request', 'base');
INSERT INTO core.subject_kinds (kind, visible_fn, pack) VALUES ('flow.plan', 'flow.subject_visible_plan', 'base');
INSERT INTO core.subject_kinds (kind, visible_fn, pack) VALUES ('flow.task', 'flow.subject_visible_task', 'base');
