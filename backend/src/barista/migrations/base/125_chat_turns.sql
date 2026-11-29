-- module: core — ADR 0269 (J3): mỗi LƯỢT của cuộc trò chuyện với trợ lý là một dòng (core.chat_turns), không còn cả cuộc là MỘT mảng jsonb trên
-- core.chat_threads.turns. Trước: thêm một lượt / người bấm quyết một thẻ đề xuất là ghi lại NGUYÊN mảng (chi phí theo độ dài cả cuộc, mỗi lần một bản
-- TOAST mới), không giữ hạn / đếm theo lượt được. Nay: lượt mới = dòng mới (seq tăng dần trong cuộc, cấp khi đang giữ khoá dòng cuộc trò chuyện ⇒ liền
-- nhau, không trùng); lượt còn thẻ chờ quyết / chạy tiếp chỉ ghi lại ĐÚNG dòng của nó. Thân lượt (chữ, thẻ, bước, lịch sử nguyên văn cho model, thẻ chờ)
-- vẫn là jsonb đọc nguyên khối. Quyền như cuộc trò chuyện: riêng từng người (con của core.chat_threads — RLS user_id = core.me()); không xoá từng lượt
-- (xoá cuộc / công ty thì theo). Bản cũ chạy song song còn đọc / ghi cột turns ⇒ DỪNG dịch vụ (deployment.json).
SET LOCAL lock_timeout = '10s';

ALTER TABLE core.chat_threads ADD CONSTRAINT chat_threads_tenant_id_id_key UNIQUE (tenant_id, id);
CREATE TABLE core.chat_turns (
    tenant_id  uuid NOT NULL DEFAULT core.tenant() REFERENCES core.tenants(id) ON DELETE CASCADE,
    thread_id  uuid NOT NULL,
    seq        integer NOT NULL CHECK (seq >= 1),
    body       jsonb NOT NULL CHECK (jsonb_typeof(body) = 'object'),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (thread_id, seq),
    FOREIGN KEY (tenant_id, thread_id) REFERENCES core.chat_threads (tenant_id, id) ON DELETE CASCADE
);
CALL core.secure_child('core.chat_turns', 'core.chat_threads', 'thread_id');
GRANT SELECT, INSERT ON core.chat_turns TO barista_app;
GRANT UPDATE (body) ON core.chat_turns TO barista_app;

INSERT INTO core.chat_turns (tenant_id, thread_id, seq, body, created_at)
SELECT c.tenant_id, c.id, row_number() OVER (PARTITION BY c.id ORDER BY t.n), t.body, c.created_at
  FROM core.chat_threads c CROSS JOIN LATERAL jsonb_array_elements(c.turns) WITH ORDINALITY AS t(body, n)
 WHERE jsonb_typeof(c.turns) = 'array' AND jsonb_typeof(t.body) = 'object';
ALTER TABLE core.chat_threads DROP COLUMN turns;
