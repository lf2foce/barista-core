-- module: core
-- MỘT CỬA THẢ FILE, MỘT LÔ DUYỆT (ADR 0285 lát 1). Lô = NHẬT KÝ NHẬP (0168) CÓ TRẠNG THÁI — không bảng lô song song:
-- * ``core.import_runs``: ``state`` nháp → đã ghi / bỏ (lần nhập cũ = đã ghi), ``file_id`` tệp gốc trong sổ tệp (0122). Thả lại ĐÚNG tệp (cùng lệnh, cùng sha256)
--   khi lô còn sống ⇒ trỏ về lô cũ (chỉ mục duy nhất dưới đây).
-- * ``core.import_run_rows``: kết quả CHẠY THỬ từng dòng (``verdict``: thêm mới / cập nhật / trùng / lệch / không chắc / thiếu thông tin / lỗi), câu giải thích của
--   máy, NGUỒN từng giá trị (máy đọc / máy ghép / người chọn / người gõ kèm lý do / người được hỏi trả lời), CĂN CỨ lúc chạy thử (0071 — lúc ghi so lại), chỗ
--   trên tệp (trang, dòng, chữ gốc), câu hỏi cho người biết thông tin. ``status`` thêm ``planned`` (chưa ghi) và ``skipped`` (người bỏ dòng).
-- Chỉ thêm cột (mặc định giữ nghĩa cũ) + nới ràng buộc ⇒ bản cũ chạy cùng lúc được (rolling).

ALTER TABLE core.import_runs
    ADD COLUMN state text DEFAULT 'committed'::text NOT NULL,
    ADD COLUMN file_id uuid,
    ADD COLUMN decided_by uuid,
    ADD COLUMN decided_at timestamp with time zone;
ALTER TABLE core.import_runs ADD CONSTRAINT import_runs_state_check CHECK (state = ANY (ARRAY['draft'::text, 'committed'::text, 'discarded'::text]));
ALTER TABLE core.import_runs ADD CONSTRAINT import_runs_file_fkey FOREIGN KEY (tenant_id, file_id) REFERENCES core.files(tenant_id, id);
ALTER TABLE core.import_runs ADD CONSTRAINT import_runs_decided_by_fkey FOREIGN KEY (decided_by) REFERENCES core.users(id);
CREATE UNIQUE INDEX uq_import_runs_dropped_file ON core.import_runs USING btree (tenant_id, command, file_sha256)
    WHERE file_id IS NOT NULL AND state <> 'discarded';
CREATE INDEX idx_import_runs_command ON core.import_runs USING btree (tenant_id, command, started_at DESC) WHERE file_id IS NOT NULL;
COMMENT ON COLUMN core.import_runs.state IS 'Lô (ADR 0285): draft = đã chạy thử, chưa ghi; committed = đã bấm ghi (dòng còn lại vẫn xử lý được); discarded = bỏ';

ALTER TABLE core.import_run_rows
    ADD COLUMN verdict text,
    ADD COLUMN note text DEFAULT ''::text NOT NULL,
    ADD COLUMN sources jsonb DEFAULT '{}'::jsonb NOT NULL,
    ADD COLUMN basis jsonb,
    ADD COLUMN place jsonb,
    ADD COLUMN review jsonb DEFAULT '{}'::jsonb NOT NULL,
    ADD COLUMN ask jsonb,
    ADD COLUMN decided_by uuid,
    ADD COLUMN decided_at timestamp with time zone;
ALTER TABLE core.import_run_rows ADD CONSTRAINT import_run_rows_verdict_check
    CHECK (verdict IS NULL OR verdict = ANY (ARRAY['create'::text, 'update'::text, 'duplicate'::text, 'mismatch'::text, 'unsure'::text, 'missing'::text, 'error'::text]));
ALTER TABLE core.import_run_rows DROP CONSTRAINT import_run_rows_status_check;
ALTER TABLE core.import_run_rows ADD CONSTRAINT import_run_rows_status_check CHECK (status = ANY (ARRAY['ok'::text, 'pending_approval'::text, 'proposed'::text,
    'invalid'::text, 'conflict'::text, 'denied'::text, 'not_found'::text, 'error'::text, 'failed'::text, 'planned'::text, 'skipped'::text]));
ALTER TABLE core.import_run_rows ADD CONSTRAINT import_run_rows_decided_by_fkey FOREIGN KEY (decided_by) REFERENCES core.users(id);
CREATE INDEX idx_import_run_rows_ask ON core.import_run_rows USING btree (((ask ->> 'id'))) WHERE ask IS NOT NULL;
COMMENT ON COLUMN core.import_run_rows.sources IS 'Nguồn từng giá trị (ADR 0285 C3): {trường: {from: file|match|pick|typed|answer, by?, why?, differs?}}';
COMMENT ON COLUMN core.import_run_rows.basis IS 'Căn cứ (0071) của dòng lúc chạy thử — lúc ghi tính lại, lệch ⇒ "căn cứ đã đổi", không ghi';
GRANT UPDATE (status, error, data, ref, verdict, note, sources, basis, place, review, ask, decided_by, decided_at) ON TABLE core.import_run_rows TO barista_app;
GRANT DELETE ON TABLE core.import_run_rows TO barista_app;

-- Lô và câu hỏi là LOẠI HỒ SƠ (ADR 0270 mục A): lệnh trên lô mang khoá hồ sơ ``core.import_batch`` trên nhật ký thao tác (ai thả, ai sửa / chọn / hỏi, ai ghi);
-- câu hỏi cho người biết là hồ sơ ``core.import_question`` (việc của người được hỏi bám vào). Thấy hồ sơ (trao đổi trên hồ sơ — 0046): người thả / người ghi lô;
-- người hỏi / người được hỏi của câu hỏi. Người có quyền lệnh đích xem lô qua truy vấn (kiểm quyền ở lõi), không qua hàm này.
CREATE FUNCTION core.subject_visible_import_batch(id uuid) RETURNS boolean
    LANGUAGE sql STABLE
    AS $_$ SELECT EXISTS (SELECT 1 FROM core.import_runs r WHERE r.id = $1 AND (r.by_user = core.me() OR r.decided_by = core.me())) $_$;
CREATE FUNCTION core.subject_visible_import_question(id uuid) RETURNS boolean
    LANGUAGE sql STABLE
    AS $_$ SELECT EXISTS (SELECT 1 FROM core.import_run_rows r WHERE r.ask ->> 'id' = $1::text
                         AND (r.ask ->> 'to' = core.me()::text OR r.ask ->> 'by' = core.me()::text)) $_$;
INSERT INTO core.subject_kinds (kind, visible_fn, pack) VALUES ('core.import_batch', 'core.subject_visible_import_batch', 'base'),
                                                              ('core.import_question', 'core.subject_visible_import_question', 'base');
