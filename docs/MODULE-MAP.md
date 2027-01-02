# Bản đồ module

> Sinh từ code — KHÔNG sửa tay. Sinh lại: `cd backend && uv run python scripts/module_map.py`; `tests/test_module_map.py` đỏ khi file này lệch code.
> Vì sao chia như vậy: [OVERVIEW.md](OVERVIEW.md), ADR 0045, 0056, 0088.

19 gói · 33 module · 1384 thao tác (386 nội bộ) · 29 bên nghe sự kiện.

## Gói

| Gói | Tên | Loại | Bắt buộc | Module |
|---|---|---|---|---|
| `accounting` | Kế toán | năng lực | `finance` | `accounting` |
| `base` | Nền | lõi | — | `admin`, `apps`, `asks`, `connect`, `connectors`, `core`, `flow`, `health`, `kb`, `memory`, `onboard`, `outbound`, `papers`, `work` |
| `books` | Sổ sách & tờ khai | năng lực | — | `books` |
| `crm` | Khách hàng | năng lực | `directory`, `schedule` | `crm`, `leadflow` |
| `directory` | Cá nhân & tổ chức | năng lực | — | `parties` |
| `finance` | Giao dịch | năng lực | `directory` | `acct` |
| `findings` | Barista phát hiện được gì | năng lực | — | `findings` |
| `hr` | Hồ sơ làm việc | năng lực | `directory` | `hr` |
| `kpi` | KPI & xếp hạng | năng lực | — | `kpi` |
| `marketing` | Marketing | năng lực | `crm` | `mkt` |
| `meet` | Gọi video | năng lực | — | `meet` |
| `mgmt` | Báo cáo quản trị | năng lực | — | `mgmt` |
| `pay` | Tính lương | năng lực | `directory`, `finance`, `hr` | `pay` |
| `project` | Dự án | năng lực | — | `project` |
| `schedule` | Lịch làm việc | năng lực (luôn bật) | — | `schedule` |
| `talk` | Tin nhắn | năng lực | — | `talk` |
| `timekeeping` | Chấm công | năng lực | `hr` | `timekeeping` |
| `training` | Đào tạo nội bộ | năng lực | — | `training` |
| `word` | Văn bản | năng lực | — | `word` |

## Module

| Module | Tên | Gói | Schema | Mã | Lệnh | Truy vấn | Nội bộ |
|---|---|---|---|---|---|---|---|
| `accounting` | Kế toán | `accounting` | — | `modules/accounting.py` | 0 | 0 | 0 |
| `acct` | Giao dịch | `finance` | `acct` | `modules/acct/` (32 file) | 91 | 126 | 77 |
| `admin` | Quản trị | `base` | `admin` | `modules/admin/` (15 file) | 53 | 71 | 21 |
| `apps` | App của tôi | `base` | `apps` | `modules/apps.py` | 11 | 21 | 2 |
| `asks` | Yêu cầu gửi bên ngoài | `base` | `asks` | `modules/asks.py` | 10 | 3 | 4 |
| `books` | Sổ sách & tờ khai | `books` | `books` | `modules/books.py` | 9 | 14 | 6 |
| `connect` | Ứng dụng kết nối | `base` | — | `modules/connect.py` | 9 | 3 | 4 |
| `connectors` | Kết nối hệ thống ngoài | `base` | `connectors` | `modules/connectors.py` | 13 | 7 | 8 |
| `core` | Lõi | `base` | `core` | `kernel/ai_hints.py`, `kernel/ai_skills.py`, `kernel/ai_tiers.py`, `kernel/ai_tools.py`, `kernel/core_ops.py`, `kernel/docread_policy.py`, `kernel/document_reader.py`, `kernel/embed_policy.py`, `kernel/folders.py`, `kernel/form_draft.py`, `kernel/guided_skills.py`, `kernel/history.py`, `kernel/home.py`, `kernel/idempotency_log.py`, `kernel/import_batch.py`, `kernel/import_log.py`, `kernel/plugins.py`, `kernel/rail.py`, `kernel/record_files.py`, `kernel/screen_usage.py`, `kernel/seat_ops.py`, `kernel/sharing.py`, `kernel/story.py` | 75 | 99 | 20 |
| `crm` | Khách hàng | `crm` | `crm` | `modules/crm/` (18 file) | 25 | 56 | 46 |
| `findings` | Barista phát hiện được gì | `findings` | — | `modules/findings.py` | 0 | 9 | 2 |
| `flow` | Quy trình & việc | `base` | `flow` | `modules/flow/` (21 file) | 48 | 59 | 39 |
| `health` | Sức khoẻ dữ liệu | `base` | — | `modules/health.py` | 0 | 2 | 1 |
| `hr` | Hồ sơ làm việc | `hr` | `hr` | `modules/hr/` (2 file) | 13 | 14 | 4 |
| `kb` | Tài liệu | `base` | `kb` | `modules/kb/` (5 file) | 17 | 28 | 14 |
| `kpi` | KPI & xếp hạng | `kpi` | `kpi` | `modules/kpi.py` | 4 | 6 | 2 |
| `leadflow` | Chia lead & hạn xử lý | `crm` | `leadflow` | `modules/leadflow/` (8 file) | 31 | 32 | 23 |
| `meet` | Gọi video | `meet` | `meet` | `modules/meet.py` | 17 | 11 | 4 |
| `memory` | Trí nhớ | `base` | `memory` | `modules/memory.py` | 4 | 4 | 1 |
| `mgmt` | Báo cáo quản trị | `mgmt` | `mgmt` | `modules/mgmt.py` | 2 | 3 | 0 |
| `mkt` | Marketing | `marketing` | `mkt` | `modules/mkt/` (3 file) | 16 | 34 | 16 |
| `onboard` | Đưa vào dùng | `base` | `onboard` | `modules/onboard.py` | 12 | 12 | 12 |
| `outbound` | Hộp thư đi | `base` | `outbound` | `modules/outbound.py` | 7 | 2 | 2 |
| `papers` | Giấy tờ | `base` | `papers` | `modules/papers/` (5 file) | 14 | 21 | 5 |
| `parties` | Cá nhân & tổ chức | `directory` | `parties` | `modules/parties.py` | 31 | 27 | 33 |
| `pay` | Tính lương | `pay` | `pay` | `modules/pay/` (7 file) | 15 | 17 | 7 |
| `project` | Dự án | `project` | — | `modules/project.py` | 0 | 0 | 0 |
| `schedule` | Lịch làm việc | `schedule` | `schedule` | `modules/schedule/` (7 file) | 25 | 22 | 9 |
| `talk` | Trao đổi | `talk` | `talk` | `modules/talk.py` | 18 | 21 | 9 |
| `timekeeping` | Chấm công | `timekeeping` | `timekeeping` | `modules/timekeeping/` (8 file) | 22 | 16 | 8 |
| `training` | Đào tạo | `training` | `training` | `modules/training.py` | 8 | 7 | 0 |
| `word` | Văn bản | `word` | `word` | `modules/word/` (4 file) | 12 | 14 | 4 |
| `work` | Việc theo dõi | `base` | `work` | `modules/work.py` | 6 | 5 | 3 |

## Từng module

### `accounting` — Kế toán

- **Tài nguyên quyền:** —

### `acct` — Giao dịch

- **Mã:** `acct/__init__.py`, `acct/asklinks.py`, `acct/assurance.py`, `acct/bank.py`, `acct/cash_in.py`, `acct/common.py`, `acct/corrections.py`, `acct/dossier.py`, `acct/dossier_logic.py`, `acct/entries.py`, `acct/expenses.py`, `acct/find.py`, `acct/goods.py`, `acct/integrity.py`, `acct/intercompany.py`, `acct/invoices.py`, `acct/ledger_detail.py`, `acct/ledger_read.py`, `acct/old_books.py`, `acct/pairs.py`, `acct/payouts.py`, `acct/periods.py`, `acct/placements.py`, `acct/readiness.py`, `acct/receivables.py`, `acct/reconcile.py`, `acct/reports.py`, `acct/settlements.py`, `acct/slips.py`, `acct/vat.py`, `acct/vietqr.py`, `acct/vouchers.py`
- **Tài nguyên quyền:** `acct`
- **Hợp đồng quyền hệ thống** (thao tác ← module được gọi):
  - `acct.advances_left` ← `pay`
  - `acct.confidential_open` ← `acct`
  - `acct.cutover_lock_before_cut` ← `onboard`
  - `acct.health_report` ← `health`
  - `acct.paper_bank_account` ← `papers`
  - `acct.party_open_vnd` ← `parties`
  - `acct.payable_states` ← `pay`
  - `acct.period_open` ← `pay`
  - `acct.receivable_due` ← `flow`
  - `acct.recognize_payable` ← `pay`
  - `acct.take_pay_proof` ← `acct`
- **Mở cho gói ngoài** (thao tác → họ; gói khai `consumes`):
  - `acct.attach_payable_invoice` → `settlement`
  - `acct.balances_for` → `remittance`
  - `acct.category` → `ledger_ref`
  - `acct.collections` → `company_figures`
  - `acct.cost_object` → `ledger_ref`
  - `acct.defer_complex_void` → `settlement`
  - `acct.issue_receivable` → `receivable`
  - `acct.ledger_balances` → `ledger_read`
  - `acct.ledger_lines` → `ledger_read`
  - `acct.ledger_month_totals` → `company_figures`
  - `acct.match_payable_invoice` → `settlement`
  - `acct.my_settlements` → `settlement`
  - `acct.owner_positions` → `settlement`
  - `acct.payable_states` → `settlement`
  - `acct.payout_payables` → `settlement`
  - `acct.payout_states` → `settlement`
  - `acct.payout_trail` → `settlement`
  - `acct.payouts_open` → `settlement`
  - `acct.period_open` → `ledger_ref`
  - `acct.place` → `placement`
  - `acct.place_balances` → `placement`
  - `acct.place_refund` → `placement`
  - `acct.place_reverse` → `placement`
  - `acct.pnl_account` → `ledger_ref`
  - `acct.position` → `settlement`
  - `acct.post_entry` → `journal`
  - `acct.prepare_payout` → `settlement`
  - `acct.receipt_facts` → `receivable`
  - `acct.receipt_months` → `receivable`
  - `acct.receivable_flow` → `company_figures`
  - `acct.receivable_totals` → `receivable`
  - `acct.receivables_for` → `receivable`
  - `acct.recognize_payable` → `settlement`
  - `acct.recognize_recovery` → `settlement`
  - `acct.release_receipts` → `receivable`
  - `acct.release_recovery` → `settlement`
  - `acct.request_remittance` → `remittance`
  - `acct.source_settlement_blockers` → `settlement`
  - `acct.void_payables` → `settlement`
  - `acct.void_receivables` → `receivable`
- **Gọi họ thao tác bằng quyền hệ thống:** `plug`
- **Điểm cắm của module này** (điểm ← thao tác cắm vào):
  - `acct.cost_offering` ← —
  - `acct.cost_offerings` ← —
  - `acct.payout_flags` ← —
  - `acct.period_lock_guard` ← —
  - `acct.receipt_change_guard` ← —
- **Sự kiện phát:** `acct.dossier_closed`, `acct.dossier_opened`, `acct.invoice_recorded`, `acct.payment_received`, `acct.payout_transferred`, `acct.receipt_reversed`, `acct.receivable_overdue`, `acct.remittance_changed`
- **Nghe sự kiện:** `asks.item_answered` → `acct.line_answered`, `acct.receivable_overdue` → `acct.open_collection`, `acct.payment_received` → `acct.recheck_on_payment`, `acct.payment_received` → `acct.wake_on_payment`
- **Cò tự động hoá:** `acct.dossier_closed`, `acct.dossier_opened`, `acct.payment_received`, `acct.receivable_overdue`
- **Tìm nhanh:** `acct.search_bank_lines`, `acct.search_bills`, `acct.search_invoices`, `acct.search_payables`, `acct.search_payouts`, `acct.search_receivables`
- **Đối tượng:** `acct.intercompany_pair`, `acct.journal`, `acct.line_questions`, `acct.payout`, `acct.voucher`
- **Việc theo dõi:** `collection`, `discrepancy`
- **Vòng quét:** `acct.cash_digest`, `acct.cash_low_alert`, `acct.check_money`, `acct.follow_overdue`, `acct.link_receivable_parties`, `acct.scan_discrepancies`

### `admin` — Quản trị

- **Mã:** `admin/__init__.py`, `admin/assistant.py`, `admin/audit.py`, `admin/base.py`, `admin/config.py`, `admin/install.py`, `admin/instance.py`, `admin/options.py`, `admin/people.py`, `admin/roles.py`, `admin/rules.py`, `admin/screens.py`, `admin/settings.py`, `admin/setup.py`, `admin/store.py`
- **Tài nguyên quyền:** —
- **Hợp đồng quyền hệ thống** (thao tác ← module được gọi):
  - `admin.baseline_mark` ← `admin`
  - `admin.baseline_reviewers` ← `admin`
  - `admin.delivery_health` ← `health`
  - `admin.members_with_grant` ← `acct`
  - `admin.records_on_file` ← `onboard`
- **Mở cho gói ngoài** (thao tác → họ; gói khai `consumes`):
  - `admin.brand` → `brand`
  - `admin.members_with_grant` → `follow_up`
  - `admin.sync_groups` → `external_docs`
- **Sự kiện phát:** `admin.member_deactivated`, `admin.team_members_changed`, `admin.team_saved`
- **Nghe sự kiện:** `admin.member_deactivated` → `admin.revoke_credentials`, `core.system_error` → `admin.tell_admins_about_errors`
- **Vòng quét:** `admin.review_agent_policies`

### `apps` — App của tôi

- **Tài nguyên quyền:** —
- **Hợp đồng quyền hệ thống** (thao tác ← module được gọi):
  - `apps.set_published` ← `mgmt`
  - `apps.shared` ← `mgmt`

### `asks` — Yêu cầu gửi bên ngoài

- **Tài nguyên quyền:** `asks`
- **Hợp đồng quyền hệ thống** (thao tác ← module được gọi):
  - `asks.notify_owner` ← `asks`, `flow`
  - `asks.open` ← `acct`, `flow`
- **Mở cho gói ngoài** (thao tác → họ; gói khai `consumes`):
  - `asks.close_subject` → `outreach`
  - `asks.notify_owner` → `outreach`
  - `asks.open` → `outreach`
- **Sự kiện phát:** `asks.item_answered`
- **Vòng quét:** `asks.remind`

### `books` — Sổ sách & tờ khai

- **Tài nguyên quyền:** `books`, `books.setup`
- **Sự kiện phát:** `subject.changed`, `subject.created`
- **Đối tượng:** `books.company`, `books.period`
- **Bộ kiểm:** `books.filings_done`
- **Vòng quét:** `books.open_due`, `books.sync_rules`

### `connect` — Ứng dụng kết nối

- **Tài nguyên quyền:** —

### `connectors` — Kết nối hệ thống ngoài

- **Tài nguyên quyền:** `connectors`
- **Hợp đồng quyền hệ thống** (thao tác ← module được gọi):
  - `connectors.health_report` ← `health`
- **Mở cho gói ngoài** (thao tác → họ; gói khai `consumes`):
  - `connectors.drop` → `connector`
  - `connectors.of_kind` → `connector`
  - `connectors.save` → `connector`
  - `connectors.take` → `connector`
- **Nghe sự kiện:** `admin.member_deactivated` → `connectors.drop_personal`
- **Vòng quét:** `connectors.sync`

### `core` — Lõi

- **Tài nguyên quyền:** `core.admin`, `core.ai_policy`, `core.ai_skills`, `core.ai_tools`, `core.ai_usage`, `core.approvals`, `core.audit`, `core.operator`, `core.seats`, `core.send_out`, `ledger`
- **Hợp đồng quyền hệ thống** (thao tác ← module được gọi):
  - `core.approval_states` ← `onboard`
  - `core.default_ai_tier` ← `admin`
  - `core.default_role_ai_tier` ← `admin`
  - `core.default_role_tools` ← `admin`
  - `core.default_seat_template` ← `admin`
  - `core.install_skill` ← `admin`
- **Gọi họ thao tác bằng quyền hệ thống:** `follow_up`
- **Điểm cắm của module này** (điểm ← thao tác cắm vào):
  - `core.conversation_files` ← `talk.plug_conversation_files`
  - `core.story` ← `crm.plug_story`, `flow.plug_story`, `papers.plug_story`, `parties.plug_story`, `talk.plug_story`
- **Sự kiện phát:** `core.document_opened`, `core.import_row_answered`, `subject.changed`
- **Nghe sự kiện:** `core.import_row_answered` → `core.recheck_answered_row`
- **Đối tượng:** `core.folder`, `core.folder_item`, `core.import_batch`, `core.import_question`, `core.seat`
- **Bộ kiểm:** `core.import_answered`
- **Vòng quét:** `core.purge_idempotency`, `core.purge_import_rows`

### `crm` — Khách hàng

- **Mã:** `crm/__init__.py`, `crm/agenda.py`, `crm/calls.py`, `crm/deal_link.py`, `crm/findings.py`, `crm/identity.py`, `crm/idle.py`, `crm/imported.py`, `crm/journey.py`, `crm/leads.py`, `crm/lost_reasons.py`, `crm/morning.py`, `crm/my_month.py`, `crm/reports.py`, `crm/reveal.py`, `crm/routing.py`, `crm/screens.py`, `crm/stages.py`
- **Tài nguyên quyền:** `crm`
- **Hợp đồng quyền hệ thống** (thao tác ← module được gọi):
  - `crm.booked_leads` ← `leadflow`
  - `crm.campaign_leads` ← `mkt`
  - `crm.campaign_open_leads` ← `leadflow`
  - `crm.contact_info` ← `leadflow`
  - `crm.departed_leads` ← `leadflow`
  - `crm.discard_leads` ← `leadflow`
  - `crm.findings_report` ← `findings`
  - `crm.follow_up_due` ← `flow`
  - `crm.health_report` ← `health`
  - `crm.intake_lead` ← `leadflow`
  - `crm.lead_ad_of` ← `mkt`
  - `crm.lead_cards` ← `leadflow`
  - `crm.lead_match_keys` ← `mkt`
  - `crm.lead_span` ← `findings`, `mkt`
  - `crm.lead_stats` ← `mkt`
  - `crm.lead_stats_by_ad` ← `mkt`
  - `crm.offering_by_code` ← `leadflow`, `mkt`
  - `crm.outcome_info` ← `mkt`
  - `crm.place` ← `leadflow`
  - `crm.revive_lost` ← `leadflow`
  - `crm.workload` ← `leadflow`
- **Mở cho gói ngoài** (thao tác → họ; gói khai `consumes`):
  - `crm.customer_party` → `identity`
  - `crm.funnel` → `company_figures`
  - `crm.leads_for_phones` → `call_log`
  - `crm.link_deal` → `lead_conversion`
  - `crm.offering_by_code` → `call_log`
  - `crm.record_call` → `call_log`
  - `crm.record_lead_outcome` → `lead_conversion`
  - `crm.reopen_lead` → `lead_conversion`
  - `crm.source_of_leads` → `company_figures`
- **Gọi họ thao tác bằng quyền hệ thống:** `plug`
- **Điểm cắm của module này** (điểm ← thao tác cắm vào):
  - `crm.brief_extra` ← —
  - `crm.campaign` ← `mkt.plug_campaign`
  - `crm.customer_due` ← —
  - `crm.lead_outcome` ← —
  - `crm.lead_story` ← —
  - `crm.offering` ← —
  - `crm.offering_options` ← —
- **Cắm vào:** `core.story`, `schedule.calendar_items`, `schedule.markers`, `schedule.quick_add`
- **Sự kiện phát:** `crm.customer_renamed`, `crm.lead_assigned`, `crm.lead_created`, `crm.lead_outcome_recorded`, `crm.lead_stage_changed`, `subject.changed`
- **Nghe sự kiện:** `core.document_opened` → `crm.document_opened`, `parties.contact_changed` → `crm.follow_party_contacts`, `parties.party_renamed` → `crm.follow_party_name`, `compose.piece_opened` → `crm.piece_opened`
- **Cò tự động hoá:** `crm.lead_assigned`, `crm.lead_created`, `crm.lead_stage_changed`
- **Chỉ số:** `crm.metric_appointments`, `crm.metric_calls`, `crm.metric_connected`, `crm.metric_leads`
- **Tìm nhanh:** `crm.search_customers`
- **Đối tượng:** `crm.lead`
- **Vòng quét:** `crm.remind_appointments`

### `findings` — Barista phát hiện được gì

- **Tài nguyên quyền:** `findings`
- **Hợp đồng quyền hệ thống** (thao tác ← module được gọi):
  - `findings.digest` ← `flow`
- **Cắm vào:** `compose.brochure`

### `flow` — Quy trình & việc

- **Mã:** `flow/__init__.py`, `flow/assign.py`, `flow/automations.py`, `flow/cases.py`, `flow/due_phrase.py`, `flow/evidence.py`, `flow/messages.py`, `flow/milestones.py`, `flow/moves.py`, `flow/plan_health.py`, `flow/plan_import.py`, `flow/plan_logic.py`, `flow/plan_template.py`, `flow/plans.py`, `flow/requests.py`, `flow/schedule_rules.py`, `flow/screens.py`, `flow/starters.py`, `flow/tasks.py`, `flow/timeline.py`, `flow/timetable.py`
- **Tài nguyên quyền:** `flow`, `flow.automations`, `flow.templates`
- **Hợp đồng quyền hệ thống** (thao tác ← module được gọi):
  - `flow.calendar_of` ← `schedule`
  - `flow.cancel_plan_tasks` ← `flow`
  - `flow.check_task` ← `flow`
  - `flow.close_plan_requests` ← `flow`
  - `flow.notify_plan` ← `flow`
  - `flow.open_for_subject` ← `flow`
  - `flow.plan_requests` ← `flow`
  - `flow.plan_state` ← `flow`
  - `flow.plan_status_rows` ← `flow`
  - `flow.plan_task_graph` ← `flow`
  - `flow.plan_tasks` ← `flow`
  - `flow.push_dates` ← `flow`
  - `flow.remind_plan_tasks` ← `flow`
  - `flow.sync` ← `flow`
  - `flow.task_due` ← `flow`
  - `flow.workload` ← `flow`
- **Mở cho gói ngoài** (thao tác → họ; gói khai `consumes`):
  - `flow.module_task` → `follow_up`
  - `flow.source_tasks` → `follow_up`
  - `flow.subject_status` → `follow_up`
- **Gọi họ thao tác bằng quyền hệ thống:** `check`, `metric`, `subject`
- **Cắm vào:** `core.story`, `schedule.markers`, `talk.message_actions`
- **Sự kiện phát:** `flow.plan_closed`, `flow.plan_created`, `flow.plan_reopened`, `flow.task_cancelled`, `flow.task_done`, `flow.task_reopened`
- **Nghe sự kiện:** `asks.item_answered` → `flow.brief_answered`, `subject.changed` → `flow.on_subject_changed`, `subject.created` → `flow.on_subject_created`, `(mọi cò)` → `flow.run_automations`, `flow.automation_due` → `flow.run_dated_automation`, `flow.automation_scheduled` → `flow.run_scheduled_automation`, `subject.changed` → `flow.wake_checked_tasks`
- **Cò tự động hoá:** `flow.plan_closed`
- **Tìm nhanh:** `flow.search_plans`, `flow.search_tasks`
- **Đối tượng:** `flow.case`, `flow.plan`, `flow.request`, `flow.task`
- **Việc theo dõi:** `case`
- **Vòng quét:** `flow.check_goals`, `flow.check_tasks`, `flow.escalate_requests`, `flow.escalate_stuck`, `flow.remind_due`, `flow.run_automation_drafts`, `flow.sweep_dated_automations`, `flow.sweep_scheduled_automations`

### `health` — Sức khoẻ dữ liệu

- **Tài nguyên quyền:** `health`

### `hr` — Hồ sơ làm việc

- **Mã:** `hr/__init__.py`, `hr/credentials.py`
- **Tài nguyên quyền:** `hr`, `hr.credential_private`, `hr.credentials`, `hr.terms`
- **Hợp đồng quyền hệ thống** (thao tác ← module được gọi):
  - `hr.terms_on` ← `pay`
- **Mở cho gói ngoài** (thao tác → họ; gói khai `consumes`):
  - `hr.structure_on` → `structure`
- **Nghe sự kiện:** `admin.team_members_changed` → `hr.credentials_follow_team`
- **Vòng quét:** `hr.remind_credentials`

### `kb` — Tài liệu

- **Mã:** `kb/__init__.py`, `kb/intake.py`, `kb/publish.py`, `kb/readers.py`, `kb/vectors.py`
- **Tài nguyên quyền:** `kb.common`
- **Hợp đồng quyền hệ thống** (thao tác ← module được gọi):
  - `kb.receive` ← `asks`
- **Mở cho gói ngoài** (thao tác → họ; gói khai `consumes`):
  - `kb.drop_external` → `external_docs`
  - `kb.extracted` → `doc_read`
  - `kb.file_digest` → `doc_read`
  - `kb.mentions` → `doc_read`
  - `kb.sync_external` → `external_docs`
- **Cắm vào:** `talk.thread_files`
- **Sự kiện phát:** `kb.document_added`
- **Nghe sự kiện:** `admin.team_saved` → `kb.team_shelf`
- **Tìm nhanh:** `kb.search_documents`
- **Vòng quét:** `kb.embed_sweep`

### `kpi` — KPI & xếp hạng

- **Tài nguyên quyền:** `kpi`
- **Hợp đồng quyền hệ thống** (thao tác ← module được gọi):
  - `kpi.peer_targets` ← `kpi`
- **Mở cho gói ngoài** (thao tác → họ; gói khai `consumes`):
  - `kpi.company_targets` → `company_figures`
- **Gọi họ thao tác bằng quyền hệ thống:** `metric`

### `leadflow` — Chia lead & hạn xử lý

- **Mã:** `leadflow/__init__.py`, `leadflow/dispatch.py`, `leadflow/findings.py`, `leadflow/history.py`, `leadflow/reads.py`, `leadflow/routing.py`, `leadflow/screens.py`, `leadflow/sweep.py`
- **Tài nguyên quyền:** `leadflow`, `leadflow.campaign`
- **Hợp đồng quyền hệ thống** (thao tác ← module được gọi):
  - `leadflow.campaign_rows` ← `leadflow`
  - `leadflow.contact_gate` ← `crm`
  - `leadflow.drop` ← `leadflow`
  - `leadflow.findings_report` ← `findings`
  - `leadflow.follow_owner` ← `crm`
  - `leadflow.give` ← `leadflow`
  - `leadflow.give_many` ← `leadflow`
  - `leadflow.health_report` ← `health`
  - `leadflow.invitation_of` ← `crm`
  - `leadflow.junk_leads` ← `leadflow`
  - `leadflow.lead_sla` ← `crm`
  - `leadflow.move` ← `leadflow`
  - `leadflow.picks` ← `leadflow`
  - `leadflow.receiver_check` ← `crm`
  - `leadflow.restore_junk` ← `leadflow`
  - `leadflow.returned` ← `leadflow`
  - `leadflow.route` ← `leadflow`
  - `leadflow.score_rows` ← `leadflow`
  - `leadflow.set_plan` ← `leadflow`
  - `leadflow.take` ← `leadflow`
- **Mở cho gói ngoài** (thao tác → họ; gói khai `consumes`):
  - `leadflow.external_lead_days` → `company_figures`
- **Gọi họ thao tác bằng quyền hệ thống:** `plug`
- **Điểm cắm của module này** (điểm ← thao tác cắm vào):
  - `leadflow.away` ← `timekeeping.plug_away`
  - `leadflow.contact_proof` ← —
- **Nghe sự kiện:** `admin.member_deactivated` → `leadflow.holder_left`, `crm.lead_stage_changed` → `leadflow.left_the_queue`, `mkt.campaign_plan_set` → `leadflow.plan_follows`, `admin.team_members_changed` → `leadflow.team_changed`
- **Vòng quét:** `leadflow.enforce_sla`

### `meet` — Gọi video

- **Tài nguyên quyền:** `meet`, `meet.settings`
- **Hợp đồng quyền hệ thống** (thao tác ← module được gọi):
  - `meet.peer_state` ← `meet`
- **Cắm vào:** `talk.thread_actions`
- **Sự kiện phát:** `meet.attendance_confirmed`, `meet.call_ended`
- **Vòng quét:** `meet.end_stale`, `meet.purge_signals`

### `memory` — Trí nhớ

- **Tài nguyên quyền:** `memory.legacy`

### `mgmt` — Báo cáo quản trị

- **Tài nguyên quyền:** `mgmt`

### `mkt` — Marketing

- **Mã:** `mkt/__init__.py`, `mkt/ad_control.py`, `mkt/findings.py`
- **Tài nguyên quyền:** `mkt`, `mkt.ad_control`, `mkt.ad_policy`
- **Hợp đồng quyền hệ thống** (thao tác ← module được gọi):
  - `mkt.campaign_cpl` ← `crm`
  - `mkt.campaign_owners` ← `leadflow`
  - `mkt.cashflow_lines` ← `acct`
  - `mkt.cost_share_terms` ← `leadflow`
  - `mkt.findings_report` ← `findings`
  - `mkt.health_report` ← `health`
- **Mở cho gói ngoài** (thao tác → họ; gói khai `consumes`):
  - `mkt.ad_results` → `company_figures`
  - `mkt.fx_rates` → `company_figures`
- **Gọi họ thao tác bằng quyền hệ thống:** `plug`
- **Điểm cắm của module này** (điểm ← thao tác cắm vào):
  - `mkt.ad_apply` ← —
  - `mkt.ad_convert` ← —
  - `mkt.ad_objects` ← —
- **Cắm vào:** `crm.campaign`
- **Sự kiện phát:** `mkt.ad_changed`, `mkt.campaign_plan_set`
- **Nghe sự kiện:** `crm.lead_outcome_recorded` → `mkt.queue_ad_conversion`
- **Tìm nhanh:** `mkt.search_campaigns`
- **Vòng quét:** `mkt.dispatch_ad_changes`, `mkt.send_ad_conversions`, `mkt.watch_ads`

### `onboard` — Đưa vào dùng

- **Tài nguyên quyền:** `onboard`
- **Hợp đồng quyền hệ thống** (thao tác ← module được gọi):
  - `onboard.baseline_open` ← `admin`
- **Đối tượng:** `onboard.address`, `onboard.run`

### `outbound` — Hộp thư đi

- **Tài nguyên quyền:** `outbound`
- **Vòng quét:** `outbound.deliver`

### `papers` — Giấy tờ

- **Mã:** `papers/__init__.py`, `papers/body.py`, `papers/compose.py`, `papers/template.py`, `papers/word_body.py`
- **Tài nguyên quyền:** `papers`, `papers.office`, `papers.templates`
- **Mở cho gói ngoài** (thao tác → họ; gói khai `consumes`):
  - `papers.company` → `paper_draft`
  - `papers.save_draft` → `paper_draft`
- **Gọi họ thao tác bằng quyền hệ thống:** `plug`
- **Điểm cắm của module này** (điểm ← thao tác cắm vào):
  - `papers.authoring` ← `word.plug_authoring`
  - `papers.field_catalog` ← —
  - `papers.field_extra` ← —
  - `papers.field_values` ← —
  - `papers.studio_doc` ← `word.plug_studio_doc`
  - `papers.subject_options` ← —
- **Cắm vào:** `core.story`
- **Sự kiện phát:** `papers.issued`
- **Tìm nhanh:** `papers.search_papers`
- **Đối tượng:** `papers.document`

### `parties` — Cá nhân & tổ chức

- **Tài nguyên quyền:** `parties`, `parties.bank`, `parties.contacts`, `parties.identity`
- **Hợp đồng quyền hệ thống** (thao tác ← module được gọi):
  - `parties.attach_contact` ← `crm`
  - `parties.birthdays_soon` ← `crm`
  - `parties.call_consent` ← `meet`
  - `parties.cluster` ← `crm`
  - `parties.contact_card` ← `crm`
  - `parties.ensure_counterparty` ← `acct`
  - `parties.ensure_member` ← `hr`, `pay`
  - `parties.ensure_person` ← `crm`
  - `parties.ensure_supplier` ← `acct`
  - `parties.identity_facts` ← `papers`
  - `parties.invoice_seller` ← `acct`
  - `parties.learn_bank_account` ← `acct`
  - `parties.logins` ← `hr`
  - `parties.match_contacts` ← `crm`
  - `parties.names` ← `acct`, `hr`, `pay`
  - `parties.note_birth_date` ← `crm`
  - `parties.note_identity` ← `papers`
  - `parties.payout_account` ← `acct`
  - `parties.payout_ready` ← `acct`
  - `parties.record_contact_consent` ← `crm`
  - `parties.resolve_for_payment` ← `acct`, `hr`, `pay`
  - `parties.same_counterparty` ← `acct`
- **Mở cho gói ngoài** (thao tác → họ; gói khai `consumes`):
  - `parties.add_dependant_for` → `identity`
  - `parties.call_consent` → `consent`
  - `parties.consent_summaries` → `consent`
  - `parties.consent_summary` → `consent`
  - `parties.ensure_counterparty` → `identity`
  - `parties.ensure_member` → `identity`
  - `parties.ensure_person` → `identity`
  - `parties.family_by_contact` → `identity`
  - `parties.identity_facts` → `identity`
  - `parties.invoice_seller` → `identity`
  - `parties.names` → `identity`
  - `parties.note_birth_date` → `identity`
  - `parties.note_identity` → `identity`
  - `parties.record_contact_consent` → `consent`
  - `parties.referrers_on` → `structure`
  - `parties.resolve_for_payment` → `identity`
- **Cắm vào:** `core.story`
- **Sự kiện phát:** `parties.contact_changed`, `parties.guardian_ended`, `parties.party_renamed`
- **Tìm nhanh:** `parties.search_parties`
- **Đối tượng:** `parties.party`
- **Vòng quét:** `parties.end_guardians_of_age`

### `pay` — Tính lương

- **Mã:** `pay/__init__.py`, `pay/cashflow.py`, `pay/engine.py`, `pay/policy.py`, `pay/runs.py`, `pay/screens.py`, `pay/work.py`
- **Tài nguyên quyền:** `pay`, `pay.policy`, `pay.slips`
- **Hợp đồng quyền hệ thống** (thao tác ← module được gọi):
  - `pay.cashflow_lines` ← `acct`
  - `pay.record_work` ← `timekeeping`
- **Mở cho gói ngoài** (thao tác → họ; gói khai `consumes`):
  - `pay.record_work` → `work_log`

### `project` — Dự án

- **Tài nguyên quyền:** —

### `schedule` — Lịch làm việc

- **Mã:** `schedule/__init__.py`, `schedule/calendar.py`, `schedule/ical.py`, `schedule/imported.py`, `schedule/outside.py`, `schedule/rrule.py`, `schedule/view.py`
- **Tài nguyên quyền:** `schedule`, `schedule.details`
- **Hợp đồng quyền hệ thống** (thao tác ← module được gọi):
  - `schedule.book` ← `crm`, `meet`, `timekeeping`
  - `schedule.connector_ical` ← `connectors`
  - `schedule.feed_of` ← `schedule`
  - `schedule.finish` ← `crm`
  - `schedule.release` ← `crm`
  - `schedule.times_of` ← `crm`
- **Mở cho gói ngoài** (thao tác → họ; gói khai `consumes`):
  - `schedule.book` → `booking`
  - `schedule.release` → `booking`
  - `schedule.resources_for` → `booking`
- **Gọi họ thao tác bằng quyền hệ thống:** `connector`, `plug`
- **Điểm cắm của module này** (điểm ← thao tác cắm vào):
  - `schedule.calendar_items` ← `crm.plug_calendar_items`
  - `schedule.day_notes` ← —
  - `schedule.markers` ← `crm.plug_markers`, `flow.plug_markers`
  - `schedule.quick_add` ← `crm.plug_quick_add`
- **Sự kiện phát:** `schedule.booking_changed`
- **Nghe sự kiện:** `admin.member_deactivated` → `schedule.revoke_feed`
- **Vòng quét:** `schedule.extend_series`

### `talk` — Trao đổi

- **Tài nguyên quyền:** `talk`, `talk.audit`
- **Điểm cắm của module này** (điểm ← thao tác cắm vào):
  - `talk.message_actions` ← `flow.plug_message_actions`
  - `talk.thread_actions` ← `meet.plug_thread_actions`
  - `talk.thread_files` ← `kb.plug_thread_files`
- **Cắm vào:** `core.conversation_files`, `core.story`
- **Nghe sự kiện:** `admin.team_members_changed` → `talk.team_room_on_members`, `admin.team_saved` → `talk.team_room_on_save`
- **Tìm nhanh:** `talk.search_files`, `talk.search_messages`
- **Đối tượng:** `talk.direct`, `talk.room`

### `timekeeping` — Chấm công

- **Mã:** `timekeeping/__init__.py`, `timekeeping/closing.py`, `timekeeping/common.py`, `timekeeping/leave.py`, `timekeeping/policy.py`, `timekeeping/punches.py`, `timekeeping/screens.py`, `timekeeping/sheet.py`
- **Tài nguyên quyền:** `timekeeping`, `timekeeping.policy`
- **Hợp đồng quyền hệ thống** (thao tác ← module được gọi):
  - `timekeeping.work_hours` ← `schedule`
- **Cắm vào:** `leadflow.away`

### `training` — Đào tạo

- **Tài nguyên quyền:** `training`, `training.manage`

### `word` — Văn bản

- **Mã:** `word/__init__.py`, `word/docx_model.py`, `word/forms.py`, `word/revisions.py`
- **Tài nguyên quyền:** —
- **Cắm vào:** `papers.authoring`, `papers.studio_doc`
- **Đối tượng:** `word.document`

### `work` — Việc theo dõi

- **Tài nguyên quyền:** `work`
- **Hợp đồng quyền hệ thống** (thao tác ← module được gọi):
  - `work.handoff` ← `acct`, `flow`
  - `work.open` ← `acct`, `flow`
  - `work.wake` ← `acct`, `flow`
- **Mở cho gói ngoài** (thao tác → họ; gói khai `consumes`):
  - `work.open` → `follow_up`
  - `work.wake` → `follow_up`
