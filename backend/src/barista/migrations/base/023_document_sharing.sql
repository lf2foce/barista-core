-- module: core
-- CHIA SẺ TÀI LIỆU (ADR 0299): một cửa cho mọi loại tài liệu mà module khai bằng ``Module.document``. Tài liệu vẫn là của module; ở đây chỉ ghi "ai chia cho ai".
-- * core.document_shares: đồng nghiệp xem bản đang làm. Không mở luật đọc của module: lõi dựng bản xem bằng quyền NGƯỜI CHIA rồi đưa ảnh trang.
-- * core.document_sends: người ngoài công ty xem một bản CỐ ĐỊNH, mỗi dòng một link (core.public_links). Gắn một email ⇒ mở bằng mã gửi vào email đó;
--   ``anyone`` ⇒ ai cầm link cũng xem được (khách chỉ dùng Zalo), chỉ khi công ty bật.
-- Chỉ thêm bảng ⇒ rolling.
CREATE TABLE core.document_shares (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id   uuid NOT NULL DEFAULT core.tenant() REFERENCES core.tenants (id) ON DELETE CASCADE,
    doc_kind    text NOT NULL CHECK (doc_kind ~ '^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$'),
    doc_id      uuid NOT NULL,
    shared_by   uuid NOT NULL DEFAULT core.me() REFERENCES core.users (id) ON DELETE CASCADE,
    user_id     uuid NOT NULL REFERENCES core.users (id) ON DELETE CASCADE,
    note        text NOT NULL DEFAULT '' CHECK (length(note) <= 1000),
    created_at  timestamptz NOT NULL DEFAULT now(),
    revoked_at  timestamptz,
    CHECK (user_id <> shared_by)
);
CREATE UNIQUE INDEX document_shares_live ON core.document_shares (tenant_id, doc_kind, doc_id, shared_by, user_id) WHERE revoked_at IS NULL;
CREATE INDEX idx_document_shares_to ON core.document_shares (tenant_id, user_id, created_at DESC) WHERE revoked_at IS NULL;
CREATE INDEX idx_document_shares_by ON core.document_shares (tenant_id, shared_by, created_at DESC) WHERE revoked_at IS NULL;
ALTER TABLE core.document_shares ENABLE ROW LEVEL SECURITY;
ALTER TABLE core.document_shares FORCE ROW LEVEL SECURITY;
CREATE POLICY p_read ON core.document_shares FOR SELECT USING (tenant_id = (SELECT core.tenant()) AND (SELECT core.link_ref()) IS NULL AND (SELECT core.me()) IN (shared_by, user_id));
CREATE POLICY p_add ON core.document_shares FOR INSERT WITH CHECK (tenant_id = (SELECT core.tenant()) AND (SELECT core.link_ref()) IS NULL AND shared_by = (SELECT core.me()));
CREATE POLICY p_stop ON core.document_shares FOR UPDATE USING (tenant_id = (SELECT core.tenant()) AND (SELECT core.link_ref()) IS NULL AND shared_by = (SELECT core.me()));
GRANT SELECT, INSERT ON core.document_shares TO barista_app;
GRANT UPDATE (revoked_at, note) ON core.document_shares TO barista_app;

CREATE TABLE core.document_sends (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id        uuid NOT NULL DEFAULT core.tenant() REFERENCES core.tenants (id) ON DELETE CASCADE,
    doc_kind         text NOT NULL CHECK (doc_kind ~ '^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$'),
    doc_id           uuid NOT NULL,
    title            text NOT NULL CHECK (length(title) <= 300),
    sent_by          uuid NOT NULL DEFAULT core.me() REFERENCES core.users (id) ON DELETE CASCADE,
    email            text NOT NULL DEFAULT '',
    anyone           boolean NOT NULL DEFAULT false,                                      -- link mở: không email, không mã
    label            text NOT NULL DEFAULT '' CHECK (length(label) <= 120),               -- link mở gửi ai, chỉ người gửi thấy
    customer_kind    text NOT NULL DEFAULT '',                                            -- tài liệu làm riêng cho khách nào: lần mở đầu báo người phụ trách
    customer_id      uuid,
    note             text NOT NULL DEFAULT '' CHECK (length(note) <= 1000),
    take             text NOT NULL CHECK (take IN ('none', 'pdf', 'original')),          -- người nhận tải được gì: không gì cả, bản PDF, hay cả bản sửa được
    view_file_id     uuid,                                                                -- bản xem (PDF hoặc ảnh); NULL = loại tệp chỉ tải về được
    original_file_id uuid,                                                                -- bản sửa được, chỉ cất khi người gửi cho tải
    stamp            text NOT NULL,                                                       -- dấu của tài liệu lúc chụp: khác dấu hiện tại ⇒ "bản đã gửi cũ hơn"
    taken_at         timestamptz NOT NULL DEFAULT now(),
    created_at       timestamptz NOT NULL DEFAULT now(),
    expires_at       timestamptz NOT NULL,
    revoked_at       timestamptz,
    mail_state       text NOT NULL DEFAULT 'off' CHECK (mail_state IN ('off', 'sending', 'sent', 'failed')),
    opens            integer NOT NULL DEFAULT 0 CHECK (opens >= 0),
    first_opened_at  timestamptz,
    last_opened_at   timestamptz,
    downloads        integer NOT NULL DEFAULT 0 CHECK (downloads >= 0),
    CHECK (revoked_at IS NOT NULL OR view_file_id IS NOT NULL OR original_file_id IS NOT NULL),   -- thu hồi thì bỏ tham chiếu để kho dọn được tệp
    CHECK (CASE WHEN anyone THEN email = '' ELSE length(email) BETWEEN 3 AND 254 END),
    CHECK ((customer_kind = '') = (customer_id IS NULL)),
    UNIQUE (tenant_id, id),
    FOREIGN KEY (tenant_id, view_file_id) REFERENCES core.files (tenant_id, id),
    FOREIGN KEY (tenant_id, original_file_id) REFERENCES core.files (tenant_id, id)
);
CREATE INDEX idx_document_sends_by ON core.document_sends (tenant_id, sent_by, created_at DESC);
CREATE INDEX idx_document_sends_doc ON core.document_sends (tenant_id, doc_kind, doc_id);
CREATE INDEX idx_document_sends_view_file ON core.document_sends (view_file_id);
CREATE INDEX idx_document_sends_original_file ON core.document_sends (original_file_id);
ALTER TABLE core.document_sends ENABLE ROW LEVEL SECURITY;
ALTER TABLE core.document_sends FORCE ROW LEVEL SECURITY;
CREATE POLICY p_own ON core.document_sends USING (tenant_id = (SELECT core.tenant()) AND (SELECT core.link_ref()) IS NULL AND sent_by = (SELECT core.me()))
                                      WITH CHECK (tenant_id = (SELECT core.tenant()) AND (SELECT core.link_ref()) IS NULL AND sent_by = (SELECT core.me()));
CREATE POLICY p_link ON core.document_sends FOR SELECT USING (tenant_id = (SELECT core.tenant()) AND (SELECT core.link_ref()) IS NOT NULL AND id = (SELECT core.link_ref())
                                                              AND revoked_at IS NULL AND expires_at > now());
CREATE POLICY p_link_count ON core.document_sends FOR UPDATE USING (tenant_id = (SELECT core.tenant()) AND (SELECT core.link_ref()) IS NOT NULL AND id = (SELECT core.link_ref())
                                                                    AND revoked_at IS NULL AND expires_at > now());
GRANT SELECT, INSERT ON core.document_sends TO barista_app;
GRANT UPDATE (title, note, take, view_file_id, original_file_id, stamp, taken_at, expires_at, revoked_at, mail_state, opens, first_opened_at, last_opened_at, downloads)
    ON core.document_sends TO barista_app;

-- Nhật ký: ai mở, tải, lúc nào, bằng máy gì. Chỉ thêm.
CREATE TABLE core.document_send_events (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id  uuid NOT NULL DEFAULT core.tenant() REFERENCES core.tenants (id) ON DELETE CASCADE,
    send_id    uuid NOT NULL,
    what       text NOT NULL CHECK (what IN ('sent', 'open', 'download', 'refreshed', 'revoked')),
    device     text NOT NULL DEFAULT '' CHECK (length(device) <= 60),
    at         timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (tenant_id, send_id) REFERENCES core.document_sends (tenant_id, id) ON DELETE CASCADE
);
CREATE INDEX idx_document_send_events ON core.document_send_events (send_id, at DESC);
CALL core.secure_child('core.document_send_events', 'core.document_sends', 'send_id');
GRANT SELECT, INSERT ON core.document_send_events TO barista_app;

-- Thiết bị đã nhập đúng mã: 8 giờ, chỉ giữ mã băm. Thu hồi lượt gửi ⇒ dòng cha khuất ⇒ phiên hết hiệu lực theo.
CREATE TABLE core.document_send_devices (
    token_hash bytea PRIMARY KEY,
    tenant_id  uuid NOT NULL DEFAULT core.tenant() REFERENCES core.tenants (id) ON DELETE CASCADE,
    send_id    uuid NOT NULL,
    expires_at timestamptz NOT NULL,
    FOREIGN KEY (tenant_id, send_id) REFERENCES core.document_sends (tenant_id, id) ON DELETE CASCADE
);
CREATE INDEX idx_document_send_devices ON core.document_send_devices (send_id);
CALL core.secure_child('core.document_send_devices', 'core.document_sends', 'send_id');
GRANT SELECT, INSERT, DELETE ON core.document_send_devices TO barista_app;
