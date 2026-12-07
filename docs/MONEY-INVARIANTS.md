# Bất biến của đường tiền: ai giữ, kiểm ở đâu, test nào

Mỗi bất biến có **đúng một nơi giữ**. Nơi gọi không kiểm lại bằng tiêu chí riêng; cần thoát sớm trước việc phụ thì gọi đúng hàm của nơi giữ.
Sửa một bất biến ⇒ sửa ở nơi giữ, chạy test ghi bên cạnh. Thêm nghiệp vụ ghi tiền mới ⇒ đi qua các nơi giữ dưới đây, không viết bản so riêng.
`backend/tests/test_money_owners.py` chặn tái phạm (module tự so / tự dựng dòng bút toán, ghi bảng sổ cái ngoài `kernel/ledger.py`) và kiểm trang này không
mục (mọi nơi giữ, mọi test nêu dưới đây phải có thật). Ghi sổ trả `ledger.Posted(journal_id, created)` — việc phụ sau khi ghi (phân bổ, chứng từ)
chỉ chạy khi `created`.

## Ba lớp, không chồng nhau

| Lớp | Sở hữu | Không làm |
|---|---|---|
| **Sổ cái** — `kernel/ledger.py` + schema `ledger` | Một bút toán: hình dạng, khoá chống lặp của bút toán, đảo, khoá kỳ, đọc theo ngày hạch toán | Không biết khoản phải thu, phiếu thu, phí |
| **Tài chính** — `modules/acct` (`receivables.py`, `cash_in.py`, `reconcile.py`, `payouts.py`; phần dùng chung `common.py`) | Chứng từ nghiệp vụ: khoản phải thu (số lúc lập, trạng thái, giấy báo có), dòng sao kê và phân bổ, lệnh chi, phép tính tiền (phí thu hộ) | Không ghi thẳng bảng `ledger.*`, không tự so dòng bút toán |
| **Hợp đồng đọc sổ** — `modules/acct/ledger_read.py` | Dữ liệu sổ cho gói + dấu ảnh dữ liệu | Không lập báo cáo pháp định (việc của gói) |

## Sổ cái

| Bất biến | Nơi giữ | Test |
|---|---|---|
| Bút toán là MỘT khối: ≥ 2 dòng khác 0, tổng 0; dòng chỉ vào bút toán ghi cùng giao dịch — không thêm dòng vào bút toán đã ghi. Ghi vẫn dưới RLS của vai ứng dụng (không hàm quyền đặc biệt) | DB (base/104): trigger `t_postings_same_entry` + trigger hoãn `t_journals_whole`; `ledger.write_journal` ghi đầu + dòng một lời gọi | `test_goods_books::test_the_app_role_writes_whole_entries_only`, `::test_writing_the_ledger_still_needs_the_ledger_grant`, `test_ledger_invariants::test_unbalanced_journal_rejected_by_python_and_by_the_database` |
| Chỉ thêm: không sửa / xoá dòng, sửa = bút toán đảo | DB: trigger `ledger.immutable` (000_baseline) | `test_ledger_invariants::test_ledger_is_append_only` |
| Một khoá chống lặp = một bút toán; gọi lại khác dòng (so từng dòng Nợ / Có, không gộp ròng), khác pháp nhân / ngày đã nêu ⇒ Conflict — cả khi hai yêu cầu đồng thời | `ledger.replayed` — `ledger.post` gọi trước khi ghi VÀ khi thua đua | `test_goods_books::test_replay_compares_debit_and_credit_lines_not_the_net`, `::test_same_key_different_amount_at_the_same_time_loser_gets_conflict` |
| Mỗi bút toán gốc đảo đúng một lần | DB: chỉ mục duy nhất `ux_journals_reverse_once` (base/104) | `test_goods_books::test_an_entry_is_reversed_once_even_with_two_keys_or_at_the_same_time` |
| Kỳ đã khoá theo pháp nhân không nhận bút toán | DB: trigger khoá kỳ (base/045) | `test_ledger_dates::test_lock_is_enforced_by_the_database_even_for_a_raw_owner_insert`, `::test_lock_of_one_entity_does_not_block_another` |
| Tạo mới hay đọc lại — bên gọi biết chính xác | `ledger.post` / `ledger.reverse` trả `Posted(journal_id, created)` — một đường duy nhất | các test trên |

## Tài chính

| Bất biến | Nơi giữ | Test |
|---|---|---|
| Khoản phải thu gọi lại cùng (nguồn, tham chiếu) so với DỮ KIỆN LÚC LẬP (bản chất, số tiền, phí, tài khoản, mục, người nhận; pháp nhân / ngày khi nêu rõ) — tuần tự lẫn đồng thời | `acct.receivables._replayed_receivable`; số lúc lập `issued_amount_vnd` / `issued_fee_vnd` do DB điền lúc chèn và chặn sửa (finance/077) | `test_goods_books::test_receivable_replay_with_another_amount_is_a_conflict`, `::test_receivable_replay_compares_the_issued_facts_not_the_adjusted_amount`, `test_upgrade::test_finance_077_…` |
| Phí thu hộ: một công thức số nguyên (luỹ kế, làm tròn nửa lên) cho ghi nhận và dự phóng; thu đủ = đúng bằng phí | `acct.cash_in.fee_earned` | `test_goods_books::test_pass_through_fee_is_exact_integer_math` |
| Một giao dịch ngân hàng = một dòng sao kê `acct.bank_lines`; phiếu thu là phần phân bổ của dòng chiều `in` (ADR 0057) | `acct.cash_in._cash_line`, `acct.cash_in._allocate` | `test_goods_books::test_one_net_bank_line_settles_many_receivables_with_deductions`, `test_discrepancy_dossier` |
| Sửa tiền của khoản phải thu là MỘT sổ chỉ-thêm `acct.corrections`: mỗi dòng trỏ khoản nó sửa; dòng đảo phiếu trỏ thêm đúng phiếu thu của khoản đó; tổng đảo của một phiếu không vượt số của phiếu, kể cả hai lần đảo cùng lúc (ADR 0269) | DB (finance/118): khoá ngoại (công ty, phiếu thu, khoản phải thu), CHECK `corrections_parent_check`, trigger `payment_reversal_cap` + `correction_immutable`, quyền chỉ SELECT / INSERT | `test_acct_schema::test_receipt_reversal_and_credit_note_are_one_append_only_book_and_payable_adjustments_stay_their_own` |
| Phần CÒN PHÂN BỔ ĐƯỢC của một dòng sao kê chiều `in` (= "tiền đã về chờ ghi") có MỘT định nghĩa: số tiền dòng + khấu trừ của bên trả − đã phân bổ. Khấu trừ mở thêm phần phân bổ được nên "đã phân bổ" có thể lớn hơn số tiền dòng (thực nhận 90, khấu trừ 10, ghi gộp 100, đảo 5 ⇒ còn 5, không phải −5). Ô số (màn điều hành của gói qua `acct.collections`, Bảo đảm tiền, báo cáo ngày), dòng chi tiết (Đối soát sao kê, Tiền về chưa phân bổ) và mọi phép kiểm "còn đủ để ghi không" cùng gọi định nghĩa này — không `max(0, …)`, không viết lại công thức | `acct.common.line_left` (Python) / `acct.common.LINE_LEFT` (SQL) — test cấu trúc quét mã lõi + gói đang cài | `test_goods_books::test_money_in_waiting_to_be_recorded_is_one_number_on_figures_and_detail_after_deduction_and_partial_reversal`, `test_money_owners::test_the_allocatable_rest_of_a_bank_line_is_defined_once` |
| Dòng sao kê chiều `out` (tiền ra) chỉ để đối chiếu với lệnh chi: không phân bổ, không khấu trừ, không ghi sổ từ dòng; cùng mã giao dịch ở hai chiều là hai dòng (ADR 0269) | DB (finance/117): CHECK `bank_lines_out_check` + chỉ mục duy nhất `uq_bank_lines_ref` theo (công ty, chiều, mã) | `test_acct_schema::test_bank_lines_in_and_out_share_a_table_and_money_is_only_allocated_from_incoming_lines` |
| Lệnh tiền ra `acct.payouts`: dữ kiện (bên nhận, số tiền, nguồn, tài khoản giữ hộ) không sửa sau khi lập; trạng thái chỉ đi theo vòng đời của loại (`payout`: chờ chuyển → đã chuyển / tra soát / huỷ; `remittance`: xin → duyệt → đã chuyển, hoặc từ chối); phân bổ nghĩa vụ chỉ trỏ vào lệnh `payout` cùng bên nhận + pháp nhân (ADR 0269) | DB (finance/116): trigger `payout_protected` (`acct.protect_payout`), CHECK theo `kind`, trigger `allocation_party` | `test_acct_schema::test_remittance_and_payout_share_a_table_but_not_a_life`, `test_settlement_fixes` |
| Bảng tiền gộp theo loại đọc phải nêu loại: mọi câu SQL có `FROM / JOIN acct.bank_lines` nêu `direction`, `acct.payouts` nêu `kind` (nối qua `acct.payout_allocations` đã là lệnh `payout`); câu cố ý đọc cả hai loại ghi lý do trong danh sách cho phép (ADR 0269) | test cấu trúc quét mã lõi + gói đang cài | `test_guards::test_reads_of_merged_money_tables_name_the_kind` |
| Lệnh chi nghĩa vụ (`kind = 'payout'`) luôn có phân bổ nghĩa vụ ghi cùng giao dịch lập lệnh — không có lệnh chi “trần”; huỷ lệnh trả tiền về đúng nghĩa vụ đã phân bổ (ADR 0269) | `acct.settlements.prepare_payout` (số chi > 0 ⇒ ít nhất một dòng phân bổ), `acct.settlements._release_payout` từ chối lệnh không phân bổ | `test_settlement_fixes`, `test_money_stress` |
| Nghĩa vụ / lệnh chi gọi lại cùng (nguồn, tham chiếu) so với YÊU CẦU LÚC LẬP bằng dấu vân tay `request_hash` (một hàm DB cho dòng cũ lẫn lời gọi mới); dữ kiện mã đọc là cột thật, nhiều dòng chi phí là dòng `acct.payable_lines` chỉ-thêm (ADR 0269) | `acct.settlements.recognize_payable`, `acct.settlements.prepare_payout`; hàm DB `acct.request_hash` (finance/115) | `test_acct_schema::test_multi_line_obligation_keeps_its_expense_lines_as_rows_and_replays_by_request_hash`, `::test_money_tables_carry_no_payload_copy_and_every_jsonb_column_has_a_reason` |
| Số TỔNG LƯU SẴN là bản tóm tắt của dòng chi tiết, không phải nguồn: `acct.receivables.paid_vnd` = phiếu thu − đảo phiếu (`acct.corrections` loại `payment_reversal`), `credited_vnd` = các lần ghi giảm (`acct.corrections` loại `receivable_credit`), `debited_vnd` = các lần điều chỉnh tăng cùng khoản (loại `receivable_debit`, api 1.90 — số phải thu = số lúc lập + tăng − giảm); `acct.bank_lines.allocated_vnd` (dòng chiều `in`) = phiếu thu − đảo + thu hồi + phân bổ vào khoản đặt + thanh toán nội bộ (ADR 0192), `deducted_vnd` = các khoản khấu trừ. Lưu để lọc / sắp trang trên cả tập mà không cộng lại từng dòng; mỗi lệnh ghi dòng chi tiết cập nhật tổng trong CÙNG giao dịch, dưới khoá dòng của khoản / dòng sao kê | Tổng của khoản phải thu: `acct.cash_in._allocate`, `acct.corrections`. Tổng của dòng sao kê: mỗi loại phần phân bổ một nơi ghi — phiếu thu `acct.cash_in._allocate`, đảo phiếu `acct.corrections`, tiền đặt hoàn về `acct.placements`, tiền thu hồi `acct.settlements.recover_payment`, khấu trừ của bên trả `acct.goods.settle_line`, phần phân bổ vào thanh toán nội bộ `acct.intercompany.intercompany_settle` / `intercompany_reverse` (ADR 0192) (không nơi nào khác sửa tổng); kiểm lệch theo tập trên dữ liệu thật: `acct/integrity.py` `_drift` (mục `money_drift` của kiểm toàn vẹn tiền) | `test_money_stress::test_set_based_drift_check_matches_the_per_row_definition`, `test_money_stress::_money_ok` sau từng kịch bản ghi đồng thời. Đo 24/11/2026 trên 5.923 khoản phải thu của một bản cài: 0 lệch (Codex) |


## Công nợ giữa các pháp nhân cùng công ty (ADR 0192)

| Bất biến | Nơi giữ | Test |
|---|---|---|
| Mỗi khoản nội bộ là một CẶP: hai bút toán, mỗi bút toán ở sổ một pháp nhân, cùng mã cặp (tham chiếu ``source_ref``), ghi trong CÙNG giao dịch; không có chân lẻ; hai chân cùng pháp nhân bị từ chối | `acct.pairs.post` (mọi đường ghi cặp — thu hộ, ghi tay, thanh toán, đảo phiếu thu hộ — đi qua đây); DB: CHECK `intercompany_pairs_two_entities_check` (finance/006) | `test_intercompany_pair::test_a_recorded_pair_writes_both_legs_in_one_transaction_and_once_per_line_key`, `::test_one_leg_never_lives_alone_and_same_entity_or_locked_side_is_refused` |
| Kỳ đã khoá ở MỘT bên ⇒ cả cặp bị từ chối trước khi ghi gì, báo rõ pháp nhân nào (trigger khoá kỳ của sổ cái vẫn là cửa chặn thật) | `acct.pairs.refuse_locked` | `test_intercompany_pair::test_a_locked_period_on_either_side_refuses_the_whole_collection_and_writes_nothing` |
| Thu hộ (tiền về tài khoản pháp nhân A cho khoản phải thu của pháp nhân B) là phiếu thu như mọi phiếu thu (phiếu, trạng thái, sự kiện, phí thu hộ, khoá chống lặp `acct.payment:<phiếu>`) + chân thứ hai ở sổ A; đảo phiếu đảo cả hai chân cùng mã cặp | `acct.cash_in._allocate`, `acct.corrections.release` | `test_intercompany_pair::test_money_for_a_receivable_of_entity_b_landing_in_entity_a_books_two_symmetric_legs_with_one_pair_key` |
| Đối chiếu hai sổ là PHÉP TÍNH trên dòng bút toán theo (pháp nhân, tài khoản nội bộ, mã cặp) — không bảng số dư; bút toán đảo giữ mã cặp của bút toán gốc nên đảo một chân lộ ra đúng mã cặp | `ledger.ref_totals` + `acct.intercompany.reconcile_pairs` | `test_intercompany_pair::test_reconciliation_reports_a_difference_with_the_pair_key_when_one_leg_is_reversed` |
| Báo cáo kết quả kinh doanh GỘP mọi pháp nhân không tính doanh thu / chi phí của hoá đơn dịch vụ nội bộ; sổ từng pháp nhân giữ đủ | `acct.expenses._pnl` (`ledger.month_totals(exclude_sources=…)`) | `test_intercompany_pair::test_the_group_profit_report_leaves_out_internal_service_invoices_but_each_entity_keeps_them` |

## Ghế agent (ADR 0284)

| Bất biến | Nơi giữ | Test |
|---|---|---|
| Hạn mức chi của ghế agent — executor giữ: lệnh khai ô tiền (`Module.command(spend=)`) chạy bằng ghế ⇒ GIỮ CHỖ số đó dưới khoá của ghế TRƯỚC khi gửi (kể cả trước bước chuẩn bị gọi nhà cung cấp — khoản giữ chỗ commit trước khi nhả kết nối); so (đã tiêu + đang giữ + chưa rõ + khoản mới) với hạn mức mỗi lần / tổng / theo kỳ; vượt hay chưa giao hạn mức ⇒ đề xuất, không giữ gì. Gói không tự so | `seat_gate.reserve` (gọi từ `executor._run`) | `test_agent_seats::test_over_the_money_limit_becomes_a_proposal`, `::test_two_holds_at_once_do_not_overrun_the_budget` |
| Sổ giữ chỗ chỉ thêm (`core.seat_holds` — ứng dụng không UPDATE / DELETE), khoá chống lặp (ghế, loại, mã lệnh, sự kiện); khoản chưa rõ kết quả (`unknown` — mất mạng, hết giờ, phần ghi sau khi gửi hỏng) tính như ĐÃ TIÊU tới khi người đối soát (`core.reconcile_seat_hold`); chỉ lỗi nghiệp vụ của bước chuẩn bị (chắc chắn chưa gửi) mới trả ngân sách | `seat_gate.mark`, `seat_gate.totals` | `test_agent_seats::test_unknown_outcome_counts_as_spent_until_reconciled`, `::test_mandate_is_versioned_and_append_only` |
| Ngân sách model của ghế bằng TIỀN: giữ chỗ mức tối đa một lượt trước khi gửi, quyết toán theo chi phí thật (không tra được giá ⇒ đủ mức đã giữ); hết ⇒ `ai.run` từ chối, không gửi gì | `seat_gate.model_hold` (gọi từ `ai.run`) | `test_agent_seats::test_ai_run_from_a_seat_prep_bills_the_delegator_and_the_seat_budget` |

## Luật cho gói ghi tiền (qua các họ thao tác của Tài chính)

- **Chứng từ tiền đã lập không lập lại với dữ kiện khác.** Muốn đổi số: giảm (giấy báo có) / tăng cùng khoản (điều chỉnh tăng, api 1.90); đổi hẳn: huỷ, rồi lập lại bằng **tham chiếu mới** — thêm lần
  lập vào tham chiếu (`<tham chiếu>#2`, tất định từ những gì đã lập để lần thử lại ra đúng tham chiếu cũ). Gửi lại khác dữ kiện với tham chiếu cũ ⇒ Conflict.
- **Gói không tự kiểm trùng dữ kiện tiền** (số tiền, phí, ngày): gửi thẳng, lõi so (bảng trên). Ngày / pháp nhân chỉ gửi khi người dùng nêu rõ — gửi
  "hôm nay" thay cho ô trống biến lần nhập lại hôm sau thành Conflict.
- **Vòng quét lập hàng loạt cô lập lỗi từng mục** (điểm lưu theo khách / chứng từ): một Conflict không dừng cả công ty, mục lỗi được báo.

## Đọc sổ cho gói

| Bất biến | Nơi giữ | Test |
|---|---|---|
| Một báo cáo không ghép hai trạng thái sổ hay hai phiên bản ánh xạ: token phủ CẢ sổ của pháp nhân (không theo kỳ), dùng chung cho số dư và dòng | `ledger_read._snapshot`, `ledger.journal_count` (đúng vì bút toán một khối + chỉ thêm) | `test_ledger_read::test_snapshot_refuses_to_mix_two_ledger_states_or_two_mappings`, `::test_one_token_covers_opening_balances_and_period_lines` |
