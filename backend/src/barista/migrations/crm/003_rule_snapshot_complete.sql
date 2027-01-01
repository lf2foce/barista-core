-- module: leadflow
-- Bản chụp luật trên lead phải đủ mọi mục vòng quét đọc. Lead chia trước khi luật có thêm mục thì bản chụp thiếu; điền bằng mức đang áp dụng cho chúng.
-- Chỉ điền mục còn thiếu, không đổi mục đã có. Bản chụp trống (lead vào khi chưa có luật nào khớp) giữ trống. Không đổi bảng ⇒ rolling.
UPDATE leadflow.lead_state
SET rule = '{"calendar": "", "contact_proof": ["any"], "min_talk_s": 0, "remind_before_min": 0, "escalate": false, "grace_min": 0, "accept_min": 0,
             "hide_contact": false, "off_hours": "defer", "duty_days": [1, 2, 3, 4, 5, 6, 7], "duty_open_min": 1080, "duty_close_min": 1320,
             "receivers": "team", "reopen_lost": true, "queue_escalate_min": 240, "followup_recall_hours": 0}'::jsonb || rule
WHERE rule <> '{}'::jsonb
  AND NOT rule ?& ARRAY['calendar', 'contact_proof', 'min_talk_s', 'remind_before_min', 'escalate', 'grace_min', 'accept_min', 'hide_contact', 'off_hours',
                        'duty_days', 'duty_open_min', 'duty_close_min', 'receivers', 'reopen_lost', 'queue_escalate_min', 'followup_recall_hours'];
