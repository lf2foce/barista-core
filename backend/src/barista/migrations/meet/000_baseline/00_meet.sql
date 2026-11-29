-- module: meet
-- BẢN GỐC (ADR 0269 mục C): trạng thái schema của module sau toàn bộ chuỗi migration trước đó — sinh từ DB đã migrate, đã so khớp
-- với chuỗi cũ (scripts/schema_compare.py). Lịch sử + lý do từng thay đổi: docs/migrations-history.md. Thay đổi mới = file NNN_*.sql mới.
SET LOCAL check_function_bodies = off;

CREATE SCHEMA meet;
GRANT USAGE ON SCHEMA meet TO barista_app;

-- ── Hàm ──────────────────────────────────────────────────────────────────────

CREATE FUNCTION meet.link_call() RETURNS uuid
    LANGUAGE sql STABLE SECURITY DEFINER
    SET search_path TO 'pg_catalog'
    AS $$
 SELECT i.call_id FROM meet.invites i WHERE i.id = core.link_ref() AND i.tenant_id = core.tenant() AND i.revoked_at IS NULL
$$;
REVOKE ALL ON FUNCTION meet.link_call() FROM PUBLIC;
GRANT ALL ON FUNCTION meet.link_call() TO barista_app;

CREATE FUNCTION meet.my_seat(c uuid) RETURNS text
    LANGUAGE sql STABLE
    AS $$
 SELECT s.seat FROM meet.seats s
 WHERE s.call_id = c AND ((core.link_ref() IS NULL AND s.user_id = core.me()) OR (core.link_ref() IS NOT NULL AND s.invite_id = core.link_ref()))
$$;

CREATE FUNCTION meet.wake() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
 IF TG_TABLE_NAME = 'calls' THEN
  PERFORM pg_notify('barista_signal', 'meet:' || NEW.tenant_id::text || ':' || NEW.id::text);
 ELSE
  PERFORM pg_notify('barista_signal', 'meet:' || NEW.tenant_id::text || ':' || NEW.call_id::text);
 END IF;
 RETURN NEW;
END $$;

CREATE FUNCTION meet.wake_seat() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
 IF TG_OP = 'DELETE' THEN
  PERFORM pg_notify('barista_signal', 'meet:' || OLD.tenant_id::text || ':' || OLD.call_id::text);
  RETURN OLD;
 END IF;
 PERFORM pg_notify('barista_signal', 'meet:' || NEW.tenant_id::text || ':' || NEW.call_id::text);
 RETURN NEW;
END $$;

-- ── meet.calls ─────────────────────────────────────────────────────────────
CREATE TABLE meet.calls (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    subject_kind text NOT NULL,
    subject_id uuid NOT NULL,
    title text NOT NULL,
    provider text DEFAULT 'external'::text NOT NULL,
    join_url text NOT NULL,
    status text DEFAULT 'active'::text NOT NULL,
    started_by uuid NOT NULL,
    started_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    ended_at timestamp with time zone,
    ended_by uuid,
    end_reason text,
    confirmed_by uuid,
    confirmed_at timestamp with time zone,
    confirmed_user_ids uuid[] DEFAULT '{}'::uuid[] NOT NULL,
    confirmed_others text DEFAULT ''::text NOT NULL,
    confirmed_note text DEFAULT ''::text NOT NULL,
    CONSTRAINT calls_check CHECK (((status = 'ended'::text) = (ended_at IS NOT NULL))),
    CONSTRAINT calls_check1 CHECK (((status = 'ended'::text) = (end_reason IS NOT NULL))),
    CONSTRAINT calls_check2 CHECK (((confirmed_at IS NULL) OR (status = 'ended'::text))),
    CONSTRAINT calls_check3 CHECK (((confirmed_at IS NULL) = (confirmed_by IS NULL))),
    CONSTRAINT calls_end_reason_check CHECK ((end_reason = ANY (ARRAY['person'::text, 'stale'::text]))),
    CONSTRAINT calls_join_url_check CHECK (
CASE
    WHEN (provider = 'direct'::text) THEN (join_url = ''::text)
    ELSE (join_url ~ '^https://'::text)
END),
    CONSTRAINT calls_provider_check CHECK ((provider = ANY (ARRAY['external'::text, 'direct'::text]))),
    CONSTRAINT calls_status_check CHECK ((status = ANY (ARRAY['active'::text, 'ended'::text]))),
    CONSTRAINT calls_title_check CHECK ((btrim(title) <> ''::text))
);

ALTER TABLE meet.calls FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE meet.calls IS 'resource=meet';
ALTER TABLE meet.calls ADD CONSTRAINT calls_pkey PRIMARY KEY (id);
ALTER TABLE meet.calls ADD CONSTRAINT calls_tenant_id_id_key UNIQUE (tenant_id, id);
CREATE UNIQUE INDEX calls_one_active ON meet.calls USING btree (tenant_id, subject_kind, subject_id) WHERE (status = 'active'::text);
CREATE INDEX calls_stale ON meet.calls USING btree (started_at) WHERE (status = 'active'::text);
CREATE INDEX calls_subject ON meet.calls USING btree (tenant_id, subject_kind, subject_id, started_at DESC);
ALTER TABLE meet.calls ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_link ON meet.calls FOR SELECT USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (( SELECT core.link_ref() AS link_ref) IS NOT NULL) AND (id = ( SELECT meet.link_call() AS link_call))));
CREATE POLICY p_no_link ON meet.calls AS RESTRICTIVE FOR SELECT USING (((( SELECT core.link_ref() AS link_ref) IS NULL) OR (id = ( SELECT meet.link_call() AS link_call))));
CREATE POLICY p_subject ON meet.calls USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (COALESCE((NOT (subject_kind = ANY (( SELECT core.kinds_off() AS kinds_off)::text[]))), true) AND core.subject_visible(subject_kind, subject_id)))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (COALESCE((NOT (subject_kind = ANY (( SELECT core.kinds_off() AS kinds_off)::text[]))), true) AND core.subject_visible(subject_kind, subject_id))));
CREATE POLICY p_system ON meet.calls USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND ( SELECT core.is_system() AS is_system))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND ( SELECT core.is_system() AS is_system)));
CREATE TRIGGER calls_wake AFTER UPDATE OF status ON meet.calls FOR EACH ROW WHEN (((new.provider = 'direct'::text) AND (old.status IS DISTINCT FROM new.status))) EXECUTE FUNCTION meet.wake();
ALTER TABLE meet.calls ADD CONSTRAINT calls_confirmed_by_fkey FOREIGN KEY (confirmed_by) REFERENCES core.users(id);
ALTER TABLE meet.calls ADD CONSTRAINT calls_ended_by_fkey FOREIGN KEY (ended_by) REFERENCES core.users(id);
ALTER TABLE meet.calls ADD CONSTRAINT calls_started_by_fkey FOREIGN KEY (started_by) REFERENCES core.users(id);
ALTER TABLE meet.calls ADD CONSTRAINT calls_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE meet.calls TO barista_app;
GRANT UPDATE(status) ON TABLE meet.calls TO barista_app;
GRANT UPDATE(ended_at) ON TABLE meet.calls TO barista_app;
GRANT UPDATE(ended_by) ON TABLE meet.calls TO barista_app;
GRANT UPDATE(end_reason) ON TABLE meet.calls TO barista_app;
GRANT UPDATE(confirmed_by) ON TABLE meet.calls TO barista_app;
GRANT UPDATE(confirmed_at) ON TABLE meet.calls TO barista_app;
GRANT UPDATE(confirmed_user_ids) ON TABLE meet.calls TO barista_app;
GRANT UPDATE(confirmed_others) ON TABLE meet.calls TO barista_app;
GRANT UPDATE(confirmed_note) ON TABLE meet.calls TO barista_app;

-- ── meet.invites ───────────────────────────────────────────────────────────
CREATE TABLE meet.invites (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    call_id uuid NOT NULL,
    name text NOT NULL,
    party_id uuid,
    created_by uuid NOT NULL,
    created_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    revoked_at timestamp with time zone,
    adult_declared boolean DEFAULT false NOT NULL,
    CONSTRAINT invites_check CHECK (((party_id IS NOT NULL) OR adult_declared)),
    CONSTRAINT invites_name_check CHECK (((btrim(name) <> ''::text) AND (length(name) <= 120)))
);

ALTER TABLE meet.invites FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE meet.invites IS 'parent=meet.calls';
ALTER TABLE meet.invites ADD CONSTRAINT invites_pkey PRIMARY KEY (id);
ALTER TABLE meet.invites ADD CONSTRAINT invites_tenant_id_id_key UNIQUE (tenant_id, id);
CREATE UNIQUE INDEX invites_one_open ON meet.invites USING btree (call_id) WHERE (revoked_at IS NULL);
ALTER TABLE meet.invites ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_link_self ON meet.invites AS RESTRICTIVE FOR SELECT USING (((( SELECT core.link_ref() AS link_ref) IS NULL) OR (id = ( SELECT core.link_ref() AS link_ref))));
CREATE POLICY p_scope ON meet.invites USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM meet.calls p
  WHERE (p.id = invites.call_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM meet.calls p
  WHERE (p.id = invites.call_id)))));
CREATE TRIGGER invites_wake AFTER UPDATE OF revoked_at ON meet.invites FOR EACH ROW EXECUTE FUNCTION meet.wake_seat();
ALTER TABLE meet.invites ADD CONSTRAINT invites_call_id_fkey FOREIGN KEY (tenant_id, call_id) REFERENCES meet.calls(tenant_id, id) ON DELETE CASCADE;
ALTER TABLE meet.invites ADD CONSTRAINT invites_created_by_fkey FOREIGN KEY (created_by) REFERENCES core.users(id);
ALTER TABLE meet.invites ADD CONSTRAINT invites_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE meet.invites TO barista_app;
GRANT UPDATE(revoked_at) ON TABLE meet.invites TO barista_app;

-- ── meet.presence ──────────────────────────────────────────────────────────
CREATE TABLE meet.presence (
    id bigint NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    call_id uuid NOT NULL,
    seat text,
    user_id uuid,
    invite_id uuid,
    event text NOT NULL,
    source text NOT NULL,
    detail text DEFAULT ''::text NOT NULL,
    client_at timestamp with time zone,
    at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    CONSTRAINT presence_detail_check CHECK ((length(detail) <= 40)),
    CONSTRAINT presence_seat_check CHECK ((seat = ANY (ARRAY['a'::text, 'b'::text]))),
    CONSTRAINT presence_stream_check CHECK (
CASE source
    WHEN 'click'::text THEN ((event = ANY (ARRAY['join'::text, 'leave'::text])) AND (seat IS NULL) AND (user_id IS NOT NULL) AND (invite_id IS NULL) AND (detail = ''::text) AND (client_at IS NULL))
    WHEN 'client'::text THEN ((event = ANY (ARRAY['connected'::text, 'disconnected'::text, 'ended'::text])) AND (seat IS NOT NULL) AND ((user_id IS NULL) <> (invite_id IS NULL)))
    ELSE false
END)
);

ALTER TABLE meet.presence FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE meet.presence IS 'parent=meet.calls';
ALTER TABLE meet.presence ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME meet.presence_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);
ALTER TABLE meet.presence ADD CONSTRAINT presence_pkey PRIMARY KEY (id);
CREATE INDEX presence_call ON meet.presence USING btree (call_id, source, id);
ALTER TABLE meet.presence ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON meet.presence USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM meet.calls p
  WHERE (p.id = presence.call_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM meet.calls p
  WHERE (p.id = presence.call_id)))));
CREATE POLICY p_self ON meet.presence AS RESTRICTIVE FOR INSERT WITH CHECK (
CASE
    WHEN (source = 'click'::text) THEN ((( SELECT core.link_ref() AS link_ref) IS NULL) AND (user_id = ( SELECT core.me() AS me)))
    WHEN (( SELECT core.link_ref() AS link_ref) IS NULL) THEN ((seat = meet.my_seat(call_id)) AND (user_id = ( SELECT core.me() AS me)) AND (invite_id IS NULL))
    ELSE ((seat = meet.my_seat(call_id)) AND (invite_id = ( SELECT core.link_ref() AS link_ref)) AND (user_id IS NULL))
END);
ALTER TABLE meet.presence ADD CONSTRAINT presence_call_id_fkey FOREIGN KEY (tenant_id, call_id) REFERENCES meet.calls(tenant_id, id) ON DELETE CASCADE;
ALTER TABLE meet.presence ADD CONSTRAINT presence_invite_id_fkey FOREIGN KEY (tenant_id, invite_id) REFERENCES meet.invites(tenant_id, id);
ALTER TABLE meet.presence ADD CONSTRAINT presence_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE meet.presence ADD CONSTRAINT presence_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id);
GRANT SELECT,INSERT ON TABLE meet.presence TO barista_app;

-- ── meet.seats ─────────────────────────────────────────────────────────────
CREATE TABLE meet.seats (
    call_id uuid NOT NULL,
    seat text NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    user_id uuid,
    invite_id uuid,
    taken_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    CONSTRAINT seats_check CHECK (((user_id IS NULL) <> (invite_id IS NULL))),
    CONSTRAINT seats_check1 CHECK (((seat = 'b'::text) OR (invite_id IS NULL))),
    CONSTRAINT seats_seat_check CHECK ((seat = ANY (ARRAY['a'::text, 'b'::text])))
);

ALTER TABLE meet.seats FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE meet.seats IS 'parent=meet.calls';
ALTER TABLE meet.seats ADD CONSTRAINT seats_call_id_invite_id_key UNIQUE (call_id, invite_id);
ALTER TABLE meet.seats ADD CONSTRAINT seats_call_id_user_id_key UNIQUE (call_id, user_id);
ALTER TABLE meet.seats ADD CONSTRAINT seats_pkey PRIMARY KEY (call_id, seat);
ALTER TABLE meet.seats ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_free ON meet.seats AS RESTRICTIVE FOR DELETE USING (((seat = 'b'::text) AND ((invite_id IS NOT NULL) OR (meet.my_seat(call_id) = 'a'::text))));
CREATE POLICY p_scope ON meet.seats USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM meet.calls p
  WHERE (p.id = seats.call_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM meet.calls p
  WHERE (p.id = seats.call_id)))));
CREATE POLICY p_take ON meet.seats AS RESTRICTIVE FOR INSERT WITH CHECK (((( SELECT core.me() AS me) IS NOT NULL) AND
CASE
    WHEN (seat = 'a'::text) THEN (user_id = ( SELECT core.me() AS me))
    ELSE (meet.my_seat(call_id) = 'a'::text)
END));
CREATE TRIGGER seats_wake AFTER INSERT OR DELETE ON meet.seats FOR EACH ROW EXECUTE FUNCTION meet.wake_seat();
ALTER TABLE meet.seats ADD CONSTRAINT seats_call_id_fkey FOREIGN KEY (tenant_id, call_id) REFERENCES meet.calls(tenant_id, id) ON DELETE CASCADE;
ALTER TABLE meet.seats ADD CONSTRAINT seats_invite_id_fkey FOREIGN KEY (tenant_id, invite_id) REFERENCES meet.invites(tenant_id, id);
ALTER TABLE meet.seats ADD CONSTRAINT seats_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE meet.seats ADD CONSTRAINT seats_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id);
GRANT SELECT,INSERT,DELETE ON TABLE meet.seats TO barista_app;

-- ── meet.settings ──────────────────────────────────────────────────────────
CREATE TABLE meet.settings (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    room_url text DEFAULT ''::text NOT NULL,
    updated_by uuid,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT settings_room_url_check CHECK (((room_url = ''::text) OR (room_url ~ '^https://'::text)))
);

ALTER TABLE meet.settings FORCE ROW LEVEL SECURITY;
ALTER TABLE meet.settings ADD CONSTRAINT settings_pkey PRIMARY KEY (tenant_id);
ALTER TABLE meet.settings ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON meet.settings AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON meet.settings USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE meet.settings ADD CONSTRAINT settings_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE meet.settings ADD CONSTRAINT settings_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES core.users(id);
GRANT SELECT,INSERT ON TABLE meet.settings TO barista_app;
GRANT UPDATE(room_url) ON TABLE meet.settings TO barista_app;
GRANT UPDATE(updated_by) ON TABLE meet.settings TO barista_app;
GRANT UPDATE(updated_at) ON TABLE meet.settings TO barista_app;

-- ── meet.signals ───────────────────────────────────────────────────────────
CREATE TABLE meet.signals (
    id bigint NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    call_id uuid NOT NULL,
    from_seat text NOT NULL,
    to_user uuid,
    to_invite uuid,
    kind text NOT NULL,
    body jsonb NOT NULL,
    at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    CONSTRAINT signals_body_check CHECK (((jsonb_typeof(body) = 'object'::text) AND (octet_length((body)::text) <= 16000))),
    CONSTRAINT signals_check CHECK (((to_user IS NULL) <> (to_invite IS NULL))),
    CONSTRAINT signals_from_seat_check CHECK ((from_seat = ANY (ARRAY['a'::text, 'b'::text]))),
    CONSTRAINT signals_kind_check CHECK ((kind = ANY (ARRAY['hello'::text, 'description'::text, 'candidate'::text, 'bye'::text])))
);

ALTER TABLE meet.signals FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE meet.signals IS 'parent=meet.calls';
ALTER TABLE meet.signals ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME meet.signals_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);
ALTER TABLE meet.signals ADD CONSTRAINT signals_pkey PRIMARY KEY (id);
CREATE INDEX signals_age ON meet.signals USING btree (at);
CREATE INDEX signals_inbox ON meet.signals USING btree (call_id, id);
ALTER TABLE meet.signals ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_inbox ON meet.signals AS RESTRICTIVE FOR SELECT USING ((( SELECT core.is_system() AS is_system) OR ((( SELECT core.link_ref() AS link_ref) IS NULL) AND (to_user = ( SELECT core.me() AS me))) OR ((( SELECT core.link_ref() AS link_ref) IS NOT NULL) AND (to_invite = ( SELECT core.link_ref() AS link_ref)))));
CREATE POLICY p_scope ON meet.signals USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM meet.calls p
  WHERE (p.id = signals.call_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM meet.calls p
  WHERE (p.id = signals.call_id)))));
CREATE POLICY p_sender ON meet.signals AS RESTRICTIVE FOR INSERT WITH CHECK (((from_seat = meet.my_seat(call_id)) AND (EXISTS ( SELECT 1
   FROM meet.seats s
  WHERE ((s.call_id = signals.call_id) AND (s.seat <> signals.from_seat) AND ((s.user_id = signals.to_user) OR (s.invite_id = signals.to_invite)))))));
CREATE TRIGGER signals_wake AFTER INSERT ON meet.signals FOR EACH ROW EXECUTE FUNCTION meet.wake();
ALTER TABLE meet.signals ADD CONSTRAINT signals_call_id_fkey FOREIGN KEY (tenant_id, call_id) REFERENCES meet.calls(tenant_id, id) ON DELETE CASCADE;
ALTER TABLE meet.signals ADD CONSTRAINT signals_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE meet.signals ADD CONSTRAINT signals_to_invite_fkey FOREIGN KEY (tenant_id, to_invite) REFERENCES meet.invites(tenant_id, id);
ALTER TABLE meet.signals ADD CONSTRAINT signals_to_user_fkey FOREIGN KEY (to_user) REFERENCES core.users(id);
GRANT SELECT,INSERT,DELETE ON TABLE meet.signals TO barista_app;
