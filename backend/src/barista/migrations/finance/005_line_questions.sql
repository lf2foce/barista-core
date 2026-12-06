-- module: acct
-- ADR 0281 — LINK MỘT CHẠM cho người ngoài, hai việc của Tài chính:
-- * HỎI DÒNG SAO KÊ CHƯA RÕ: ``acct.line_questions`` — mỗi dòng một dòng sao kê được hỏi trong một BỘ CÂU HỎI (``set_id`` = hồ sơ ``acct.line_questions``
--   mà yêu cầu gửi ra ngoài — module ``asks`` — bám vào). Câu trả lời (lựa chọn, tệp) do bên nghe ``asks.item_answered`` chép về đúng dòng: ``answered``;
--   kế toán nhận (``accepted``) rồi mới mở lệnh đề xuất (phiếu chi phí, bỏ qua có lý do…). KHÔNG ghi sổ, KHÔNG đổi ``bank_lines.status``.
--   ``request_id`` / ``seq`` là mã yêu cầu / số thứ tự mục của ``asks`` (khoá ngoại không trỏ chéo module); mục nhận ra dòng qua ``ref = bank_line:<id>``.
-- * LINK THU TIỀN: link ``acct.pay`` mang mã khoản phải thu; ``acct.link_pay()`` (definer, chỉ đọc) trả đúng các ô trang công khai được hiện — tên khoản,
--   số còn phải thu, hạn, tài khoản nhận của pháp nhân — cho người cầm link, không mở bảng nào của Tài chính cho phiên link.
--   ``acct.pay_proofs``: ảnh / PDF chuyển khoản người trả tự gửi qua link — căn cứ phụ, không ghi nhận tiền (tiền về vẫn là dòng sao kê khớp ở đối soát).
-- Chỉ thêm — bản cũ không đọc / ghi bảng mới ⇒ chạy cùng lúc được (rolling).

CREATE TABLE acct.line_questions (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    set_id uuid NOT NULL,
    bank_line_id uuid NOT NULL,
    request_id uuid NOT NULL,
    seq integer,
    prompt text NOT NULL,
    choice text DEFAULT ''::text NOT NULL,
    document_ids uuid[] DEFAULT '{}'::uuid[] NOT NULL,
    status text DEFAULT 'asked'::text NOT NULL,
    answered_at timestamp with time zone,
    created_by uuid DEFAULT core.me(),
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    decided_by uuid,
    decided_at timestamp with time zone,
    PRIMARY KEY (id),
    UNIQUE (tenant_id, request_id, bank_line_id),
    CONSTRAINT line_questions_status_check CHECK (status IN ('asked', 'answered', 'accepted')),
    CONSTRAINT line_questions_answered_check CHECK ((status = 'asked') = (answered_at IS NULL)),
    CONSTRAINT line_questions_decided_check CHECK ((status = 'accepted') = (decided_at IS NOT NULL)),
    FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, bank_line_id) REFERENCES acct.bank_lines(tenant_id, id),
    FOREIGN KEY (created_by) REFERENCES core.users(id),
    FOREIGN KEY (decided_by) REFERENCES core.users(id)
);
CREATE INDEX ix_line_questions_set ON acct.line_questions (tenant_id, set_id);
CREATE INDEX ix_line_questions_line ON acct.line_questions (tenant_id, bank_line_id);
CREATE INDEX ix_line_questions_waiting ON acct.line_questions (tenant_id, status) WHERE status = 'answered';
CALL core.secure_table('acct.line_questions', 'acct', 'created_by');
GRANT SELECT, INSERT, UPDATE ON TABLE acct.line_questions TO barista_app;

CREATE FUNCTION acct.subject_visible_line_questions(id uuid) RETURNS boolean
    LANGUAGE sql STABLE
    AS $_$ SELECT EXISTS (SELECT 1 FROM acct.line_questions q WHERE q.set_id = $1) $_$;
INSERT INTO core.subject_kinds (kind, visible_fn, pack) VALUES ('acct.line_questions', 'acct.subject_visible_line_questions', 'finance');

CREATE TABLE acct.pay_proofs (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL,
    receivable_id uuid NOT NULL,
    file_id uuid NOT NULL,
    filename text NOT NULL,
    uploaded_at timestamp with time zone DEFAULT now() NOT NULL,
    PRIMARY KEY (id),
    CONSTRAINT pay_proofs_filename_check CHECK (btrim(filename) <> ''),
    FOREIGN KEY (tenant_id) REFERENCES core.tenants(id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, receivable_id) REFERENCES acct.receivables(tenant_id, id),
    FOREIGN KEY (tenant_id, file_id) REFERENCES core.files(tenant_id, id)
);
CREATE INDEX ix_pay_proofs_receivable ON acct.pay_proofs (tenant_id, receivable_id, uploaded_at DESC);
CALL core.secure_table('acct.pay_proofs', 'acct');
GRANT SELECT, INSERT ON TABLE acct.pay_proofs TO barista_app;

-- Trang công khai của link thu tiền: đúng các ô được hiện, của đúng khoản mang mã link (core.link_ref()); phiên không phải link ⇒ không dòng nào.
CREATE FUNCTION acct.link_pay() RETURNS TABLE (receivable_id uuid, code text, label text, amount_vnd bigint, paid_vnd bigint, status text, due_on date,
                                              entity_id uuid, holder text, bank text, account_no text, on_papers boolean, accounts bigint)
    LANGUAGE sql STABLE SECURITY DEFINER
    SET search_path TO 'pg_catalog'
    AS $$
    SELECT r.id, r.code, r.label, r.amount_vnd, r.paid_vnd, r.status, r.due_on, r.entity_id, e.name, b.bank, b.account_no, b.on_papers,
           (SELECT count(*) FROM acct.bank_accounts x WHERE x.tenant_id = r.tenant_id AND x.entity_id = r.entity_id AND x.active AND x.account_no <> '')
    FROM acct.receivables r JOIN core.legal_entities e ON e.id = r.entity_id
    LEFT JOIN LATERAL (SELECT b.bank, b.account_no, b.on_papers FROM acct.bank_accounts b
                       WHERE b.tenant_id = r.tenant_id AND b.entity_id = r.entity_id AND b.active AND b.account_no <> ''
                       ORDER BY b.on_papers DESC, b.code LIMIT 1) b ON true
    WHERE core.link_ref() IS NOT NULL AND r.id = core.link_ref() AND r.tenant_id = core.tenant()
$$;
REVOKE ALL ON FUNCTION acct.link_pay() FROM PUBLIC;
GRANT ALL ON FUNCTION acct.link_pay() TO barista_app;
