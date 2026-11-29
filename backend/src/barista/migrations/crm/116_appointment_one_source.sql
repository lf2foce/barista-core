-- module: crm, schedule — lý do: ADR 0270 mục D — trạng thái + giờ của lịch hẹn có MỘT nguồn là lịch chung (schedule.events nguồn 'crm.appointment'). Trước khi bỏ bản chép ở crm, lịch chung khớp theo hẹn đã chốt ở crm mà lịch còn "đã đặt" (khe của bản cũ — vòng quét crm.heal_appointments từng vá, nay bỏ).
-- crm.appointments chỉ còn phần riêng của CRM: lead, loại hẹn, địa điểm, ghi chú và KẾT QUẢ gặp (``outcome``: '' chưa ghi / 'done' đã gặp / 'missed' khách
-- không tới). Bỏ cột chép ``at`` (ngừng dùng từ crm/074), ``status``, ``closed_at``.
SET LOCAL lock_timeout = '10s';

UPDATE schedule.events e SET status = CASE a.status WHEN 'cancelled' THEN 'cancelled' ELSE 'done' END, closed_at = coalesce(e.closed_at, a.closed_at, now())
FROM crm.appointments a
WHERE e.tenant_id = a.tenant_id AND e.source = 'crm.appointment' AND e.source_ref = a.id::text AND e.status = 'booked' AND a.status <> 'scheduled';

ALTER TABLE crm.appointments ADD COLUMN outcome text NOT NULL DEFAULT '' CONSTRAINT appointments_outcome_check CHECK (outcome IN ('', 'done', 'missed'));
UPDATE crm.appointments SET outcome = status WHERE status IN ('done', 'missed');

DROP INDEX crm.idx_appointments_lead;
DROP INDEX crm.idx_appointments_open;
ALTER TABLE crm.appointments DROP CONSTRAINT appointments_check, DROP CONSTRAINT appointments_status_check, DROP COLUMN at, DROP COLUMN status, DROP COLUMN closed_at;
CREATE INDEX idx_appointments_lead ON crm.appointments (lead_id, created_at DESC);

COMMENT ON COLUMN crm.appointments.outcome IS 'Kết quả gặp do CRM ghi (phần riêng của CRM). Trạng thái sắp tới / đã xong / đã huỷ và giờ hẹn đọc từ lịch chung (schedule.events) — ADR 0270';
