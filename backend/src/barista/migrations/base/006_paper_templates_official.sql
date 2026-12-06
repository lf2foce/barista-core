-- module: papers
-- ADR 0279 lát 2: câu chữ giấy của gói thành MẪU công ty sửa được + một hình lưu cho mọi khuôn.
-- (1) Mẫu mang khuôn in (``contract`` hợp đồng / biên bản · ``official`` công văn / giấy đề nghị theo NĐ 30) và dãy số (mẫu mặc định của gói giữ dãy
--     của loại giấy đã có — số không đếm lại); phiên bản mẫu mang phần thể thức có ô {{…}}: Kính gửi, trích yếu, nơi nhận. Chỉ thêm cột.
-- (2) Hình lưu một: khối ký ``signers`` = [{who, name}] cho cả công văn (thay ``signature`` / ``requester``) lẫn hợp đồng (thay mảng chữ); tài liệu gửi
--     khách ``handout.sections`` ⇒ ``handout.blocks`` (khối của thân giấy — ``modules/papers/body.py``), đúng thứ tự: tiêu đề · bảng · từng dòng.
-- CẦN BẢO TRÌ (``deployment.json``): bản cũ chỉ đọc / ghi hình cũ ⇒ không chạy cùng lúc với bản mới. Giấy đã cấp số: tệp .docx đóng băng không đổi.

ALTER TABLE papers.templates
    ADD COLUMN layout text NOT NULL DEFAULT 'contract' CONSTRAINT templates_layout_check CHECK (layout IN ('contract', 'official')),
    ADD COLUMN series text NOT NULL DEFAULT '' CONSTRAINT templates_series_check CHECK (series = '' OR (series ~ '^[a-z][a-z_]{1,39}$' AND series <> 'letter'
                                                                                                       AND series !~ '^mau_'));
CREATE UNIQUE INDEX templates_series_key ON papers.templates (tenant_id, series) WHERE series <> '';
-- viết tắt trong số ký hiệu của mẫu nhận chữ hoa tiếng Việt không dấu thanh (giấy của gói đã in ĐNTƯ — đề nghị tạm ứng — giữ nguyên khi thành mẫu)
ALTER TABLE papers.templates DROP CONSTRAINT templates_abbr_check,
    ADD CONSTRAINT templates_abbr_check CHECK (abbr ~ '^[A-ZĐƯƠĂÂÊÔ0-9]{0,12}$');

ALTER TABLE papers.template_versions
    ADD COLUMN recipient text NOT NULL DEFAULT '' CONSTRAINT template_versions_recipient_check CHECK (length(recipient) <= 300),
    ADD COLUMN summary text NOT NULL DEFAULT '' CONSTRAINT template_versions_summary_check CHECK (length(summary) <= 300),
    ADD COLUMN receivers text[] NOT NULL DEFAULT '{}' CONSTRAINT template_versions_receivers_check CHECK (cardinality(receivers) <= 8);
GRANT UPDATE (recipient, summary, receivers) ON TABLE papers.template_versions TO barista_app;   -- bản nháp sửa được như thân mẫu

-- giấy lập cho MỘT PHẦN của hồ sơ (vd đề nghị thanh toán MỘT khoản phí của giao dịch): gói sở hữu hồ sơ đọc ``ref``; gói góp ô (``papers.field_extra``)
-- nhận thêm ``ref_part`` để số góp đúng phần đó — giữ suốt từ lúc lập tới lúc xem lại và cấp số (căn cứ). Trống = cả hồ sơ.
ALTER TABLE papers.documents
    ADD COLUMN ref_part text NOT NULL DEFAULT '' CONSTRAINT documents_ref_part_check CHECK (length(ref_part) <= 80);

-- PHÁP NHÂN ĐỨNG TÊN giấy (công ty nhiều pháp nhân): giấy lập từ hồ sơ mang pháp nhân của hồ sơ — tên trên đầu giấy, số ký hiệu, người ký, tài khoản nhận
-- tiền đều của pháp nhân đó (trước: luôn pháp nhân mặc định trong khi thân giấy nêu pháp nhân của hồ sơ). Trống = pháp nhân mặc định.
ALTER TABLE papers.documents ADD COLUMN entity_id uuid;
ALTER TABLE papers.documents ADD CONSTRAINT documents_entity_id_fkey FOREIGN KEY (tenant_id, entity_id) REFERENCES core.legal_entities(tenant_id, id);

-- Công ty đang đóng băng (chuyển công ty — ADR 0272) từ chối mọi lệnh ghi lên dòng của nó, kể cả migration: dừng rõ ràng thay vì để sót dòng hình cũ.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM papers.documents d JOIN core.tenants t ON t.id = d.tenant_id
               WHERE t.frozen_at IS NOT NULL
                 AND ((d.layout = 'official' AND d.content ? 'signature')
                      OR (d.layout = 'contract' AND jsonb_typeof(d.content -> 'signers' -> 0) = 'string')
                      OR (d.layout = 'handout' AND d.content -> 'handout' ? 'sections'))) THEN
        RAISE EXCEPTION 'papers/006: còn giấy hình cũ ở công ty đang đóng băng — xong / huỷ việc chuyển công ty rồi chạy lại migration';
    END IF;
END $$;

-- công văn / giấy gói soạn: kiểu ký ⇒ các bên ký (một người ký theo chức vụ = danh sách rỗng)
UPDATE papers.documents d
   SET content = (d.content - 'signature' - 'requester') || jsonb_build_object('signers', CASE d.content ->> 'signature'
           WHEN 'two_party' THEN jsonb_build_array(jsonb_build_object('who', 'ĐẠI DIỆN BÊN A', 'name', ''), jsonb_build_object('who', 'ĐẠI DIỆN BÊN B', 'name', ''))
           WHEN 'requester' THEN jsonb_build_array(jsonb_build_object('who', 'NGƯỜI ĐỀ NGHỊ', 'name', coalesce(d.content ->> 'requester', '')),
                                                   jsonb_build_object('who', 'KẾ TOÁN', 'name', ''), jsonb_build_object('who', 'GIÁM ĐỐC DUYỆT', 'name', ''))
           ELSE '[]'::jsonb END)
 WHERE d.layout = 'official' AND d.content ? 'signature';

-- giấy theo mẫu khuôn hợp đồng: nhãn bên ký ⇒ {who, name}
UPDATE papers.documents d
   SET content = jsonb_set(d.content, '{signers}', coalesce((SELECT jsonb_agg(jsonb_build_object('who', x.w, 'name', '') ORDER BY x.o)
                                                             FROM jsonb_array_elements_text(d.content -> 'signers') WITH ORDINALITY AS x(w, o)), '[]'::jsonb))
 WHERE d.layout = 'contract' AND jsonb_typeof(d.content -> 'signers' -> 0) = 'string';

-- tài liệu gửi khách: mục ⇒ khối (tiêu đề · bảng, cột cuối căn phải · từng dòng là một đoạn; mục ghi chú in nghiêng)
UPDATE papers.documents d
   SET content = jsonb_set(d.content, '{handout}', ((d.content -> 'handout') - 'sections') || jsonb_build_object('blocks', coalesce((
           SELECT jsonb_agg(z.b ORDER BY s.o, z.n)
             FROM jsonb_array_elements(d.content -> 'handout' -> 'sections') WITH ORDINALITY AS s(x, o),
                  LATERAL (
                      SELECT jsonb_build_object('type', 'heading', 'text', s.x ->> 'title') AS b, 0 AS n
                       WHERE coalesce(s.x ->> 'title', '') <> ''
                      UNION ALL
                      SELECT jsonb_build_object('type', 'table', 'columns', s.x -> 'table' -> 'columns', 'rows', s.x -> 'table' -> 'rows',
                                                'align', (SELECT jsonb_agg(CASE WHEN i = jsonb_array_length(s.x -> 'table' -> 'columns') THEN 'r' ELSE 'l' END
                                                                           ORDER BY i)
                                                            FROM generate_series(1, jsonb_array_length(s.x -> 'table' -> 'columns')) AS i))
                             || CASE WHEN jsonb_array_length(coalesce(s.x -> 'table' -> 'total', '[]'::jsonb)) > 0
                                     THEN jsonb_build_object('total', s.x -> 'table' -> 'total') ELSE '{}'::jsonb END, 1
                       WHERE jsonb_typeof(s.x -> 'table') = 'object'
                      UNION ALL
                      SELECT jsonb_build_object('type', 'para', 'text', l.t)
                             || CASE WHEN coalesce((s.x ->> 'note')::boolean, false)
                                     THEN jsonb_build_object('runs', jsonb_build_array(jsonb_build_object('t', l.t, 'i', true))) ELSE '{}'::jsonb END, 1 + l.k
                        FROM jsonb_array_elements_text(coalesce(s.x -> 'lines', '[]'::jsonb)) WITH ORDINALITY AS l(t, k)
                  ) AS z), '[]'::jsonb)))
 WHERE d.layout = 'handout' AND d.content -> 'handout' ? 'sections';
