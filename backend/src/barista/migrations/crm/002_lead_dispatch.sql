-- module: leadflow
-- Chia lead sâu hơn (ADR 0294): luật khai thêm khách cũ giữ ai, tuổi lead tối đa còn tự chia, thu hồi lead bỏ lửng, bỏ qua người để lead quá hạn, giao khác
-- gợi ý phải ghi lý do; cách nhận thứ ba "người phụ trách chiến dịch chia" (hàng chờ có CHỦ là một người). Chỉ THÊM: cột mới có mặc định = hành vi cũ, hai
-- ràng buộc và danh sách loại sự kiện chỉ nới rộng ⇒ bản cũ chạy song song lúc chuyển không hỏng.

ALTER TABLE leadflow.rules
    ADD COLUMN keep_owner text DEFAULT 'any' NOT NULL,
    ADD COLUMN max_age_days integer DEFAULT 0 NOT NULL,
    ADD COLUMN followup_recall_hours integer DEFAULT 0 NOT NULL,
    ADD COLUMN stale_days integer DEFAULT 0 NOT NULL,
    ADD COLUMN require_reason boolean DEFAULT false NOT NULL,
    ADD CONSTRAINT rules_keep_owner_check CHECK (keep_owner IN ('any', 'receivers')),
    ADD CONSTRAINT rules_max_age_days_check CHECK (max_age_days BETWEEN 0 AND 365),
    ADD CONSTRAINT rules_followup_recall_hours_check CHECK (followup_recall_hours BETWEEN 0 AND 2160),
    ADD CONSTRAINT rules_stale_days_check CHECK (stale_days BETWEEN 0 AND 90),
    DROP CONSTRAINT rules_mode_check,
    ADD CONSTRAINT rules_mode_check CHECK (mode IN ('auto', 'coordinator', 'campaign')),
    DROP CONSTRAINT rules_coord_team,
    ADD CONSTRAINT rules_coord_team CHECK (mode <> 'coordinator' OR coord_team_id IS NOT NULL);
COMMENT ON COLUMN leadflow.rules.keep_owner IS 'Khách CŨ để lại lead mới (ADR 0294): any = giữ người đang chăm; receivers = chỉ giữ khi người đó cũng thuộc người nhận của luật, không thì chia theo luật và khách vẫn của người đang chăm';
COMMENT ON COLUMN leadflow.rules.max_age_days IS 'Lead khách để lại quá ngần này ngày thì KHÔNG tự chia lần đầu, chờ người quyết (ADR 0294) — 0 = không giới hạn';
COMMENT ON COLUMN leadflow.rules.followup_recall_hours IS 'Quá hạn chăm sóc lại thêm ngần này giờ làm việc mà vẫn im ⇒ thu hồi (ADR 0294) — 0 = chỉ nhắc, không thu hồi';
COMMENT ON COLUMN leadflow.rules.stale_days IS 'Người đang để lead quá hạn chăm sóc lại hơn ngần này ngày thì bị bỏ qua khi chia (ADR 0294) — 0 = không xét';

ALTER TABLE leadflow.lead_state ADD COLUMN queue_user_id uuid REFERENCES core.users(id);
COMMENT ON COLUMN leadflow.lead_state.queue_user_id IS 'Lead chờ chia thuộc về MỘT người (người phụ trách chiến dịch — ADR 0294). Người này đọc / chia qua thao tác riêng, không qua RLS của crm.leads';
CREATE INDEX idx_lead_state_queue_user ON leadflow.lead_state (tenant_id, queue_user_id) WHERE status = 'queued' AND queue_user_id IS NOT NULL;

ALTER TABLE leadflow.sla_events DROP CONSTRAINT sla_events_kind_check;
ALTER TABLE leadflow.sla_events ADD CONSTRAINT sla_events_kind_check CHECK (kind IN (
    'assigned', 'queued', 'first_call_met', 'first_call_breached', 'recalled', 'followup_breached', 'reminded', 'escalated', 'accepted', 'accept_missed',
    'returned', 'reopened', 'handed_over', 'stepped', 'invited', 'claimed', 'released', 'junked', 'plan_changed'));
