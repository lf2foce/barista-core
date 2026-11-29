-- module: talk
-- BẢN GỐC (ADR 0269 mục C): trạng thái schema của module sau toàn bộ chuỗi migration trước đó — sinh từ DB đã migrate, đã so khớp
-- với chuỗi cũ (scripts/schema_compare.py). Lịch sử + lý do từng thay đổi: docs/migrations-history.md. Thay đổi mới = file NNN_*.sql mới.
SET LOCAL check_function_bodies = off;

CREATE SCHEMA talk;
GRANT USAGE ON SCHEMA talk TO barista_app;

-- ── Hàm ──────────────────────────────────────────────────────────────────────

CREATE FUNCTION talk.fold(t text) RETURNS text
    LANGUAGE sql IMMUTABLE PARALLEL SAFE
    AS $$ SELECT lower(translate(regexp_replace(t, '[̀-ͯ]', '', 'g'),
        'àáảãạăắằẳẵặâấầẩẫậèéẻẽẹêếềểễệìíỉĩịòóỏõọôốồổỗộơớờởỡợùúủũụưứừửữựỳýỷỹỵđÀÁẢÃẠĂẮẰẲẴẶÂẤẦẨẪẬÈÉẺẼẸÊẾỀỂỄỆÌÍỈĨỊÒÓỎÕỌÔỐỒỔỖỘƠỚỜỞỠỢÙÚỦŨỤƯỨỪỬỮỰỲÝỶỸỴĐ',
        'aaaaaaaaaaaaaaaaaeeeeeeeeeeeiiiiiooooooooooooooooouuuuuuuuuuuyyyyydaaaaaaaaaaaaaaaaaeeeeeeeeeeeiiiiiooooooooooooooooouuuuuuuuuuuyyyyyd')) $$;

CREATE FUNCTION talk.may_see_message(mid bigint) RETURNS boolean
    LANGUAGE sql STABLE
    AS $$ SELECT EXISTS (SELECT 1 FROM talk.messages m WHERE m.id = mid
                         AND (m.recalled_at IS NULL OR m.author_id = core.me() OR core.scope('talk.audit') = 'all'
                              OR (core.scope('talk.audit') = 'team' AND EXISTS (SELECT 1 FROM core.team_members tm
                                                                               WHERE tm.user_id = m.author_id AND tm.team_id = ANY(core.my_teams()))))) $$;

CREATE FUNCTION talk.notify_message() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    PERFORM pg_notify('barista_talk', 'thread:' || NEW.thread_id::text);
    RETURN NEW;
END $$;

CREATE FUNCTION talk.subject_visible_direct(id uuid) RETURNS boolean
    LANGUAGE sql STABLE
    AS $_$ SELECT EXISTS (SELECT 1 FROM talk.directs d WHERE d.id = $1 AND core.me() IN (d.user_a, d.user_b)) $_$;

CREATE FUNCTION talk.subject_visible_room(id uuid) RETURNS boolean
    LANGUAGE sql STABLE
    AS $_$ SELECT EXISTS (SELECT 1 FROM talk.room_members m WHERE m.room_id = $1 AND m.user_id = core.me()) $_$;

-- ── talk.directs ───────────────────────────────────────────────────────────
CREATE TABLE talk.directs (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    user_a uuid NOT NULL,
    user_b uuid NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT directs_pair_check CHECK ((user_a < user_b))
);

ALTER TABLE talk.directs FORCE ROW LEVEL SECURITY;
ALTER TABLE talk.directs ADD CONSTRAINT directs_pair_key UNIQUE (tenant_id, user_a, user_b);
ALTER TABLE talk.directs ADD CONSTRAINT directs_pkey PRIMARY KEY (id);
CREATE INDEX idx_talk_directs_b ON talk.directs USING btree (tenant_id, user_b);
ALTER TABLE talk.directs ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON talk.directs AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_party ON talk.directs AS RESTRICTIVE USING (((( SELECT core.me() AS me) = user_a) OR (( SELECT core.me() AS me) = user_b))) WITH CHECK (((( SELECT core.me() AS me) = user_a) OR (( SELECT core.me() AS me) = user_b)));
CREATE POLICY p_tenant ON talk.directs USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE talk.directs ADD CONSTRAINT directs_created_by_fkey FOREIGN KEY (created_by) REFERENCES core.users(id);
ALTER TABLE talk.directs ADD CONSTRAINT directs_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE talk.directs ADD CONSTRAINT directs_user_a_fkey FOREIGN KEY (user_a) REFERENCES core.users(id);
ALTER TABLE talk.directs ADD CONSTRAINT directs_user_b_fkey FOREIGN KEY (user_b) REFERENCES core.users(id);
GRANT SELECT,INSERT ON TABLE talk.directs TO barista_app;

-- ── talk.rooms ─────────────────────────────────────────────────────────────
CREATE TABLE talk.rooms (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    name text NOT NULL,
    purpose text DEFAULT ''::text NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    team_id uuid,
    CONSTRAINT rooms_name_check CHECK (((btrim(name) <> ''::text) AND (length(name) <= 80))),
    CONSTRAINT rooms_purpose_check CHECK ((length(purpose) <= 300))
);

ALTER TABLE talk.rooms FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE talk.rooms IS 'resource=talk';
ALTER TABLE talk.rooms ADD CONSTRAINT rooms_pkey PRIMARY KEY (id);
ALTER TABLE talk.rooms ADD CONSTRAINT rooms_tenant_id_id_key UNIQUE (tenant_id, id);
CREATE UNIQUE INDEX rooms_team_key ON talk.rooms USING btree (tenant_id, team_id) WHERE (team_id IS NOT NULL);
ALTER TABLE talk.rooms ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON talk.rooms AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON talk.rooms USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE talk.rooms ADD CONSTRAINT rooms_created_by_fkey FOREIGN KEY (created_by) REFERENCES core.users(id);
ALTER TABLE talk.rooms ADD CONSTRAINT rooms_team_id_fkey FOREIGN KEY (tenant_id, team_id) REFERENCES core.teams(tenant_id, id) ON DELETE SET NULL (team_id);
ALTER TABLE talk.rooms ADD CONSTRAINT rooms_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE talk.rooms TO barista_app;
GRANT UPDATE(name) ON TABLE talk.rooms TO barista_app;
GRANT UPDATE(purpose) ON TABLE talk.rooms TO barista_app;

-- ── talk.room_members ──────────────────────────────────────────────────────
CREATE TABLE talk.room_members (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    room_id uuid NOT NULL,
    user_id uuid NOT NULL,
    is_owner boolean DEFAULT false NOT NULL,
    added_by uuid,
    added_at timestamp with time zone DEFAULT now() NOT NULL
);

ALTER TABLE talk.room_members FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE talk.room_members IS 'resource=talk';
ALTER TABLE talk.room_members ADD CONSTRAINT room_members_pkey PRIMARY KEY (room_id, user_id);
CREATE INDEX idx_talk_room_members_user ON talk.room_members USING btree (tenant_id, user_id);
ALTER TABLE talk.room_members ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_no_link ON talk.room_members AS RESTRICTIVE FOR SELECT USING ((( SELECT core.link_ref() AS link_ref) IS NULL));
CREATE POLICY p_tenant ON talk.room_members USING ((tenant_id = ( SELECT core.tenant() AS tenant))) WITH CHECK ((tenant_id = ( SELECT core.tenant() AS tenant)));
ALTER TABLE talk.room_members ADD CONSTRAINT room_members_added_by_fkey FOREIGN KEY (added_by) REFERENCES core.users(id);
ALTER TABLE talk.room_members ADD CONSTRAINT room_members_room_id_fkey FOREIGN KEY (tenant_id, room_id) REFERENCES talk.rooms(tenant_id, id) ON DELETE CASCADE;
ALTER TABLE talk.room_members ADD CONSTRAINT room_members_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE talk.room_members ADD CONSTRAINT room_members_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,DELETE ON TABLE talk.room_members TO barista_app;
GRANT UPDATE(is_owner) ON TABLE talk.room_members TO barista_app;

-- ── talk.threads ───────────────────────────────────────────────────────────
CREATE TABLE talk.threads (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    subject_kind text NOT NULL,
    subject_id uuid NOT NULL,
    title text NOT NULL,
    created_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    last_message_at timestamp with time zone,
    last_message_id bigint,
    CONSTRAINT threads_title_check CHECK ((btrim(title) <> ''::text))
);

ALTER TABLE talk.threads FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE talk.threads IS 'resource=talk';
ALTER TABLE talk.threads ADD CONSTRAINT threads_pkey PRIMARY KEY (id);
ALTER TABLE talk.threads ADD CONSTRAINT threads_tenant_id_id_key UNIQUE (tenant_id, id);
ALTER TABLE talk.threads ADD CONSTRAINT threads_tenant_id_subject_kind_subject_id_key UNIQUE (tenant_id, subject_kind, subject_id);
ALTER TABLE talk.threads ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_subject ON talk.threads USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (COALESCE((NOT (subject_kind = ANY (( SELECT core.kinds_off() AS kinds_off)::text[]))), true) AND core.subject_visible(subject_kind, subject_id)))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (COALESCE((NOT (subject_kind = ANY (( SELECT core.kinds_off() AS kinds_off)::text[]))), true) AND core.subject_visible(subject_kind, subject_id))));
ALTER TABLE talk.threads ADD CONSTRAINT threads_created_by_fkey FOREIGN KEY (created_by) REFERENCES core.users(id);
ALTER TABLE talk.threads ADD CONSTRAINT threads_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE talk.threads TO barista_app;
GRANT UPDATE(title) ON TABLE talk.threads TO barista_app;
GRANT UPDATE(last_message_at) ON TABLE talk.threads TO barista_app;
GRANT UPDATE(last_message_id) ON TABLE talk.threads TO barista_app;

-- ── talk.members ───────────────────────────────────────────────────────────
CREATE TABLE talk.members (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    thread_id uuid NOT NULL,
    user_id uuid NOT NULL,
    following boolean DEFAULT true NOT NULL,
    muted boolean DEFAULT false NOT NULL,
    last_read_id bigint DEFAULT 0 NOT NULL,
    reason text DEFAULT ''::text NOT NULL,
    joined_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT members_reason_check CHECK ((reason = ANY (ARRAY[''::text, 'posted'::text, 'mentioned'::text, 'follow'::text])))
);

ALTER TABLE talk.members FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE talk.members IS 'parent=talk.threads';
ALTER TABLE talk.members ADD CONSTRAINT members_pkey PRIMARY KEY (thread_id, user_id);
CREATE INDEX idx_talk_members_user ON talk.members USING btree (tenant_id, user_id) WHERE following;
ALTER TABLE talk.members ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON talk.members USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM talk.threads p
  WHERE (p.id = members.thread_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM talk.threads p
  WHERE (p.id = members.thread_id)))));
ALTER TABLE talk.members ADD CONSTRAINT members_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE talk.members ADD CONSTRAINT members_thread_id_fkey FOREIGN KEY (tenant_id, thread_id) REFERENCES talk.threads(tenant_id, id) ON DELETE CASCADE;
ALTER TABLE talk.members ADD CONSTRAINT members_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,UPDATE ON TABLE talk.members TO barista_app;
GRANT UPDATE(following) ON TABLE talk.members TO barista_app;

-- ── talk.messages ──────────────────────────────────────────────────────────
CREATE TABLE talk.messages (
    id bigint NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    thread_id uuid NOT NULL,
    author_id uuid NOT NULL,
    body text NOT NULL,
    mentions uuid[] DEFAULT '{}'::uuid[] NOT NULL,
    card jsonb,
    created_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    reply_to bigint,
    has_files boolean DEFAULT false NOT NULL,
    edited_at timestamp with time zone,
    recalled_at timestamp with time zone,
    pinned_at timestamp with time zone,
    pinned_by uuid,
    body_fold text GENERATED ALWAYS AS (talk.fold(body)) STORED,
    CONSTRAINT messages_body_check CHECK ((((btrim(body) <> ''::text) OR has_files) AND (length(body) <= 4000)))
);

ALTER TABLE talk.messages FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE talk.messages IS 'parent=talk.threads';
CREATE SEQUENCE talk.messages_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE talk.messages_id_seq OWNED BY talk.messages.id;
ALTER TABLE talk.messages ALTER COLUMN id SET DEFAULT nextval('talk.messages_id_seq'::regclass);
ALTER TABLE talk.messages ADD CONSTRAINT messages_pkey PRIMARY KEY (id);
ALTER TABLE talk.messages ADD CONSTRAINT messages_tenant_id_id_key UNIQUE (tenant_id, id);
CREATE INDEX idx_talk_messages_pinned ON talk.messages USING btree (thread_id, pinned_at) WHERE (pinned_at IS NOT NULL);
CREATE INDEX idx_talk_messages_thread ON talk.messages USING btree (thread_id, id);
ALTER TABLE talk.messages ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON talk.messages USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM talk.threads p
  WHERE (p.id = messages.thread_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM talk.threads p
  WHERE (p.id = messages.thread_id)))));
CREATE TRIGGER trg_talk_message AFTER INSERT ON talk.messages FOR EACH ROW EXECUTE FUNCTION talk.notify_message();
ALTER TABLE talk.messages ADD CONSTRAINT messages_author_id_fkey FOREIGN KEY (author_id) REFERENCES core.users(id);
ALTER TABLE talk.messages ADD CONSTRAINT messages_pinned_by_fkey FOREIGN KEY (pinned_by) REFERENCES core.users(id);
ALTER TABLE talk.messages ADD CONSTRAINT messages_reply_to_fkey FOREIGN KEY (tenant_id, reply_to) REFERENCES talk.messages(tenant_id, id);
ALTER TABLE talk.messages ADD CONSTRAINT messages_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE talk.messages ADD CONSTRAINT messages_thread_id_fkey FOREIGN KEY (tenant_id, thread_id) REFERENCES talk.threads(tenant_id, id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE talk.messages TO barista_app;
GRANT UPDATE(body) ON TABLE talk.messages TO barista_app;
GRANT UPDATE(mentions) ON TABLE talk.messages TO barista_app;
GRANT UPDATE(card) ON TABLE talk.messages TO barista_app;
GRANT UPDATE(edited_at) ON TABLE talk.messages TO barista_app;
GRANT UPDATE(recalled_at) ON TABLE talk.messages TO barista_app;
GRANT UPDATE(pinned_at) ON TABLE talk.messages TO barista_app;
GRANT UPDATE(pinned_by) ON TABLE talk.messages TO barista_app;
GRANT USAGE ON SEQUENCE talk.messages_id_seq TO barista_app;

-- ── talk.attachments ───────────────────────────────────────────────────────
CREATE TABLE talk.attachments (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    message_id bigint NOT NULL,
    filename text NOT NULL,
    content_type text NOT NULL,
    size_bytes integer NOT NULL,
    sha256 text NOT NULL,
    created_by uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    file_id uuid NOT NULL,
    CONSTRAINT attachments_filename_check CHECK (((btrim(filename) <> ''::text) AND (length(filename) <= 200))),
    CONSTRAINT attachments_size_check CHECK (((size_bytes > 0) AND (size_bytes <= 20971520)))
);

ALTER TABLE talk.attachments FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE talk.attachments IS 'parent=talk.messages';
ALTER TABLE talk.attachments ADD CONSTRAINT attachments_pkey PRIMARY KEY (id);
CREATE UNIQUE INDEX idx_talk_attachments_file ON talk.attachments USING btree (file_id);
CREATE INDEX idx_talk_attachments_message ON talk.attachments USING btree (message_id);
ALTER TABLE talk.attachments ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_recalled ON talk.attachments AS RESTRICTIVE FOR SELECT USING (talk.may_see_message(message_id));
CREATE POLICY p_scope ON talk.attachments USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM talk.messages p
  WHERE (p.id = attachments.message_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM talk.messages p
  WHERE (p.id = attachments.message_id)))));
ALTER TABLE talk.attachments ADD CONSTRAINT attachments_created_by_fkey FOREIGN KEY (created_by) REFERENCES core.users(id);
ALTER TABLE talk.attachments ADD CONSTRAINT attachments_file_id_fkey FOREIGN KEY (tenant_id, file_id) REFERENCES core.files(tenant_id, id);
ALTER TABLE talk.attachments ADD CONSTRAINT attachments_message_id_fkey FOREIGN KEY (tenant_id, message_id) REFERENCES talk.messages(tenant_id, id) ON DELETE CASCADE;
ALTER TABLE talk.attachments ADD CONSTRAINT attachments_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE talk.attachments TO barista_app;

-- ── talk.links ─────────────────────────────────────────────────────────────
CREATE TABLE talk.links (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    message_id bigint NOT NULL,
    url text NOT NULL,
    host text DEFAULT ''::text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT links_host_check CHECK ((length(host) <= 255)),
    CONSTRAINT links_url_check CHECK (((url ~ '^https?://'::text) AND (length(url) <= 2000)))
);

ALTER TABLE talk.links FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE talk.links IS 'parent=talk.messages';
ALTER TABLE talk.links ADD CONSTRAINT links_message_id_url_key UNIQUE (message_id, url);
ALTER TABLE talk.links ADD CONSTRAINT links_pkey PRIMARY KEY (id);
ALTER TABLE talk.links ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_recalled ON talk.links AS RESTRICTIVE FOR SELECT USING (talk.may_see_message(message_id));
CREATE POLICY p_scope ON talk.links USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM talk.messages p
  WHERE (p.id = links.message_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM talk.messages p
  WHERE (p.id = links.message_id)))));
ALTER TABLE talk.links ADD CONSTRAINT links_message_id_fkey FOREIGN KEY (tenant_id, message_id) REFERENCES talk.messages(tenant_id, id) ON DELETE CASCADE;
ALTER TABLE talk.links ADD CONSTRAINT links_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,DELETE ON TABLE talk.links TO barista_app;

-- ── talk.message_versions ──────────────────────────────────────────────────
CREATE TABLE talk.message_versions (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    message_id bigint NOT NULL,
    kind text NOT NULL,
    body text NOT NULL,
    card jsonb,
    mentions uuid[] DEFAULT '{}'::uuid[] NOT NULL,
    changed_by uuid NOT NULL,
    changed_at timestamp with time zone DEFAULT clock_timestamp() NOT NULL,
    CONSTRAINT message_versions_kind_check CHECK ((kind = ANY (ARRAY['edit'::text, 'recall'::text])))
);

ALTER TABLE talk.message_versions FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE talk.message_versions IS 'parent=talk.messages';
ALTER TABLE talk.message_versions ADD CONSTRAINT message_versions_pkey PRIMARY KEY (id);
CREATE INDEX idx_talk_message_versions_message ON talk.message_versions USING btree (message_id, changed_at);
ALTER TABLE talk.message_versions ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_recalled ON talk.message_versions AS RESTRICTIVE FOR SELECT USING (talk.may_see_message(message_id));
CREATE POLICY p_scope ON talk.message_versions USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM talk.messages p
  WHERE (p.id = message_versions.message_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM talk.messages p
  WHERE (p.id = message_versions.message_id)))));
ALTER TABLE talk.message_versions ADD CONSTRAINT message_versions_changed_by_fkey FOREIGN KEY (changed_by) REFERENCES core.users(id);
ALTER TABLE talk.message_versions ADD CONSTRAINT message_versions_message_id_fkey FOREIGN KEY (tenant_id, message_id) REFERENCES talk.messages(tenant_id, id) ON DELETE CASCADE;
ALTER TABLE talk.message_versions ADD CONSTRAINT message_versions_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE talk.message_versions TO barista_app;

-- ── talk.reactions ─────────────────────────────────────────────────────────
CREATE TABLE talk.reactions (
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    message_id bigint NOT NULL,
    user_id uuid NOT NULL,
    emoji text NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT reactions_emoji_check CHECK (((emoji <> ''::text) AND (length(emoji) <= 16)))
);

ALTER TABLE talk.reactions FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE talk.reactions IS 'parent=talk.messages';
ALTER TABLE talk.reactions ADD CONSTRAINT reactions_pkey PRIMARY KEY (message_id, user_id, emoji);
ALTER TABLE talk.reactions ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON talk.reactions USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM talk.messages p
  WHERE (p.id = reactions.message_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM talk.messages p
  WHERE (p.id = reactions.message_id)))));
ALTER TABLE talk.reactions ADD CONSTRAINT reactions_message_id_fkey FOREIGN KEY (tenant_id, message_id) REFERENCES talk.messages(tenant_id, id) ON DELETE CASCADE;
ALTER TABLE talk.reactions ADD CONSTRAINT reactions_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
ALTER TABLE talk.reactions ADD CONSTRAINT reactions_user_id_fkey FOREIGN KEY (user_id) REFERENCES core.users(id) ON DELETE CASCADE;
GRANT SELECT,INSERT,DELETE ON TABLE talk.reactions TO barista_app;

-- ── Dòng hệ thống ────────────────────────────────────────────────────────────
INSERT INTO core.subject_kinds (kind, visible_fn, pack) VALUES ('talk.room', 'talk.subject_visible_room', 'talk');
INSERT INTO core.subject_kinds (kind, visible_fn, pack) VALUES ('talk.direct', 'talk.subject_visible_direct', 'talk');
