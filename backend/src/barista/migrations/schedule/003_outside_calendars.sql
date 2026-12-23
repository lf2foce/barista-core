-- module: schedule
-- GIỜ BẬN TỪ LỊCH NGOÀI (ADR 0293): người dùng tự nối lịch Google / Outlook / Apple của mình; Barista giữ ĐÚNG khoảng giờ bận — không tên việc, không địa
-- điểm, không người tham dự. Không phải lịch của Barista: không sửa, không huỷ ở đây; mỗi lần đọc lại thì khớp theo nguồn.
-- * Người khác chỉ thấy qua ``schedule.blocks`` / ``schedule.busy_span`` như mọi khối "Bận" (0158); đọc thẳng bảng chỉ chính người đó và quyền hệ thống.
-- * Sống theo KẾT NỐI: gỡ kết nối (người đó ngắt, nghỉ việc) ⇒ giờ bận mất theo, không ai phải nhớ dọn.
-- * Bận MỀM (``hard = false``): cảnh báo trùng giờ, xếp sau khi tìm giờ — không chặn đặt lịch.
-- Chỉ thêm bảng + thêm nguồn vào hai hàm (kiểu trả về giữ nguyên) ⇒ rolling.
CREATE TABLE schedule.outside_busy (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    tenant_id uuid DEFAULT core.tenant() NOT NULL REFERENCES core.tenants(id) ON DELETE CASCADE,
    connection_id uuid NOT NULL,
    user_id uuid NOT NULL REFERENCES core.users(id),
    starts_at timestamp with time zone NOT NULL,
    ends_at timestamp with time zone NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (tenant_id, connection_id, starts_at, ends_at),
    CONSTRAINT outside_busy_span_check CHECK (ends_at > starts_at),
    FOREIGN KEY (tenant_id, connection_id) REFERENCES connectors.connections(tenant_id, id) ON DELETE CASCADE
);
CREATE INDEX idx_outside_busy_person ON schedule.outside_busy USING gist (tenant_id, user_id, tstzrange(starts_at, ends_at));
CALL core.secure_tenant('schedule.outside_busy');
CREATE POLICY p_own ON schedule.outside_busy AS RESTRICTIVE
    USING ((SELECT core.is_system()) OR user_id = (SELECT core.me()))
    WITH CHECK ((SELECT core.is_system()) OR user_id = (SELECT core.me()));
GRANT SELECT, INSERT, DELETE ON schedule.outside_busy TO barista_app;

CREATE OR REPLACE FUNCTION schedule.blocks(rids uuid[], uids uuid[], span tstzrange, except_event uuid) RETURNS TABLE(event_id uuid, starts_at timestamp with time zone, ends_at timestamp with time zone, resource_id uuid, user_id uuid, hard boolean, rsvp text)
    LANGUAGE sql STABLE SECURITY DEFINER
    SET search_path TO 'pg_catalog'
    AS $$
 SELECT b.event_id, lower(b.during), upper(b.during), b.resource_id, b.user_id, true, NULL::text FROM schedule.bookings b
 WHERE core.scope('schedule') <> 'none' AND b.tenant_id = core.tenant() AND b.active AND b.during && span AND b.event_id IS DISTINCT FROM except_event
   AND (b.resource_id = ANY(rids) OR b.user_id = ANY(uids))
 UNION ALL
 SELECT a.event_id, e.starts_at, e.ends_at, NULL::uuid, a.user_id, false, a.rsvp FROM schedule.attendees a
 JOIN schedule.events e ON e.tenant_id = a.tenant_id AND e.id = a.event_id
 WHERE core.scope('schedule') <> 'none' AND a.tenant_id = core.tenant() AND e.status <> 'cancelled' AND a.rsvp <> 'declined' AND a.user_id = ANY(uids)
   AND tstzrange(e.starts_at, e.ends_at) && span AND e.id IS DISTINCT FROM except_event
 UNION ALL
 SELECT o.id, o.starts_at, o.ends_at, NULL::uuid, o.user_id, false, 'accepted'::text FROM schedule.outside_busy o
 WHERE core.scope('schedule') <> 'none' AND o.tenant_id = core.tenant() AND o.user_id = ANY(uids) AND tstzrange(o.starts_at, o.ends_at) && span
$$;

CREATE OR REPLACE FUNCTION schedule.busy_span(event uuid) RETURNS tstzrange
    LANGUAGE sql STABLE SECURITY DEFINER
    SET search_path TO 'pg_catalog'
    AS $$
 SELECT tstzrange(e.starts_at, e.ends_at) FROM schedule.events e
 WHERE core.scope('schedule') <> 'none' AND e.tenant_id = core.tenant() AND e.id = event AND e.status <> 'cancelled'
 UNION ALL
 SELECT tstzrange(o.starts_at, o.ends_at) FROM schedule.outside_busy o
 WHERE core.scope('schedule') <> 'none' AND o.tenant_id = core.tenant() AND o.id = event
$$;
