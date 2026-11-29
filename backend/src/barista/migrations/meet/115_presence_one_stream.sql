-- module: meet — ADR 0269 (P5): "ai vào / ra cuộc gọi lúc nào" là MỘT luồng sự kiện chỉ-thêm (meet.presence). Trước: lượt BẤM tham gia / rời của thành viên
-- nằm ở meet.participants, lượt MÁY BÁO nối được / mất nối / kết thúc ở meet.presence — cùng (cuộc gọi, người, sự kiện, nguồn, giờ), cùng RLS (con của
-- meet.calls), cùng người ghi, và cuộc gọi trực tiếp đọc CẢ HAI để dựng một sự thật (meet._facts). Cột ``source`` phân biệt: 'click' = người bấm (không
-- ghế, sự kiện join / leave, luôn là thành viên) · 'client' = máy báo (có ghế; thành viên hoặc lời mời). Ràng buộc và chính sách "chỉ ghi cho chính
-- mình" giữ nguyên nghĩa cho từng nguồn. Bản cũ chạy song song còn đọc / ghi meet.participants ⇒ DỪNG dịch vụ (deployment.json).
SET LOCAL lock_timeout = '10s';

ALTER TABLE meet.presence
    ALTER COLUMN seat DROP NOT NULL,
    ALTER COLUMN source DROP DEFAULT,
    DROP CONSTRAINT presence_event_check,
    DROP CONSTRAINT presence_source_check,
    DROP CONSTRAINT presence_check;
ALTER TABLE meet.presence ADD CONSTRAINT presence_stream_check CHECK (
    CASE source WHEN 'click' THEN event IN ('join', 'leave') AND seat IS NULL AND user_id IS NOT NULL AND invite_id IS NULL
                              AND detail = '' AND client_at IS NULL
                WHEN 'client' THEN event IN ('connected', 'disconnected', 'ended') AND seat IS NOT NULL AND (user_id IS NULL) <> (invite_id IS NULL)
                ELSE false END);

-- lượt bấm cũ: giữ nguyên thứ tự và giờ (thứ tự đọc theo id trong TỪNG nguồn — hai nguồn không so id với nhau)
INSERT INTO meet.presence (tenant_id, call_id, user_id, event, source, at)
SELECT tenant_id, call_id, user_id, event, 'click', at FROM meet.participants ORDER BY id;
DROP TABLE meet.participants;

-- chỉ ghi được việc của chính mình: bấm ⇒ đúng mình (người ngoài vào bằng link không bấm); máy báo ⇒ đúng ghế của mình, đúng tư cách (thành viên / lời mời)
DROP POLICY p_self ON meet.presence;
CREATE POLICY p_self ON meet.presence AS RESTRICTIVE FOR INSERT
 WITH CHECK (CASE WHEN source = 'click' THEN (SELECT core.link_ref()) IS NULL AND user_id = (SELECT core.me())
                  WHEN (SELECT core.link_ref()) IS NULL THEN seat = meet.my_seat(call_id) AND user_id = (SELECT core.me()) AND invite_id IS NULL
                  ELSE seat = meet.my_seat(call_id) AND invite_id = (SELECT core.link_ref()) AND user_id IS NULL END);
DROP INDEX meet.presence_call;
CREATE INDEX presence_call ON meet.presence (call_id, source, id);
