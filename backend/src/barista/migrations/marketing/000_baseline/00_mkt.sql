-- module: mkt
-- BẢN GỐC (ADR 0269 mục C): trạng thái schema của module sau toàn bộ chuỗi migration trước đó — sinh từ DB đã migrate, đã so khớp
-- với chuỗi cũ (scripts/schema_compare.py). Lịch sử + lý do từng thay đổi: docs/migrations-history.md. Thay đổi mới = file NNN_*.sql mới.
SET LOCAL check_function_bodies = off;

CREATE SCHEMA mkt;
GRANT USAGE ON SCHEMA mkt TO barista_app;

-- ── mkt.ad_conversions ─────────────────────────────────────────────────────
CREATE TABLE mkt.ad_conversions (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    channel text NOT NULL,
    lead_id uuid NOT NULL,
    outcome_ref text DEFAULT ''::text NOT NULL,
    event_id text NOT NULL,
    campaign_code text DEFAULT ''::text NOT NULL,
    ad_code text DEFAULT ''::text NOT NULL,
    value_vnd bigint DEFAULT 0 NOT NULL,
    occurred_at timestamp with time zone NOT NULL,
    state text DEFAULT 'queued'::text NOT NULL,
    attempts integer DEFAULT 0 NOT NULL,
    next_at timestamp with time zone DEFAULT now() NOT NULL,
    response jsonb,
    error text DEFAULT ''::text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    sent_at timestamp with time zone,
    owner_id uuid,
    team_id uuid,
    CONSTRAINT ad_conversions_attempts_check CHECK ((attempts >= 0)),
    CONSTRAINT ad_conversions_channel_check CHECK ((channel ~ '^[a-z0-9_]{1,40}$'::text)),
    CONSTRAINT ad_conversions_check CHECK (((state = 'sent'::text) = (sent_at IS NOT NULL))),
    CONSTRAINT ad_conversions_event_id_check CHECK ((event_id ~ '^[a-z0-9-]{8,80}$'::text)),
    CONSTRAINT ad_conversions_outcome_ref_check CHECK ((length(outcome_ref) <= 80)),
    CONSTRAINT ad_conversions_state_check CHECK ((state = ANY (ARRAY['queued'::text, 'sent'::text, 'failed'::text, 'cancelled'::text]))),
    CONSTRAINT ad_conversions_value_vnd_check CHECK ((value_vnd >= 0))
);

ALTER TABLE mkt.ad_conversions FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE mkt.ad_conversions IS 'resource=mkt.ad_control';
COMMENT ON COLUMN mkt.ad_conversions.team_id IS 'đội của chiến dịch lúc ghi (mkt.campaigns.team_id) — trống = chỉ phạm vi all thấy';
ALTER TABLE mkt.ad_conversions ADD CONSTRAINT ad_conversions_pkey PRIMARY KEY (id);
ALTER TABLE mkt.ad_conversions ADD CONSTRAINT ad_conversions_tenant_id_channel_event_id_key UNIQUE (tenant_id, channel, event_id);
CREATE INDEX idx_ad_conversions_due ON mkt.ad_conversions USING btree (tenant_id, next_at) WHERE (state = 'queued'::text);
CREATE INDEX idx_ad_conversions_lead ON mkt.ad_conversions USING btree (tenant_id, lead_id);
ALTER TABLE mkt.ad_conversions ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON mkt.ad_conversions USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('mkt.ad_control'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me)))
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('mkt.ad_control'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me)))
    ELSE false
END));
ALTER TABLE mkt.ad_conversions ADD CONSTRAINT ad_conversions_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE mkt.ad_conversions TO barista_app;
GRANT UPDATE(state) ON TABLE mkt.ad_conversions TO barista_app;
GRANT UPDATE(attempts) ON TABLE mkt.ad_conversions TO barista_app;
GRANT UPDATE(next_at) ON TABLE mkt.ad_conversions TO barista_app;
GRANT UPDATE(response) ON TABLE mkt.ad_conversions TO barista_app;
GRANT UPDATE(error) ON TABLE mkt.ad_conversions TO barista_app;
GRANT UPDATE(sent_at) ON TABLE mkt.ad_conversions TO barista_app;

-- ── mkt.ad_findings ────────────────────────────────────────────────────────
CREATE TABLE mkt.ad_findings (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    day date NOT NULL,
    scope text NOT NULL,
    scope_key text NOT NULL,
    rule text NOT NULL,
    title text DEFAULT ''::text NOT NULL,
    window_from date NOT NULL,
    window_to date NOT NULL,
    figures jsonb NOT NULL,
    channel text DEFAULT ''::text NOT NULL,
    level text,
    ref text DEFAULT ''::text NOT NULL,
    proposal jsonb,
    state text DEFAULT 'open'::text NOT NULL,
    decided_by uuid,
    decided_at timestamp with time zone,
    note text DEFAULT ''::text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    owner_id uuid,
    team_id uuid,
    CONSTRAINT ad_findings_channel_check CHECK ((channel ~ '^[a-z0-9_]{0,40}$'::text)),
    CONSTRAINT ad_findings_figures_check CHECK ((jsonb_typeof(figures) = 'object'::text)),
    CONSTRAINT ad_findings_level_check CHECK ((level = ANY (ARRAY['campaign'::text, 'adset'::text, 'ad'::text]))),
    CONSTRAINT ad_findings_proposal_check CHECK (((proposal IS NULL) OR (jsonb_typeof(proposal) = 'object'::text))),
    CONSTRAINT ad_findings_ref_check CHECK ((ref ~ '^[A-Za-z0-9_-]{0,40}$'::text)),
    CONSTRAINT ad_findings_rule_check CHECK ((rule = ANY (ARRAY['no_result'::text, 'high_cpql'::text, 'no_platform_lead'::text]))),
    CONSTRAINT ad_findings_scope_check CHECK ((scope = ANY (ARRAY['campaign'::text, 'plan'::text, 'offering'::text, 'ad'::text]))),
    CONSTRAINT ad_findings_scope_key_check CHECK ((btrim(scope_key) <> ''::text)),
    CONSTRAINT ad_findings_state_check CHECK ((state = ANY (ARRAY['open'::text, 'done'::text, 'dismissed'::text, 'expired'::text])))
);

ALTER TABLE mkt.ad_findings FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE mkt.ad_findings IS 'resource=mkt.ad_control';
COMMENT ON COLUMN mkt.ad_findings.team_id IS 'đội của chiến dịch lúc ghi (mkt.campaigns.team_id) — trống = chỉ phạm vi all thấy';
ALTER TABLE mkt.ad_findings ADD CONSTRAINT ad_findings_pkey PRIMARY KEY (id);
ALTER TABLE mkt.ad_findings ADD CONSTRAINT ad_findings_tenant_id_day_scope_scope_key_rule_key UNIQUE (tenant_id, day, scope, scope_key, rule);
ALTER TABLE mkt.ad_findings ADD CONSTRAINT ad_findings_tenant_id_id_key UNIQUE (tenant_id, id);
CREATE INDEX idx_ad_findings_open ON mkt.ad_findings USING btree (tenant_id, scope, scope_key, rule) WHERE (state = 'open'::text);
ALTER TABLE mkt.ad_findings ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON mkt.ad_findings USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('mkt.ad_control'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me)))
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('mkt.ad_control'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me)))
    ELSE false
END));
ALTER TABLE mkt.ad_findings ADD CONSTRAINT ad_findings_decided_by_fkey FOREIGN KEY (decided_by) REFERENCES core.users(id);
ALTER TABLE mkt.ad_findings ADD CONSTRAINT ad_findings_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE mkt.ad_findings TO barista_app;
GRANT UPDATE(state) ON TABLE mkt.ad_findings TO barista_app;
GRANT UPDATE(decided_by) ON TABLE mkt.ad_findings TO barista_app;
GRANT UPDATE(decided_at) ON TABLE mkt.ad_findings TO barista_app;
GRANT UPDATE(note) ON TABLE mkt.ad_findings TO barista_app;

-- ── mkt.ad_changes ─────────────────────────────────────────────────────────
CREATE TABLE mkt.ad_changes (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    channel text DEFAULT ''::text NOT NULL,
    level text NOT NULL,
    ref text NOT NULL,
    name text DEFAULT ''::text NOT NULL,
    currency text DEFAULT ''::text NOT NULL,
    action text NOT NULL,
    mode text NOT NULL,
    state text NOT NULL,
    before jsonb NOT NULL,
    after jsonb NOT NULL,
    origin text DEFAULT 'person'::text NOT NULL,
    finding_id uuid,
    requested_by uuid,
    approved_by uuid[] DEFAULT '{}'::uuid[] NOT NULL,
    note text DEFAULT ''::text NOT NULL,
    response jsonb,
    error text DEFAULT ''::text NOT NULL,
    attempts integer DEFAULT 0 NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    executed_at timestamp with time zone,
    confirmed_at timestamp with time zone,
    checked_at timestamp with time zone,
    owner_id uuid,
    team_id uuid,
    CONSTRAINT ad_changes_action_check CHECK ((action = ANY (ARRAY['pause'::text, 'resume'::text, 'set_budget'::text]))),
    CONSTRAINT ad_changes_after_check CHECK ((jsonb_typeof(after) = 'object'::text)),
    CONSTRAINT ad_changes_attempts_check CHECK ((attempts >= 0)),
    CONSTRAINT ad_changes_before_check CHECK ((jsonb_typeof(before) = 'object'::text)),
    CONSTRAINT ad_changes_channel_check CHECK ((channel ~ '^[a-z0-9_]{0,40}$'::text)),
    CONSTRAINT ad_changes_check CHECK (((state = ANY (ARRAY['sent'::text, 'manual'::text])) = (executed_at IS NOT NULL))),
    CONSTRAINT ad_changes_check1 CHECK (((mode = 'manual'::text) = (state = 'manual'::text))),
    CONSTRAINT ad_changes_check2 CHECK (((mode = 'manual'::text) OR (channel <> ''::text))),
    CONSTRAINT ad_changes_currency_check CHECK ((currency ~ '^([A-Z]{3})?$'::text)),
    CONSTRAINT ad_changes_level_check CHECK ((level = ANY (ARRAY['campaign'::text, 'adset'::text, 'ad'::text]))),
    CONSTRAINT ad_changes_mode_check CHECK ((mode = ANY (ARRAY['api'::text, 'manual'::text]))),
    CONSTRAINT ad_changes_origin_check CHECK ((origin = ANY (ARRAY['person'::text, 'watcher'::text]))),
    CONSTRAINT ad_changes_ref_check CHECK ((ref ~ '^[A-Za-z0-9_-]{1,40}$'::text)),
    CONSTRAINT ad_changes_state_check CHECK ((state = ANY (ARRAY['queued'::text, 'sent'::text, 'failed'::text, 'manual'::text])))
);

ALTER TABLE mkt.ad_changes FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE mkt.ad_changes IS 'resource=mkt.ad_control';
COMMENT ON COLUMN mkt.ad_changes.team_id IS 'đội của chiến dịch lúc ghi (mkt.campaigns.team_id) — trống = chỉ phạm vi all thấy';
ALTER TABLE mkt.ad_changes ADD CONSTRAINT ad_changes_pkey PRIMARY KEY (id);
CREATE INDEX idx_ad_changes_object ON mkt.ad_changes USING btree (tenant_id, channel, level, ref, created_at DESC);
CREATE INDEX idx_ad_changes_queued ON mkt.ad_changes USING btree (tenant_id, created_at) WHERE (state = 'queued'::text);
CREATE INDEX idx_ad_changes_unconfirmed ON mkt.ad_changes USING btree (tenant_id, created_at) WHERE ((state = ANY (ARRAY['sent'::text, 'manual'::text])) AND (confirmed_at IS NULL));
ALTER TABLE mkt.ad_changes ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON mkt.ad_changes USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('mkt.ad_control'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me)))
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('mkt.ad_control'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me)))
    ELSE false
END));
ALTER TABLE mkt.ad_changes ADD CONSTRAINT ad_changes_finding_id_fkey FOREIGN KEY (tenant_id, finding_id) REFERENCES mkt.ad_findings(tenant_id, id);
ALTER TABLE mkt.ad_changes ADD CONSTRAINT ad_changes_requested_by_fkey FOREIGN KEY (requested_by) REFERENCES core.users(id);
ALTER TABLE mkt.ad_changes ADD CONSTRAINT ad_changes_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE mkt.ad_changes TO barista_app;
GRANT UPDATE(state) ON TABLE mkt.ad_changes TO barista_app;
GRANT UPDATE(response) ON TABLE mkt.ad_changes TO barista_app;
GRANT UPDATE(error) ON TABLE mkt.ad_changes TO barista_app;
GRANT UPDATE(attempts) ON TABLE mkt.ad_changes TO barista_app;
GRANT UPDATE(executed_at) ON TABLE mkt.ad_changes TO barista_app;
GRANT UPDATE(confirmed_at) ON TABLE mkt.ad_changes TO barista_app;
GRANT UPDATE(checked_at) ON TABLE mkt.ad_changes TO barista_app;

-- ── mkt.ad_policy ──────────────────────────────────────────────────────────
CREATE TABLE mkt.ad_policy (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    settings jsonb DEFAULT '{}'::jsonb NOT NULL,
    last_watch_on date,
    updated_by uuid,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ad_policy_settings_check CHECK ((jsonb_typeof(settings) = 'object'::text))
);

ALTER TABLE mkt.ad_policy FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE mkt.ad_policy IS 'resource=mkt.ad_control';
ALTER TABLE mkt.ad_policy ADD CONSTRAINT ad_policy_pkey PRIMARY KEY (tenant_id);
ALTER TABLE mkt.ad_policy ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON mkt.ad_policy USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (( SELECT core.scope('mkt.ad_control'::text) AS scope) <> 'none'::text))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (( SELECT core.scope('mkt.ad_control'::text) AS scope) <> 'none'::text)));
ALTER TABLE mkt.ad_policy ADD CONSTRAINT ad_policy_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE mkt.ad_policy ADD CONSTRAINT ad_policy_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES core.users(id);
GRANT SELECT,INSERT ON TABLE mkt.ad_policy TO barista_app;
GRANT UPDATE(settings) ON TABLE mkt.ad_policy TO barista_app;
GRANT UPDATE(last_watch_on) ON TABLE mkt.ad_policy TO barista_app;
GRANT UPDATE(updated_by) ON TABLE mkt.ad_policy TO barista_app;
GRANT UPDATE(updated_at) ON TABLE mkt.ad_policy TO barista_app;

-- ── mkt.campaigns ──────────────────────────────────────────────────────────
CREATE TABLE mkt.campaigns (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    code text NOT NULL,
    name text NOT NULL,
    channel text NOT NULL,
    offering_id uuid,
    offering_code text DEFAULT ''::text NOT NULL,
    owner_id uuid NOT NULL,
    team_id uuid,
    budget_vnd bigint DEFAULT 0 NOT NULL,
    start_on date NOT NULL,
    end_on date,
    status text DEFAULT 'running'::text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    original_name text,
    plan_code text DEFAULT ''::text NOT NULL,
    CONSTRAINT campaigns_budget_vnd_check CHECK ((budget_vnd >= 0)),
    CONSTRAINT campaigns_channel_check CHECK ((channel = ANY (ARRAY['facebook'::text, 'google'::text, 'tiktok'::text, 'zalo'::text, 'event'::text, 'telesales'::text, 'other'::text]))),
    CONSTRAINT campaigns_check CHECK (((end_on IS NULL) OR (end_on >= start_on))),
    CONSTRAINT campaigns_code_check CHECK ((code ~ '^[A-Za-z0-9_-]{2,30}$'::text)),
    CONSTRAINT campaigns_name_check CHECK ((btrim(name) <> ''::text)),
    CONSTRAINT campaigns_original_name_check CHECK (((original_name IS NULL) OR (btrim(original_name) <> ''::text))),
    CONSTRAINT campaigns_plan_code_check CHECK ((plan_code ~ '^[A-Za-z0-9_-]{0,40}$'::text)),
    CONSTRAINT campaigns_status_check CHECK ((status = ANY (ARRAY['draft'::text, 'running'::text, 'paused'::text, 'ended'::text])))
);

ALTER TABLE mkt.campaigns FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE mkt.campaigns IS 'resource=mkt';
ALTER TABLE mkt.campaigns ADD CONSTRAINT campaigns_pkey PRIMARY KEY (id);
ALTER TABLE mkt.campaigns ADD CONSTRAINT campaigns_tenant_id_code_key UNIQUE (tenant_id, code);
ALTER TABLE mkt.campaigns ADD CONSTRAINT campaigns_tenant_id_id_key UNIQUE (tenant_id, id);
CREATE INDEX idx_campaigns_plan ON mkt.campaigns USING btree (tenant_id, plan_code) WHERE (plan_code <> ''::text);
ALTER TABLE mkt.campaigns ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON mkt.campaigns USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('mkt'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me)))
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('mkt'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((owner_id IS NOT NULL) AND (owner_id = ( SELECT core.me() AS me)))
    ELSE false
END));
ALTER TABLE mkt.campaigns ADD CONSTRAINT campaigns_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES core.users(id);
ALTER TABLE mkt.campaigns ADD CONSTRAINT campaigns_team_id_fkey FOREIGN KEY (tenant_id, team_id) REFERENCES core.teams(tenant_id, id);
ALTER TABLE mkt.campaigns ADD CONSTRAINT campaigns_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE mkt.campaigns TO barista_app;

-- ── mkt.ads ────────────────────────────────────────────────────────────────
CREATE TABLE mkt.ads (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    campaign_id uuid NOT NULL,
    code text NOT NULL,
    name text DEFAULT ''::text NOT NULL,
    adset_code text DEFAULT ''::text NOT NULL,
    adset_name text DEFAULT ''::text NOT NULL,
    title text DEFAULT ''::text NOT NULL,
    body text DEFAULT ''::text NOT NULL,
    media_type text DEFAULT ''::text NOT NULL,
    thumbnail_url text DEFAULT ''::text NOT NULL,
    video_url text DEFAULT ''::text NOT NULL,
    link_url text DEFAULT ''::text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ads_adset_code_check CHECK ((adset_code ~ '^[A-Za-z0-9_-]{0,40}$'::text)),
    CONSTRAINT ads_code_check CHECK ((code ~ '^[A-Za-z0-9_-]{1,40}$'::text)),
    CONSTRAINT ads_media_type_check CHECK ((media_type = ANY (ARRAY[''::text, 'image'::text, 'video'::text, 'carousel'::text, 'other'::text])))
);

ALTER TABLE mkt.ads FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE mkt.ads IS 'parent=mkt.campaigns';
ALTER TABLE mkt.ads ADD CONSTRAINT ads_pkey PRIMARY KEY (id);
ALTER TABLE mkt.ads ADD CONSTRAINT ads_tenant_id_code_key UNIQUE (tenant_id, code);
ALTER TABLE mkt.ads ADD CONSTRAINT ads_tenant_id_id_key UNIQUE (tenant_id, id);
CREATE INDEX idx_ads_campaign ON mkt.ads USING btree (tenant_id, campaign_id);
ALTER TABLE mkt.ads ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON mkt.ads USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM mkt.campaigns p
  WHERE (p.id = ads.campaign_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM mkt.campaigns p
  WHERE (p.id = ads.campaign_id)))));
ALTER TABLE mkt.ads ADD CONSTRAINT ads_campaign_id_fkey FOREIGN KEY (tenant_id, campaign_id) REFERENCES mkt.campaigns(tenant_id, id);
ALTER TABLE mkt.ads ADD CONSTRAINT ads_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE mkt.ads TO barista_app;

-- ── mkt.ad_days ────────────────────────────────────────────────────────────
CREATE TABLE mkt.ad_days (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    ad_id uuid NOT NULL,
    day date NOT NULL,
    amount_vnd numeric(20,4) DEFAULT 0 NOT NULL,
    amount_native numeric(20,4),
    currency_native text,
    fx_rate numeric(20,6),
    impressions bigint,
    clicks bigint,
    leads_platform integer,
    inbox integer,
    CONSTRAINT ad_days_amount_native_check CHECK ((amount_native >= (0)::numeric)),
    CONSTRAINT ad_days_amount_vnd_check CHECK ((amount_vnd >= (0)::numeric)),
    CONSTRAINT ad_days_clicks_check CHECK ((clicks >= 0)),
    CONSTRAINT ad_days_currency_native_check CHECK ((currency_native ~ '^[A-Z]{3}$'::text)),
    CONSTRAINT ad_days_fx_rate_check CHECK ((fx_rate > (0)::numeric)),
    CONSTRAINT ad_days_impressions_check CHECK ((impressions >= 0)),
    CONSTRAINT ad_days_inbox_check CHECK ((inbox >= 0)),
    CONSTRAINT ad_days_leads_platform_check CHECK ((leads_platform >= 0)),
    CONSTRAINT ad_days_native_complete CHECK (((amount_native IS NULL) = (currency_native IS NULL)))
);

ALTER TABLE mkt.ad_days FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE mkt.ad_days IS 'parent=mkt.ads';
ALTER TABLE mkt.ad_days ADD CONSTRAINT ad_days_ad_id_day_key UNIQUE (ad_id, day);
ALTER TABLE mkt.ad_days ADD CONSTRAINT ad_days_pkey PRIMARY KEY (id);
CREATE INDEX idx_ad_days_day ON mkt.ad_days USING btree (tenant_id, day);
ALTER TABLE mkt.ad_days ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON mkt.ad_days USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM mkt.ads p
  WHERE (p.id = ad_days.ad_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM mkt.ads p
  WHERE (p.id = ad_days.ad_id)))));
ALTER TABLE mkt.ad_days ADD CONSTRAINT ad_days_ad_id_fkey FOREIGN KEY (tenant_id, ad_id) REFERENCES mkt.ads(tenant_id, id);
ALTER TABLE mkt.ad_days ADD CONSTRAINT ad_days_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE mkt.ad_days TO barista_app;

-- ── mkt.cost_shares ────────────────────────────────────────────────────────
CREATE TABLE mkt.cost_shares (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    plan_code text DEFAULT ''::text NOT NULL,
    campaign_id uuid,
    team_id uuid,
    user_id uuid,
    share_bps integer NOT NULL,
    valid_from date NOT NULL,
    valid_to date,
    note text DEFAULT ''::text NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT cost_shares_dates CHECK (((valid_to IS NULL) OR (valid_to >= valid_from))),
    CONSTRAINT cost_shares_one_party CHECK (((team_id IS NOT NULL) <> (user_id IS NOT NULL))),
    CONSTRAINT cost_shares_one_scope CHECK (((plan_code <> ''::text) <> (campaign_id IS NOT NULL))),
    CONSTRAINT cost_shares_plan_code_check CHECK ((plan_code ~ '^[A-Za-z0-9_-]{0,40}$'::text)),
    CONSTRAINT cost_shares_share_bps_check CHECK (((share_bps >= 1) AND (share_bps <= 10000)))
);

ALTER TABLE mkt.cost_shares FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE mkt.cost_shares IS 'resource=mkt';
ALTER TABLE mkt.cost_shares ADD CONSTRAINT cost_shares_pkey PRIMARY KEY (id);
CREATE INDEX idx_cost_shares_campaign ON mkt.cost_shares USING btree (tenant_id, campaign_id) WHERE (campaign_id IS NOT NULL);
CREATE INDEX idx_cost_shares_plan ON mkt.cost_shares USING btree (tenant_id, plan_code) WHERE (plan_code <> ''::text);
ALTER TABLE mkt.cost_shares ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON mkt.cost_shares USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('mkt'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me)))
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('mkt'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me)))
    ELSE false
END));
ALTER TABLE mkt.cost_shares ADD CONSTRAINT cost_shares_campaign_id_fkey FOREIGN KEY (tenant_id, campaign_id) REFERENCES mkt.campaigns(tenant_id, id);
ALTER TABLE mkt.cost_shares ADD CONSTRAINT cost_shares_created_by_fkey FOREIGN KEY (created_by) REFERENCES core.users(id);
ALTER TABLE mkt.cost_shares ADD CONSTRAINT cost_shares_team_id_fkey FOREIGN KEY (tenant_id, team_id) REFERENCES core.teams(tenant_id, id);
ALTER TABLE mkt.cost_shares ADD CONSTRAINT cost_shares_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE mkt.cost_shares ADD CONSTRAINT cost_shares_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id);
GRANT SELECT,INSERT,UPDATE ON TABLE mkt.cost_shares TO barista_app;

-- ── mkt.coverage ───────────────────────────────────────────────────────────
CREATE TABLE mkt.coverage (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    spend_reliable_from date,
    lead_reliable_from date,
    spend_complete_through date,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);

ALTER TABLE mkt.coverage FORCE ROW LEVEL SECURITY;
ALTER TABLE mkt.coverage ADD CONSTRAINT coverage_pkey PRIMARY KEY (tenant_id);
ALTER TABLE mkt.coverage ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON mkt.coverage AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON mkt.coverage USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE mkt.coverage ADD CONSTRAINT coverage_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE mkt.coverage TO barista_app;

-- ── mkt.spend ──────────────────────────────────────────────────────────────
CREATE TABLE mkt.spend (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    campaign_id uuid NOT NULL,
    day date NOT NULL,
    amount_vnd bigint NOT NULL,
    leads_platform integer DEFAULT 0 NOT NULL,
    impressions bigint,
    clicks bigint,
    amount_native numeric(20,4),
    currency_native text,
    fx_rate numeric(20,6),
    fx_source text DEFAULT ''::text NOT NULL,
    inbox integer,
    CONSTRAINT spend_amount_native_check CHECK ((amount_native >= (0)::numeric)),
    CONSTRAINT spend_amount_vnd_check CHECK ((amount_vnd >= 0)),
    CONSTRAINT spend_clicks_check CHECK ((clicks >= 0)),
    CONSTRAINT spend_currency_native_check CHECK ((currency_native ~ '^[A-Z]{3}$'::text)),
    CONSTRAINT spend_fx_rate_check CHECK ((fx_rate > (0)::numeric)),
    CONSTRAINT spend_impressions_check CHECK ((impressions >= 0)),
    CONSTRAINT spend_inbox_check CHECK ((inbox >= 0)),
    CONSTRAINT spend_leads_platform_check CHECK ((leads_platform >= 0)),
    CONSTRAINT spend_native_complete CHECK (((amount_native IS NULL) = (currency_native IS NULL)))
);

ALTER TABLE mkt.spend FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE mkt.spend IS 'parent=mkt.campaigns';
ALTER TABLE mkt.spend ADD CONSTRAINT spend_campaign_id_day_key UNIQUE (campaign_id, day);
ALTER TABLE mkt.spend ADD CONSTRAINT spend_pkey PRIMARY KEY (id);
ALTER TABLE mkt.spend ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON mkt.spend USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM mkt.campaigns p
  WHERE (p.id = spend.campaign_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM mkt.campaigns p
  WHERE (p.id = spend.campaign_id)))));
ALTER TABLE mkt.spend ADD CONSTRAINT spend_campaign_id_fkey FOREIGN KEY (tenant_id, campaign_id) REFERENCES mkt.campaigns(tenant_id, id) ON DELETE CASCADE;
ALTER TABLE mkt.spend ADD CONSTRAINT spend_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE mkt.spend TO barista_app;
