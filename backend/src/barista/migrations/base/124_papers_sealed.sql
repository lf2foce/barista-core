-- module: papers — ADR 0269 (P4): bản chốt lúc ban hành là MỘT cột của chính tờ giấy (papers.documents.sealed), không còn hai bảng
-- papers.revisions (chỉ ghi, không ai đọc) + papers.fields (đọc đúng một chỗ, nguyên bộ theo giấy — không truy vấn theo khoá). Từ ADR 0251 mỗi giấy chỉ
-- có MỘT bản chốt nên "bản thứ mấy" (documents.rev, files.rev) cũng hết nghĩa. sealed = {khoá ô: {label, kind, value, display, origin, source,
-- reason, entered_by, entered_at}} — ảnh chụp đóng băng đọc nguyên khối; NULL = giấy chưa cấp số / giấy không theo mẫu. Sổ dữ kiện người nhập của
-- bản đang lập (papers.entries, chỉ thêm, đọc theo khoá) GIỮ. Bản cũ chạy song song còn đọc / ghi hai bảng bị bỏ ⇒ DỪNG dịch vụ (deployment.json).
SET LOCAL lock_timeout = '10s';

ALTER TABLE papers.documents ADD COLUMN sealed jsonb CHECK (sealed IS NULL OR jsonb_typeof(sealed) = 'object');
UPDATE papers.documents d SET sealed = s.cells
  FROM (SELECT f.document_id, f.rev,
               jsonb_object_agg(f.key, jsonb_build_object('label', f.label, 'kind', f.kind, 'value', f.value, 'display', f.display, 'origin', f.origin,
                                                          'source', f.source, 'reason', f.reason, 'entered_by', f.entered_by, 'entered_at', f.entered_at)) AS cells
          FROM papers.fields f GROUP BY f.document_id, f.rev) s
 WHERE s.document_id = d.id AND s.rev = d.rev AND d.status <> 'draft';

DROP TABLE papers.fields, papers.revisions;
ALTER TABLE papers.documents DROP COLUMN rev;
ALTER TABLE papers.files DROP COLUMN rev;
