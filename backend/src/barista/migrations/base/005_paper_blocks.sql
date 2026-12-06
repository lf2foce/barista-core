-- module: papers
-- ADR 0279 lát 1: MỘT hình nội dung cho giấy khuôn ``official`` — ``content.blocks`` (khối đoạn / bảng, xem ``modules/papers/body.py``). Dòng còn hình cũ
-- (``paragraphs`` · một ``table`` · ``after``) đổi sang ``blocks``, đúng thứ tự, từng chữ; ``receivers`` / ``signature`` / ``requester`` giữ nguyên (thể thức
-- của khuôn in). Mã mới chỉ đọc ``blocks``. Giấy đã cấp số: tệp .docx đóng băng không đổi.
-- CẦN BẢO TRÌ (``deployment.json``, phản biện Codex 06/12): bản cũ chỉ đọc / ghi hình cũ ⇒ không cho bản cũ chạy cùng lúc. Lượt maintenance dừng API +
-- worker cũ, sao lưu DB, rồi mới migrate; quay lui = khôi phục DB từ bản sao lưu rồi mới bật mã cũ (``deploy/ops/deploy.py``) — không có lúc nào mã
-- cũ đọc dòng hình mới hay mã mới đọc dòng hình cũ.

-- Công ty đang đóng băng (chuyển công ty — ADR 0272) từ chối mọi lệnh ghi lên dòng của nó, kể cả migration: dừng rõ ràng thay vì để sót dòng hình cũ.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM papers.documents d JOIN core.tenants t ON t.id = d.tenant_id
               WHERE t.frozen_at IS NOT NULL AND d.layout = 'official' AND NOT d.content ? 'blocks') THEN
        RAISE EXCEPTION 'papers/005: còn giấy hình cũ ở công ty đang đóng băng — xong / huỷ việc chuyển công ty rồi chạy lại migration';
    END IF;
END $$;

UPDATE papers.documents d
   SET content = (d.content - 'paragraphs' - 'table' - 'after') || jsonb_build_object('blocks',
           coalesce((SELECT jsonb_agg(jsonb_build_object('type', 'para', 'text', x.t) ORDER BY x.o)
                       FROM jsonb_array_elements_text(coalesce(d.content -> 'paragraphs', '[]'::jsonb)) WITH ORDINALITY AS x(t, o)), '[]'::jsonb)
           || CASE WHEN jsonb_typeof(d.content -> 'table') = 'object'
                   THEN jsonb_build_array(jsonb_build_object('type', 'table') || (d.content -> 'table')) ELSE '[]'::jsonb END
           || coalesce((SELECT jsonb_agg(jsonb_build_object('type', 'para', 'text', x.t) ORDER BY x.o)
                          FROM jsonb_array_elements_text(coalesce(d.content -> 'after', '[]'::jsonb)) WITH ORDINALITY AS x(t, o)), '[]'::jsonb))
 WHERE d.layout = 'official' AND NOT d.content ? 'blocks';
