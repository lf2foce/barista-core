-- module: flow
-- KẾ HOẠCH VỚI ĐỐI TÁC (ADR 0296). Mốc nghiệm thu là một VIỆC đặc biệt (cùng bảng việc: tệp, trao đổi, việc trước dùng lại nguyên), không có bảng mốc riêng.
-- Chỉ thêm cột có mặc định + một bảng mới ⇒ rolling.
ALTER TABLE flow.tasks ADD COLUMN milestone boolean NOT NULL DEFAULT false;
ALTER TABLE flow.tasks ADD COLUMN side text NOT NULL DEFAULT '';
ALTER TABLE flow.tasks ADD COLUMN signed_by text NOT NULL DEFAULT '';
ALTER TABLE flow.tasks ADD COLUMN signed_on date;
ALTER TABLE flow.tasks ADD CONSTRAINT tasks_milestone_in_plan CHECK (NOT milestone OR plan_id IS NOT NULL);
ALTER TABLE flow.tasks ADD CONSTRAINT tasks_side_len CHECK (char_length(side) <= 60);
ALTER TABLE flow.tasks ADD CONSTRAINT tasks_signed_when CHECK ((signed_by = '' AND signed_on IS NULL) OR (milestone AND status = 'done' AND signed_by <> '' AND signed_on IS NOT NULL));
COMMENT ON COLUMN flow.tasks.milestone IS 'Mốc nghiệm thu: chỉ xong khi ghi người ký và ngày ký (flow.sign_milestone)';
COMMENT ON COLUMN flow.tasks.side IS 'Bên thực hiện (tên một bên của kế hoạch); trống = việc nội bộ, không lên trang gửi đối tác';
ALTER TABLE flow.plans ADD COLUMN baseline_at timestamptz;
COMMENT ON COLUMN flow.plans.baseline_at IS 'Lúc chốt hạn gốc: dời hạn sau lúc này mới tính là dời, và phải có lý do. NULL = chưa chốt';

-- Mỗi lần DỜI HẠN một dòng, chỉ ghi nối tiếp: căn cứ khi hai bên rà tiến độ. Hạn gốc của việc = old_due của lần dời đầu tiên sau khi chốt.
CREATE TABLE flow.due_moves (
    tenant_id uuid NOT NULL DEFAULT core.tenant(),
    id bigint GENERATED ALWAYS AS IDENTITY,
    plan_id uuid NOT NULL,
    task_id uuid NOT NULL,
    old_due date NOT NULL,
    new_due date NOT NULL,
    reason text NOT NULL DEFAULT '' CHECK (char_length(reason) <= 500),
    side text NOT NULL DEFAULT '' CHECK (char_length(side) <= 60),
    root_id uuid,
    moved_by uuid REFERENCES core.users(id),
    at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (tenant_id, id),
    CHECK (old_due <> new_due),
    FOREIGN KEY (tenant_id, plan_id) REFERENCES flow.plans(tenant_id, id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id, task_id) REFERENCES flow.tasks(tenant_id, id) ON DELETE CASCADE
);
COMMENT ON COLUMN flow.due_moves.side IS 'Bên làm phát sinh việc dời; trống = không ghi';
COMMENT ON COLUMN flow.due_moves.root_id IS 'Việc được dời làm dòng này dời theo (dời cả chuỗi); NULL = chính nó được dời';
CREATE INDEX due_moves_plan ON flow.due_moves (tenant_id, plan_id, id);
CREATE INDEX due_moves_task ON flow.due_moves (tenant_id, task_id, id);
CALL core.secure_tenant('flow.due_moves');
CREATE POLICY p_task ON flow.due_moves AS RESTRICTIVE
    USING (EXISTS (SELECT 1 FROM flow.tasks t WHERE t.id = due_moves.task_id));
GRANT SELECT, INSERT ON flow.due_moves TO barista_app;
