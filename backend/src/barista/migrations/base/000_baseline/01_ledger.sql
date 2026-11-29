-- module: ledger
-- BẢN GỐC (ADR 0269 mục C): trạng thái schema của module sau toàn bộ chuỗi migration trước đó — sinh từ DB đã migrate, đã so khớp
-- với chuỗi cũ (scripts/schema_compare.py). Lịch sử + lý do từng thay đổi: docs/migrations-history.md. Thay đổi mới = file NNN_*.sql mới.
SET LOCAL check_function_bodies = off;

CREATE SCHEMA ledger;
GRANT USAGE ON SCHEMA ledger TO barista_app;

-- ── Hàm ──────────────────────────────────────────────────────────────────────

CREATE FUNCTION ledger.check_balanced() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog'
    AS $$
DECLARE s BIGINT; n INTEGER;
BEGIN
    SELECT coalesce(sum(p.amount_vnd), 0), count(*) INTO s, n FROM ledger.postings p WHERE p.journal_id = NEW.journal_id;
    IF s <> 0 OR n < 2 THEN
        RAISE EXCEPTION 'bút toán % lệch: tổng % (cần 0), % dòng', NEW.journal_id, s, n;
    END IF;
    RETURN NULL;
END $$;

CREATE FUNCTION ledger.check_period_lock() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog'
    AS $$
DECLARE lt DATE;
BEGIN
    IF NEW.entity_id IS NULL THEN
        RAISE EXCEPTION 'bút toán chưa có pháp nhân lúc kiểm khoá kỳ';
    END IF;
    -- SQL ghi thẳng không khai ngày (migration viết trước 0119, vd 017 chạy SAU file này trên DB dựng dở vì gói nền chạy trước) ⇒ ngày Việt Nam
    -- của lúc ghi — đúng luật đã điền cho dòng cũ ở trên. Không phải đường của mã ứng dụng.
    NEW.posted_on := coalesce(NEW.posted_on, (NEW.at AT TIME ZONE 'Asia/Ho_Chi_Minh')::date);
    PERFORM pg_advisory_xact_lock_shared(hashtextextended('ledger.period_lock:' || NEW.entity_id::text, 0));
    SELECT l.locked_through INTO lt FROM ledger.period_locks l WHERE l.entity_id = NEW.entity_id ORDER BY l.id DESC LIMIT 1;
    IF lt IS NOT NULL AND NEW.posted_on <= lt THEN
        RAISE EXCEPTION 'Kỳ đã khoá tới % — chọn ngày hạch toán sau ngày đó, hoặc xin mở lại kỳ (có duyệt)', to_char(lt, 'DD/MM/YYYY');
    END IF;
    RETURN NEW;
END $$;

CREATE FUNCTION ledger.check_posting_period_lock() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog'
    AS $$
DECLARE e UUID; d DATE; lt DATE;
BEGIN
    SELECT j.entity_id, j.posted_on INTO e, d FROM ledger.journals j WHERE j.id = NEW.journal_id;
    IF e IS NULL THEN
        RETURN NEW;   -- khoá ngoại báo lỗi bút toán không tồn tại
    END IF;
    PERFORM pg_advisory_xact_lock_shared(hashtextextended('ledger.period_lock:' || e::text, 0));
    SELECT l.locked_through INTO lt FROM ledger.period_locks l WHERE l.entity_id = e ORDER BY l.id DESC LIMIT 1;
    IF lt IS NOT NULL AND d <= lt THEN
        RAISE EXCEPTION 'Kỳ đã khoá tới % — không thêm dòng vào bút toán ngày %', to_char(lt, 'DD/MM/YYYY'), to_char(d, 'DD/MM/YYYY');
    END IF;
    RETURN NEW;
END $$;

CREATE FUNCTION ledger.check_same_entry() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog'
    AS $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM ledger.journals j WHERE j.id = NEW.journal_id AND j.written_in = pg_current_xact_id()) THEN
        RAISE EXCEPTION 'Bút toán đã ghi không nhận thêm dòng — sửa bằng bút toán đảo';
    END IF;
    RETURN NEW;
END $$;

CREATE FUNCTION ledger.check_whole_entry() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog'
    AS $$
BEGIN
    IF (SELECT count(*) FROM ledger.postings p WHERE p.journal_id = NEW.id) < 2 THEN
        RAISE EXCEPTION 'Bút toán “%” cần ít nhất hai dòng', NEW.memo;
    END IF;
    RETURN NULL;
END $$;

CREATE FUNCTION ledger.guard_period_lock() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
DECLARE cur DATE; has BOOLEAN;
BEGIN
    SELECT true, l.locked_through INTO has, cur FROM ledger.period_locks l WHERE l.entity_id = NEW.entity_id ORDER BY l.id DESC LIMIT 1;
    IF NEW.locked_through IS NOT NULL AND (has IS NULL OR cur IS NULL OR NEW.locked_through > cur) THEN
        RETURN NEW;
    END IF;
    IF current_user <> (SELECT c.relowner::regrole::text FROM pg_class c WHERE c.oid = 'ledger.period_locks'::regclass)
       OR cardinality(NEW.approved_by) = 0 THEN
        RAISE EXCEPTION 'Lùi mốc khoá kỳ chỉ qua lệnh mở lại kỳ đã được duyệt';
    END IF;
    RETURN NEW;
END $$;

CREATE FUNCTION ledger.immutable() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN RAISE EXCEPTION 'sổ cái chỉ thêm: sai thì ghi bút toán đảo'; END $$;

CREATE FUNCTION ledger.reopen_period_lock(p_entity uuid, p_through date, p_reason text, p_by uuid, p_approved uuid[], p_command text, p_chain text) RETURNS void
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path TO 'pg_catalog'
    AS $$
BEGIN
    IF core.tenant() IS NULL OR cardinality(p_approved) = 0 OR btrim(coalesce(p_reason, '')) = '' THEN
        RAISE EXCEPTION 'Mở lại kỳ cần phiên công ty, người duyệt và lý do';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM core.legal_entities e WHERE e.id = p_entity AND e.tenant_id = core.tenant()) THEN
        RAISE EXCEPTION 'Pháp nhân không thuộc công ty';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM core.approvals a WHERE a.tenant_id = core.tenant() AND a.status = 'pending' AND a.command = p_command
                     AND a.chain = p_chain AND a.requested_by = p_by AND a.input->>'entity_id' = p_entity::text
                     AND coalesce(a.input->>'locked_through', '') = coalesce(p_through::text, '')
                     AND p_approved[cardinality(p_approved)] = ANY(a.approver_ids) AND NOT (p_by = ANY(p_approved))) THEN
        RAISE EXCEPTION 'Không thấy phiếu duyệt mở lại kỳ đang chạy cho pháp nhân này';
    END IF;
    INSERT INTO ledger.period_locks (tenant_id, entity_id, locked_through, reason, created_by, approved_by)
    VALUES (core.tenant(), p_entity, p_through, btrim(p_reason), p_by, p_approved);
END $$;

CREATE FUNCTION ledger.stamp_written_in() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    NEW.written_in := pg_current_xact_id();   -- giao dịch gốc (kể cả khi chèn trong điểm lưu) — bên chèn không tự đặt
    RETURN NEW;
END $$;

CREATE FUNCTION ledger.write_journal(p_key text, p_memo text, p_source text, p_ref text, p_reverses uuid, p_entity uuid, p_on date, p_lines jsonb) RETURNS uuid
    LANGUAGE plpgsql
    AS $$
DECLARE jid uuid; n int; total bigint; zero int;
BEGIN
    SELECT count(*), coalesce(sum((l->>'amount')::bigint), 0), count(*) FILTER (WHERE (l->>'amount')::bigint = 0)
      INTO n, total, zero FROM jsonb_array_elements(p_lines) l;
    IF n < 2 OR total <> 0 OR zero > 0 THEN
        RAISE EXCEPTION 'Bút toán “%” cần ít nhất hai dòng khác 0 và cân Nợ / Có', p_memo;
    END IF;
    INSERT INTO ledger.journals (memo, source, source_ref, idempotency_key, reverses, created_by, entity_id, posted_on)
    VALUES (p_memo, p_source, p_ref, p_key, p_reverses, core.me(), p_entity, p_on)   -- pháp nhân trống ⇒ trigger điền mặc định; rồi trigger khoá kỳ
    ON CONFLICT (tenant_id, idempotency_key) DO NOTHING RETURNING id INTO jid;
    IF jid IS NULL THEN
        RETURN NULL;   -- khoá đã có (yêu cầu song song vừa ghi) ⇒ bên gọi so nội dung với bút toán đã ghi
    END IF;
    INSERT INTO ledger.postings (journal_id, account_id, amount_vnd, memo)
    SELECT jid, (l->>'account')::uuid, (l->>'amount')::bigint, p_memo FROM jsonb_array_elements(p_lines) l;
    RETURN jid;
END $$;

-- ── ledger.accounts ────────────────────────────────────────────────────────
CREATE TABLE ledger.accounts (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    code text NOT NULL,
    name text NOT NULL,
    kind text NOT NULL,
    owner_user_id uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT accounts_code_check CHECK ((code ~ '^[a-z_]+(:[a-z0-9_-]+)?$'::text)),
    CONSTRAINT accounts_kind_check CHECK ((kind = ANY (ARRAY['asset'::text, 'liability'::text, 'equity'::text, 'revenue'::text, 'expense'::text])))
);

ALTER TABLE ledger.accounts FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE ledger.accounts IS 'resource=ledger';
ALTER TABLE ledger.accounts ADD CONSTRAINT accounts_id_tenant_id_key UNIQUE (id, tenant_id);
ALTER TABLE ledger.accounts ADD CONSTRAINT accounts_pkey PRIMARY KEY (id);
ALTER TABLE ledger.accounts ADD CONSTRAINT accounts_tenant_id_code_key UNIQUE (tenant_id, code);
ALTER TABLE ledger.accounts ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON ledger.accounts USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('ledger'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((owner_user_id IS NOT NULL) AND (owner_user_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'unit'::text THEN (((owner_user_id IS NOT NULL) AND (owner_user_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'own'::text THEN ((owner_user_id IS NOT NULL) AND (owner_user_id = ( SELECT core.me() AS me)))
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('ledger'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (((owner_user_id IS NOT NULL) AND (owner_user_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'unit'::text THEN (((owner_user_id IS NOT NULL) AND (owner_user_id = ( SELECT core.me() AS me))) OR false)
    WHEN 'own'::text THEN ((owner_user_id IS NOT NULL) AND (owner_user_id = ( SELECT core.me() AS me)))
    ELSE false
END));
ALTER TABLE ledger.accounts ADD CONSTRAINT accounts_owner_user_id_fkey FOREIGN KEY (owner_user_id) REFERENCES core.users(id);
ALTER TABLE ledger.accounts ADD CONSTRAINT accounts_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE ledger.accounts TO barista_app;

-- ── ledger.journals ────────────────────────────────────────────────────────
CREATE TABLE ledger.journals (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    at timestamp with time zone DEFAULT now() NOT NULL,
    memo text NOT NULL,
    source text NOT NULL,
    source_ref text DEFAULT ''::text NOT NULL,
    idempotency_key text NOT NULL,
    reverses uuid,
    created_by uuid,
    entity_id uuid NOT NULL,
    posted_on date NOT NULL,
    written_in xid8
);

ALTER TABLE ledger.journals FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE ledger.journals IS 'resource=ledger';
ALTER TABLE ledger.journals ADD CONSTRAINT journals_id_tenant_id_key UNIQUE (id, tenant_id);
ALTER TABLE ledger.journals ADD CONSTRAINT journals_pkey PRIMARY KEY (id);
ALTER TABLE ledger.journals ADD CONSTRAINT journals_tenant_id_idempotency_key_key UNIQUE (tenant_id, idempotency_key);
CREATE INDEX idx_journals_entity ON ledger.journals USING btree (tenant_id, entity_id, at);
CREATE INDEX idx_journals_posted_on ON ledger.journals USING btree (entity_id, posted_on);
CREATE UNIQUE INDEX ux_journals_reverse_once ON ledger.journals USING btree (tenant_id, reverses) WHERE (reverses IS NOT NULL);
ALTER TABLE ledger.journals ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON ledger.journals USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('ledger'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('ledger'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END));
CREATE TRIGGER t_journals_entity BEFORE INSERT ON ledger.journals FOR EACH ROW EXECUTE FUNCTION core.fill_entity();
CREATE TRIGGER t_journals_immutable BEFORE DELETE OR UPDATE ON ledger.journals FOR EACH ROW EXECUTE FUNCTION ledger.immutable();
CREATE TRIGGER t_journals_period_lock BEFORE INSERT ON ledger.journals FOR EACH ROW EXECUTE FUNCTION ledger.check_period_lock();
CREATE CONSTRAINT TRIGGER t_journals_whole AFTER INSERT ON ledger.journals DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION ledger.check_whole_entry();
CREATE TRIGGER t_journals_written_in BEFORE INSERT ON ledger.journals FOR EACH ROW EXECUTE FUNCTION ledger.stamp_written_in();
ALTER TABLE ledger.journals ADD CONSTRAINT journals_entity_id_fkey FOREIGN KEY (tenant_id, entity_id) REFERENCES core.legal_entities(tenant_id, id);
ALTER TABLE ledger.journals ADD CONSTRAINT journals_reverses_fkey FOREIGN KEY (tenant_id, reverses) REFERENCES ledger.journals(tenant_id, id);
ALTER TABLE ledger.journals ADD CONSTRAINT journals_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE ledger.journals TO barista_app;

-- ── ledger.period_locks ────────────────────────────────────────────────────
CREATE TABLE ledger.period_locks (
    id bigint NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    entity_id uuid NOT NULL,
    locked_through date,
    reason text DEFAULT ''::text NOT NULL,
    created_by uuid,
    approved_by uuid[] DEFAULT '{}'::uuid[] NOT NULL,
    at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT period_locks_reason_check CHECK ((length(reason) <= 500))
);

ALTER TABLE ledger.period_locks FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE ledger.period_locks IS 'resource=ledger';
ALTER TABLE ledger.period_locks ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME ledger.period_locks_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);
ALTER TABLE ledger.period_locks ADD CONSTRAINT period_locks_pkey PRIMARY KEY (id);
CREATE INDEX idx_period_locks_entity ON ledger.period_locks USING btree (entity_id, id DESC);
ALTER TABLE ledger.period_locks ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON ledger.period_locks USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('ledger'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END)) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND
CASE ( SELECT core.scope('ledger'::text) AS scope)
    WHEN 'all'::text THEN true
    WHEN 'team'::text THEN (false OR false)
    WHEN 'unit'::text THEN (false OR false)
    WHEN 'own'::text THEN false
    ELSE false
END));
CREATE TRIGGER t_period_locks_guard BEFORE INSERT ON ledger.period_locks FOR EACH ROW EXECUTE FUNCTION ledger.guard_period_lock();
CREATE TRIGGER t_period_locks_immutable BEFORE DELETE OR UPDATE ON ledger.period_locks FOR EACH ROW EXECUTE FUNCTION ledger.immutable();
ALTER TABLE ledger.period_locks ADD CONSTRAINT period_locks_created_by_fkey FOREIGN KEY (created_by) REFERENCES core.users(id);
ALTER TABLE ledger.period_locks ADD CONSTRAINT period_locks_entity_id_fkey FOREIGN KEY (tenant_id, entity_id) REFERENCES core.legal_entities(tenant_id, id);
ALTER TABLE ledger.period_locks ADD CONSTRAINT period_locks_tenant_id_fkey FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE;
GRANT SELECT,INSERT ON TABLE ledger.period_locks TO barista_app;

-- ── ledger.postings ────────────────────────────────────────────────────────
CREATE TABLE ledger.postings (
    id bigint NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    journal_id uuid NOT NULL,
    account_id uuid NOT NULL,
    amount_vnd bigint NOT NULL,
    memo text DEFAULT ''::text NOT NULL,
    at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT postings_amount_vnd_check CHECK ((amount_vnd <> 0))
);

ALTER TABLE ledger.postings FORCE ROW LEVEL SECURITY;
COMMENT ON TABLE ledger.postings IS 'parent=ledger.accounts';
CREATE SEQUENCE ledger.postings_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;
ALTER SEQUENCE ledger.postings_id_seq OWNED BY ledger.postings.id;
ALTER TABLE ledger.postings ALTER COLUMN id SET DEFAULT nextval('ledger.postings_id_seq'::regclass);
ALTER TABLE ledger.postings ADD CONSTRAINT postings_pkey PRIMARY KEY (id);
CREATE INDEX idx_postings_account ON ledger.postings USING btree (account_id, at);
CREATE INDEX idx_postings_journal ON ledger.postings USING btree (journal_id);
ALTER TABLE ledger.postings ENABLE ROW LEVEL SECURITY;
CREATE POLICY p_scope ON ledger.postings USING (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM ledger.accounts p
  WHERE (p.id = postings.account_id))))) WITH CHECK (((tenant_id = ( SELECT core.tenant() AS tenant)) AND (EXISTS ( SELECT 1
   FROM ledger.accounts p
  WHERE (p.id = postings.account_id)))));
CREATE CONSTRAINT TRIGGER t_balanced AFTER INSERT ON ledger.postings DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION ledger.check_balanced();
CREATE TRIGGER t_postings_immutable BEFORE DELETE OR UPDATE ON ledger.postings FOR EACH ROW EXECUTE FUNCTION ledger.immutable();
CREATE TRIGGER t_postings_period_lock BEFORE INSERT ON ledger.postings FOR EACH ROW EXECUTE FUNCTION ledger.check_posting_period_lock();
CREATE TRIGGER t_postings_same_entry BEFORE INSERT ON ledger.postings FOR EACH ROW EXECUTE FUNCTION ledger.check_same_entry();
ALTER TABLE ledger.postings ADD CONSTRAINT postings_account_id_tenant_id_fkey FOREIGN KEY (account_id, tenant_id) REFERENCES ledger.accounts(id, tenant_id);
ALTER TABLE ledger.postings ADD CONSTRAINT postings_journal_id_tenant_id_fkey FOREIGN KEY (journal_id, tenant_id) REFERENCES ledger.journals(id, tenant_id);
GRANT SELECT,INSERT ON TABLE ledger.postings TO barista_app;
GRANT USAGE ON SEQUENCE ledger.postings_id_seq TO barista_app;

-- ── Hàm có chữ ký dùng kiểu dòng của bảng ────────────────────────────────────

REVOKE ALL ON FUNCTION ledger.reopen_period_lock(p_entity uuid, p_through date, p_reason text, p_by uuid, p_approved uuid[], p_command text, p_chain text) FROM PUBLIC;
GRANT ALL ON FUNCTION ledger.reopen_period_lock(p_entity uuid, p_through date, p_reason text, p_by uuid, p_approved uuid[], p_command text, p_chain text) TO barista_app;

GRANT ALL ON FUNCTION ledger.write_journal(p_key text, p_memo text, p_source text, p_ref text, p_reverses uuid, p_entity uuid, p_on date, p_lines jsonb) TO barista_app;
