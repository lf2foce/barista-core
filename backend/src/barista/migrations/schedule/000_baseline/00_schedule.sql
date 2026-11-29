-- module: schedule
-- BẢN GỐC (ADR 0269 mục C): trạng thái schema của module sau toàn bộ chuỗi migration trước đó — sinh từ DB đã migrate, đã so khớp
-- với chuỗi cũ (scripts/schema_compare.py). Lịch sử + lý do từng thay đổi: docs/migrations-history.md. Thay đổi mới = file NNN_*.sql mới.
SET LOCAL check_function_bodies = off;

CREATE SCHEMA schedule;
GRANT USAGE ON SCHEMA schedule TO barista_app;

-- ── Hàm ──────────────────────────────────────────────────────────────────────

CREATE FUNCTION schedule.blocks(rids uuid[], uids uuid[], span tstzrange, except_event uuid) RETURNS TABLE(event_id uuid, starts_at timestamp with time zone, ends_at timestamp with time zone, resource_id uuid, user_id uuid, hard boolean, rsvp text)
    LANGUAGE sql STABLE SECURITY DEFINER
    SET search_path TO 'pg_catalog'
    AS $$
 SELECT b.event_id, lower(b.during), upper(b.during), b.resource_id, b.user_id, true, NULL::text FROM schedule.bookings b
 WHERE core.scope('schedule') <> 'none' AND b.tenant_id = core.tenant() AND b.active AND b.during && span AND b.event_id IS DISTINCT FROM except_event
   AND (b.resource_id = ANY(rids) OR b.user_id = ANY(uids))
 UNION ALL
 SELECT a.event_id, e.starts_at, e.ends_at, NULL::uuid, a.user_id, false, a.rsvp FROM schedule.attendees a
 JOIN schedule.events e ON e.tenant_id = a.tenant_id AND e.id = a.event_id
 WHERE core.scope('schedule') <> 'none' AND a.tenant_id = core.tenant() AND e.status <> 'cancelled' AND a.rsvp <> 'declined' AND a.user_id = ANY(uids)
   AND tstzrange(e.starts_at, e.ends_at) && span AND e.id IS DISTINCT FROM except_event
$$;

CREATE FUNCTION schedule.busy(ids uuid[], span tstzrange, except_event uuid) RETURNS SETOF uuid
    LANGUAGE sql STABLE SECURITY DEFINER
    SET search_path TO 'pg_catalog'
    AS $$
 SELECT r.id FROM schedule.resources r
 WHERE core.scope('schedule') <> 'none' AND r.tenant_id = core.tenant() AND r.id = ANY(ids)
   AND schedule.load_of(r.tenant_id, r.id, span, except_event, NULL) >= r.slots
$$;

CREATE FUNCTION schedule.busy_span(event uuid) RETURNS tstzrange
    LANGUAGE sql STABLE SECURITY DEFINER
    SET search_path TO 'pg_catalog'
    AS $$
 SELECT tstzrange(e.starts_at, e.ends_at) FROM schedule.events e
 WHERE core.scope('schedule') <> 'none' AND e.tenant_id = core.tenant() AND e.id = event AND e.status <> 'cancelled'
$$;

CREATE FUNCTION schedule.fill_booking() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog'
    AS $$
DECLARE e RECORD; r RECORD;
BEGIN
 SELECT starts_at, ends_at, status, team_id INTO e FROM schedule.events WHERE tenant_id = NEW.tenant_id AND id = NEW.event_id;
 SELECT name, user_id, slots INTO r FROM schedule.resources WHERE tenant_id = NEW.tenant_id AND id = NEW.resource_id;
 IF e IS NULL OR r IS NULL THEN RAISE EXCEPTION 'Không thấy sự kiện / nguồn lực của dòng đặt lịch' USING ERRCODE = 'foreign_key_violation'; END IF;
 NEW.during := tstzrange(e.starts_at, e.ends_at);
 NEW.active := e.status <> 'cancelled' AND NEW.released_at IS NULL;
 NEW.team_id := e.team_id;
 NEW.resource_name := r.name;
 NEW.user_id := r.user_id;
 NEW.shared := r.slots > 1;
 RETURN NEW;
END $$;

CREATE FUNCTION schedule.guard_slots() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog'
    AS $$
DECLARE cap INT;
BEGIN
 IF NOT NEW.active OR NOT NEW.shared THEN RETURN NEW; END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended('schedule.resource:' || NEW.resource_id::text, 0));
 SELECT slots INTO cap FROM schedule.resources WHERE tenant_id = NEW.tenant_id AND id = NEW.resource_id;
 IF schedule.load_of(NEW.tenant_id, NEW.resource_id, NEW.during, NULL, NEW.id) >= coalesce(cap, 1) THEN
  RAISE EXCEPTION 'Nguồn lực đã đủ lượt trong khoảng giờ này' USING ERRCODE = 'exclusion_violation';
 END IF;
 RETURN NEW;
END $$;

CREATE FUNCTION schedule.i_am_on(event uuid) RETURNS boolean
    LANGUAGE sql STABLE SECURITY DEFINER
    SET search_path TO 'pg_catalog'
    AS $$
 SELECT core.me() IS NOT NULL AND core.scope('schedule') <> 'none' AND EXISTS (
   SELECT 1 FROM schedule.bookings b WHERE b.tenant_id = core.tenant() AND b.event_id = event AND b.user_id = core.me() AND b.released_at IS NULL)
$$;

CREATE FUNCTION schedule.i_attend(event uuid) RETURNS boolean
    LANGUAGE sql STABLE SECURITY DEFINER
    SET search_path TO 'pg_catalog'
    AS $$
 SELECT core.me() IS NOT NULL AND EXISTS (
   SELECT 1 FROM schedule.attendees a WHERE a.tenant_id = core.tenant() AND a.event_id = event AND a.user_id = core.me())
$$;

CREATE FUNCTION schedule.kind_usage() RETURNS TABLE(kind text, used bigint)
    LANGUAGE sql STABLE SECURITY DEFINER
    SET search_path TO 'pg_catalog'
    AS $$
    SELECT e.kind, count(*) FROM schedule.events e WHERE e.tenant_id = core.tenant() AND e.status <> 'cancelled' GROUP BY e.kind
$$;
REVOKE ALL ON FUNCTION schedule.kind_usage() FROM PUBLIC;
GRANT ALL ON FUNCTION schedule.kind_usage() TO barista_app;

CREATE FUNCTION schedule.load(rid uuid, span tstzrange, except_event uuid, except_booking uuid) RETURNS integer
    LANGUAGE sql STABLE SECURITY DEFINER
    SET search_path TO 'pg_catalog'
    AS $$
 SELECT CASE WHEN core.scope('schedule') <> 'none' THEN schedule.load_of(core.tenant(), rid, span, except_event, except_booking) ELSE 0 END
$$;

CREATE FUNCTION schedule.load_of(tenant uuid, rid uuid, span tstzrange, except_event uuid, except_booking uuid) RETURNS integer
    LANGUAGE sql STABLE SECURITY DEFINER
    SET search_path TO 'pg_catalog'
    AS $$
 WITH b AS (SELECT during FROM schedule.bookings WHERE tenant_id = tenant AND resource_id = rid AND active AND during && span
              AND event_id IS DISTINCT FROM except_event AND id IS DISTINCT FROM except_booking)
 SELECT coalesce(max((SELECT count(*) FROM b b2 WHERE b2.during @> p.t)), 0)::int
 FROM (SELECT lower(span) AS t UNION SELECT lower(during) FROM b WHERE lower(during) > lower(span)) p
$$;

CREATE FUNCTION schedule.on_detail_resource(event uuid) RETURNS boolean
    LANGUAGE sql STABLE SECURITY DEFINER
    SET search_path TO 'pg_catalog'
    AS $$
 SELECT core.scope('schedule.details') IN ('unit', 'team', 'all') AND EXISTS (
   SELECT 1 FROM schedule.bookings b JOIN schedule.resources r ON r.tenant_id = b.tenant_id AND r.id = b.resource_id
   WHERE b.tenant_id = core.tenant() AND b.event_id = event AND b.released_at IS NULL AND core.can_see('schedule.details', NULL, r.team_id))
$$;

CREATE FUNCTION schedule.sync_bookings() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog'
    AS $$
DECLARE b RECORD;
BEGIN
 FOR b IN SELECT id FROM schedule.bookings WHERE tenant_id = NEW.tenant_id AND event_id = NEW.id AND released_at IS NULL ORDER BY resource_id LOOP
  UPDATE schedule.bookings SET during = tstzrange(NEW.starts_at, NEW.ends_at), active = NEW.status <> 'cancelled', team_id = NEW.team_id WHERE id = b.id;
 END LOOP;
 RETURN NEW;
END $$;

CREATE FUNCTION schedule.sync_resource() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog'
    AS $$
BEGIN
 UPDATE schedule.bookings SET resource_name = NEW.name, user_id = NEW.user_id WHERE tenant_id = NEW.tenant_id AND resource_id = NEW.id AND released_at IS NULL;
 IF NEW.slots IS DISTINCT FROM OLD.slots THEN
  UPDATE schedule.bookings SET shared = NEW.slots > 1
  WHERE tenant_id = NEW.tenant_id AND resource_id = NEW.id AND released_at IS NULL AND upper(during) > now() AND shared IS DISTINCT FROM (NEW.slots > 1);
 END IF;
 RETURN NEW;
END $$;

CREATE FUNCTION schedule.upcoming_count() RETURNS bigint
    LANGUAGE sql STABLE SECURITY DEFINER
    SET search_path TO 'pg_catalog'
    AS $$
 SELECT count(*) FROM schedule.events WHERE core.scope('schedule') <> 'none' AND tenant_id = core.tenant() AND status = 'booked' AND ends_at > now()
$$;

-- ── schedule.kinds ─────────────────────────────────────────────────────────
CREATE TABLE schedule.kinds (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    key text NOT NULL,
    label text NOT NULL,
    active boolean DEFAULT true NOT NULL,
    sort integer DEFAULT 100 NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    tone text DEFAULT ''::text NOT NULL,
    CONSTRAINT kinds_key_check CHECK ((key ~ '^[a-z][a-z0-9_]{0,39}$'::text)),
    CONSTRAINT kinds_label_check CHECK (((btrim(label) <> ''::text) AND (length(label) <= 80))),
    CONSTRAINT kinds_tone_check CHECK ((tone = ANY (ARRAY[''::text, 'blue'::text, 'green'::text, 'orange'::text, 'red'::text, 'purple'::text, 'teal'::text, 'pink'::text, 'indigo'::text, 'gray'::text])))
);

ALTER TABLE schedule.kinds FORCE ROW LEVEL SECURITY;
ALTER TABLE schedule.kinds ADD CONSTRAINT kinds_pkey PRIMARY KEY (id);
ALTER TABLE schedule.kinds ADD CONSTRAINT kinds_tenant_id_key_key UNIQUE (tenant_id, key);
ALTER TABLE schedule.kinds ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON schedule.kinds AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON schedule.kinds USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
GRANT SELECT,INSERT,UPDATE ON TABLE schedule.kinds TO barista_app;

-- ── schedule.resources ─────────────────────────────────────────────────────
CREATE TABLE schedule.resources (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    name text NOT NULL,
    nature text NOT NULL,
    kind text NOT NULL,
    tags text[] DEFAULT '{}'::text[] NOT NULL,
    capacity integer DEFAULT 1 NOT NULL,
    team_id uuid,
    user_id uuid,
    party_id uuid,
    active boolean DEFAULT true NOT NULL,
    note text DEFAULT ''::text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    slots integer DEFAULT 1 NOT NULL,
    CONSTRAINT resources_capacity_check CHECK ((capacity >= 1)),
    CONSTRAINT resources_check CHECK (((nature = 'person'::text) OR ((user_id IS NULL) AND (party_id IS NULL)))),
    CONSTRAINT resources_kind_check CHECK (((btrim(kind) <> ''::text) AND (kind = lower(btrim(kind))))),
    CONSTRAINT resources_name_check CHECK ((btrim(name) <> ''::text)),
    CONSTRAINT resources_nature_check CHECK ((nature = ANY (ARRAY['person'::text, 'thing'::text]))),
    CONSTRAINT resources_slots_check CHECK (((slots >= 1) AND (slots <= 10000)))
);

ALTER TABLE schedule.resources FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE schedule.resources IS 'resource=schedule';
ALTER TABLE schedule.resources ADD CONSTRAINT resources_pkey PRIMARY KEY (id);
ALTER TABLE schedule.resources ADD CONSTRAINT resources_tenant_id_id_key UNIQUE (tenant_id, id);
CREATE INDEX idx_resources_tags ON schedule.resources USING gin (tags);
CREATE UNIQUE INDEX uq_resources_party ON schedule.resources USING btree (tenant_id, party_id) WHERE (party_id IS NOT NULL);
CREATE UNIQUE INDEX uq_resources_user ON schedule.resources USING btree (tenant_id, user_id) WHERE (user_id IS NOT NULL);
ALTER TABLE schedule.resources ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON schedule.resources USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('schedule'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me)))
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('schedule'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me)))
    ELSE false
END));
CREATE TRIGGER sync_resource AFTER UPDATE OF name, user_id, slots ON schedule.resources FOR EACH ROW EXECUTE FUNCTION schedule.sync_resource();
ALTER TABLE schedule.resources ADD CONSTRAINT resources_team_id_fkey FOREIGN KEY (tenant_id, team_id) REFERENCES core.teams(tenant_id, id);
ALTER TABLE schedule.resources ADD CONSTRAINT resources_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id);
GRANT SELECT,INSERT,UPDATE ON TABLE schedule.resources TO barista_app;

-- ── schedule.availability ──────────────────────────────────────────────────
CREATE TABLE schedule.availability (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    resource_id uuid NOT NULL,
    weekday smallint NOT NULL,
    start_min smallint NOT NULL,
    end_min smallint NOT NULL,
    CONSTRAINT availability_check CHECK ((end_min > start_min)),
    CONSTRAINT availability_end_min_check CHECK (((end_min >= 1) AND (end_min <= 1440))),
    CONSTRAINT availability_start_min_check CHECK (((start_min >= 0) AND (start_min <= 1439))),
    CONSTRAINT availability_weekday_check CHECK (((weekday >= 1) AND (weekday <= 7)))
);

ALTER TABLE schedule.availability FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE schedule.availability IS 'parent=schedule.resources';
ALTER TABLE schedule.availability ADD CONSTRAINT availability_pkey PRIMARY KEY (id);
CREATE INDEX idx_availability_resource ON schedule.availability USING btree (tenant_id, resource_id);
ALTER TABLE schedule.availability ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON schedule.availability USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM schedule.resources p
  WHERE (p.id = availability.resource_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM schedule.resources p
  WHERE (p.id = availability.resource_id)))));
ALTER TABLE schedule.availability ADD CONSTRAINT availability_tenant_id_resource_id_fkey FOREIGN KEY (tenant_id, resource_id) REFERENCES schedule.resources(tenant_id, id);
GRANT SELECT,INSERT,DELETE ON TABLE schedule.availability TO barista_app;

-- ── schedule.series ────────────────────────────────────────────────────────
CREATE TABLE schedule.series (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    title text NOT NULL,
    kind text DEFAULT ''::text NOT NULL,
    visibility text DEFAULT 'normal'::text NOT NULL,
    team_id uuid,
    note text DEFAULT ''::text NOT NULL,
    rrule text NOT NULL,
    dtstart timestamp with time zone NOT NULL,
    duration_min integer NOT NULL,
    resource_ids uuid[] DEFAULT '{}'::uuid[] NOT NULL,
    attendee_ids uuid[] DEFAULT '{}'::uuid[] NOT NULL,
    party_ids uuid[] DEFAULT '{}'::uuid[] NOT NULL,
    allow_outside boolean DEFAULT false NOT NULL,
    horizon_until timestamp with time zone NOT NULL,
    status text DEFAULT 'active'::text NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT series_duration_min_check CHECK (((duration_min >= 1) AND (duration_min <= 10080))),
    CONSTRAINT series_rrule_check CHECK ((rrule ~ '^FREQ=(DAILY|WEEKLY)'::text)),
    CONSTRAINT series_status_check CHECK ((status = ANY (ARRAY['active'::text, 'ended'::text, 'cancelled'::text]))),
    CONSTRAINT series_title_check CHECK ((btrim(title) <> ''::text)),
    CONSTRAINT series_visibility_check CHECK ((visibility = ANY (ARRAY['normal'::text, 'private'::text])))
);

ALTER TABLE schedule.series FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE schedule.series IS 'resource=schedule';
ALTER TABLE schedule.series ADD CONSTRAINT series_pkey PRIMARY KEY (id);
ALTER TABLE schedule.series ADD CONSTRAINT series_tenant_id_id_key UNIQUE (tenant_id, id);
ALTER TABLE schedule.series ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_detail ON schedule.series USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (( SELECT core.is_system() AS is_system) OR ((created_by IS NOT NULL) AND (created_by = ( SELECT core.me() AS me))) OR ((visibility = 'normal'::text) AND
CASE ( SELECT core.scope('schedule.details'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (false OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN false
    ELSE false
END)))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (( SELECT core.is_system() AS is_system) OR ((created_by IS NOT NULL) AND (created_by = ( SELECT core.me() AS me))) OR ((visibility = 'normal'::text) AND
CASE ( SELECT core.scope('schedule.details'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (false OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN false
    ELSE false
END))));
ALTER TABLE schedule.series ADD CONSTRAINT series_team_id_fkey FOREIGN KEY (tenant_id, team_id) REFERENCES core.teams(tenant_id, id);
GRANT SELECT,INSERT,UPDATE ON TABLE schedule.series TO barista_app;

-- ── schedule.events ────────────────────────────────────────────────────────
CREATE TABLE schedule.events (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    title text NOT NULL,
    starts_at timestamp with time zone NOT NULL,
    ends_at timestamp with time zone NOT NULL,
    team_id uuid,
    status text DEFAULT 'booked'::text NOT NULL,
    source text DEFAULT ''::text NOT NULL,
    source_ref text DEFAULT ''::text NOT NULL,
    note text DEFAULT ''::text NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    closed_by uuid,
    closed_at timestamp with time zone,
    cancel_reason text DEFAULT ''::text NOT NULL,
    kind text DEFAULT ''::text NOT NULL,
    visibility text DEFAULT 'normal'::text NOT NULL,
    series_id uuid,
    occurrence_at timestamp with time zone,
    detached boolean DEFAULT false NOT NULL,
    author_ref text DEFAULT ''::text NOT NULL,
    attendee_refs text[] DEFAULT '{}'::text[] NOT NULL,
    imported_by uuid,
    imported_at timestamp with time zone,
    CONSTRAINT events_check CHECK ((ends_at > starts_at)),
    CONSTRAINT events_check1 CHECK (((source = ''::text) = (source_ref = ''::text))),
    CONSTRAINT events_import_marked CHECK (((source ~~ 'import.%'::text) = (imported_at IS NOT NULL))),
    CONSTRAINT events_occurrence CHECK (((series_id IS NULL) = (occurrence_at IS NULL))),
    CONSTRAINT events_status_check CHECK ((status = ANY (ARRAY['booked'::text, 'cancelled'::text, 'done'::text]))),
    CONSTRAINT events_title_check CHECK ((btrim(title) <> ''::text)),
    CONSTRAINT events_visibility_check CHECK ((visibility = ANY (ARRAY['normal'::text, 'private'::text])))
);

ALTER TABLE schedule.events FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE schedule.events IS 'resource=schedule';
COMMENT ON COLUMN schedule.events.author_ref IS 'Mã người làm ở hệ nguồn khi không khớp thành viên — 0179';
COMMENT ON COLUMN schedule.events.imported_at IS 'Lúc nạp từ hệ khác (source = import.<hệ nguồn>); giờ của lịch là giờ GỐC — 0179';
ALTER TABLE schedule.events ADD CONSTRAINT events_pkey PRIMARY KEY (id);
ALTER TABLE schedule.events ADD CONSTRAINT events_tenant_id_id_key UNIQUE (tenant_id, id);
CREATE INDEX idx_events_time ON schedule.events USING gist (tenant_id, tstzrange(starts_at, ends_at));
CREATE UNIQUE INDEX uq_events_occurrence ON schedule.events USING btree (tenant_id, series_id, occurrence_at) WHERE (series_id IS NOT NULL);
CREATE UNIQUE INDEX uq_events_source ON schedule.events USING btree (tenant_id, source, source_ref) WHERE ((source <> ''::text) AND (status <> 'cancelled'::text));
ALTER TABLE schedule.events ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_detail ON schedule.events USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (( SELECT core.is_system() AS is_system) OR ((created_by IS NOT NULL) AND (created_by = ( SELECT core.me() AS me))) OR schedule.i_am_on(id) OR schedule.i_attend(id) OR ((visibility = 'normal'::text) AND (
CASE ( SELECT core.scope('schedule.details'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (false OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN false
    ELSE false
END OR schedule.on_detail_resource(id)))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (( SELECT core.is_system() AS is_system) OR ((created_by IS NOT NULL) AND (created_by = ( SELECT core.me() AS me))) OR schedule.i_am_on(id) OR schedule.i_attend(id) OR ((visibility = 'normal'::text) AND (
CASE ( SELECT core.scope('schedule.details'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (false OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN false
    ELSE false
END OR schedule.on_detail_resource(id))))));
CREATE TRIGGER sync_bookings AFTER UPDATE OF starts_at, ends_at, status, team_id ON schedule.events FOR EACH ROW EXECUTE FUNCTION schedule.sync_bookings();
ALTER TABLE schedule.events ADD CONSTRAINT events_imported_by_fkey FOREIGN KEY (imported_by) REFERENCES core.users(id);
ALTER TABLE schedule.events ADD CONSTRAINT events_series_fk FOREIGN KEY (tenant_id, series_id) REFERENCES schedule.series(tenant_id, id);
ALTER TABLE schedule.events ADD CONSTRAINT events_team_id_fkey FOREIGN KEY (tenant_id, team_id) REFERENCES core.teams(tenant_id, id);
GRANT SELECT,INSERT,UPDATE ON TABLE schedule.events TO barista_app;

-- ── schedule.attendees ─────────────────────────────────────────────────────
CREATE TABLE schedule.attendees (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    event_id uuid NOT NULL,
    user_id uuid NOT NULL,
    rsvp text DEFAULT 'invited'::text NOT NULL,
    responded_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT attendees_rsvp_check CHECK ((rsvp = ANY (ARRAY['invited'::text, 'accepted'::text, 'declined'::text, 'tentative'::text])))
);

ALTER TABLE schedule.attendees FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE schedule.attendees IS 'parent=schedule.events';
ALTER TABLE schedule.attendees ADD CONSTRAINT attendees_pkey PRIMARY KEY (id);
ALTER TABLE schedule.attendees ADD CONSTRAINT attendees_tenant_id_event_id_user_id_key UNIQUE (tenant_id, event_id, user_id);
CREATE INDEX idx_attendees_user ON schedule.attendees USING btree (tenant_id, user_id);
ALTER TABLE schedule.attendees ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON schedule.attendees USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM schedule.events p
  WHERE (p.id = attendees.event_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM schedule.events p
  WHERE (p.id = attendees.event_id)))));
ALTER TABLE schedule.attendees ADD CONSTRAINT attendees_tenant_id_event_id_fkey FOREIGN KEY (tenant_id, event_id) REFERENCES schedule.events(tenant_id, id);
ALTER TABLE schedule.attendees ADD CONSTRAINT attendees_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id);
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE schedule.attendees TO barista_app;

-- ── schedule.bookings ──────────────────────────────────────────────────────
CREATE TABLE schedule.bookings (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    event_id uuid NOT NULL,
    resource_id uuid NOT NULL,
    resource_name text DEFAULT ''::text NOT NULL,
    user_id uuid,
    team_id uuid,
    during tstzrange NOT NULL,
    active boolean DEFAULT true NOT NULL,
    released_at timestamp with time zone,
    released_by uuid,
    release_reason text DEFAULT ''::text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    shared boolean DEFAULT false NOT NULL,
    CONSTRAINT bookings_check CHECK (((released_at IS NULL) OR (NOT active))),
    CONSTRAINT bookings_during_check CHECK ((NOT isempty(during)))
);

ALTER TABLE schedule.bookings FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE schedule.bookings IS 'resource=schedule';
ALTER TABLE schedule.bookings ADD CONSTRAINT bookings_pkey PRIMARY KEY (id);
ALTER TABLE schedule.bookings ADD CONSTRAINT no_double_booking EXCLUDE USING gist (tenant_id WITH =, resource_id WITH =, during WITH &&) WHERE ((active AND (NOT shared)));
CREATE INDEX idx_bookings_event ON schedule.bookings USING btree (tenant_id, event_id);
CREATE INDEX idx_bookings_user ON schedule.bookings USING btree (tenant_id, user_id, during) WHERE (released_at IS NULL);
CREATE UNIQUE INDEX uq_bookings_open ON schedule.bookings USING btree (tenant_id, event_id, resource_id) WHERE (released_at IS NULL);
ALTER TABLE schedule.bookings ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_my_event ON schedule.bookings FOR SELECT USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (released_at IS NULL) AND schedule.i_am_on(event_id)));
CREATE POLICY p_scope ON schedule.bookings USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('schedule'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me)))
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('schedule'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_teams() AS my_teams)::uuid[]))))
    WHEN 'unit'::text THEN (((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me))) OR ((team_id IS NOT NULL) AND (team_id = ANY (( SELECT core.my_units() AS my_units)::uuid[]))))
    WHEN 'own'::text THEN ((user_id IS NOT NULL) AND (user_id = ( SELECT core.me() AS me)))
    ELSE false
END));
CREATE TRIGGER fill_booking BEFORE INSERT ON schedule.bookings FOR EACH ROW EXECUTE FUNCTION schedule.fill_booking();
CREATE TRIGGER guard_slots BEFORE INSERT OR UPDATE OF during, active, shared ON schedule.bookings FOR EACH ROW EXECUTE FUNCTION schedule.guard_slots();
ALTER TABLE schedule.bookings ADD CONSTRAINT bookings_tenant_id_event_id_fkey FOREIGN KEY (tenant_id, event_id) REFERENCES schedule.events(tenant_id, id);
ALTER TABLE schedule.bookings ADD CONSTRAINT bookings_tenant_id_resource_id_fkey FOREIGN KEY (tenant_id, resource_id) REFERENCES schedule.resources(tenant_id, id);
GRANT SELECT,INSERT,UPDATE ON TABLE schedule.bookings TO barista_app;

-- ── schedule.event_parties ─────────────────────────────────────────────────
CREATE TABLE schedule.event_parties (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    event_id uuid NOT NULL,
    party_id uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);

ALTER TABLE schedule.event_parties FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE schedule.event_parties IS 'parent=schedule.events';
ALTER TABLE schedule.event_parties ADD CONSTRAINT event_parties_pkey PRIMARY KEY (id);
ALTER TABLE schedule.event_parties ADD CONSTRAINT event_parties_tenant_id_event_id_party_id_key UNIQUE (tenant_id, event_id, party_id);
ALTER TABLE schedule.event_parties ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON schedule.event_parties USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM schedule.events p
  WHERE (p.id = event_parties.event_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM schedule.events p
  WHERE (p.id = event_parties.event_id)))));
ALTER TABLE schedule.event_parties ADD CONSTRAINT event_parties_tenant_id_event_id_fkey FOREIGN KEY (tenant_id, event_id) REFERENCES schedule.events(tenant_id, id);
GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE schedule.event_parties TO barista_app;

-- ── Hàm có chữ ký dùng kiểu dòng của bảng ────────────────────────────────────

REVOKE ALL ON FUNCTION schedule.load_of(tenant uuid, rid uuid, span tstzrange, except_event uuid, except_booking uuid) FROM PUBLIC;
