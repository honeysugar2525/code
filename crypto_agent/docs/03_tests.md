# フェーズ4: テストと要件の対応

実行: `cd crypto_agent && python3 -m pytest -q`(77件)

| 要件 | テスト |
|---|---|
| R1 未来のデータを使わない | `test_state_engine.py::test_snapshot_rejects_lookahead`, `test_out_of_order_event_rejected`, `test_snapshot_does_not_change_when_future_data_arrives_later` |
| R1 400トークン未満 | `test_snapshot_fields_are_causal_and_under_token_budget`, `test_oversized_context_is_refused`, `test_token_estimator_is_conservative` |
| R2 コードで計算 | `test_inventory_and_drawdown_are_computed_in_code`, `test_flow_and_trend_labels`, `test_stale_data_and_crash_flags` |
| R3 1回の呼び出しに全候補 | `test_jev_schema.py::test_compiles_one_batched_request_for_all_candidates`, `test_request_matches_typesafe_openapi_required_fields`, `test_loop.py::test_one_batched_jev_call_and_open_then_take_profit` |
| R3 壊れた答えは見送り | `test_malformed_answer_fails_closed_for_that_candidate_only`, `test_schema_rejects_changed_option_sets`, `test_render_only_fills_known_placeholders` |
| R4 ゲート | `test_policy.py::test_each_gate_blocks`(6通り), `test_confidence_threshold_is_strictly_greater_than_080`, `test_code_risk_state_overrides_model`, `test_direction_not_allowed_by_candidate` |
| R5 ケリー | `test_kelly_three_outcome`, `test_quarter_kelly_is_the_ceiling`, `test_no_trade_when_barrier_is_smaller_than_costs`, `test_calibration_can_only_shrink_win_probability` |
| R6 ハードリスク | `test_risk.py`(上限を緩められない、未武装なら止まる、KILL ファイル、ドローダウン、日次損失、注文ごとの確認、ポジション・総額、レート、封印の偽造) |
| R6 キルスイッチで全決済 | `test_loop.py::test_tripped_kill_switch_flattens_everything`, `test_unarmed_kill_switch_places_no_orders` |
| R7 エスカレーション | `test_escalation_on_low_confidence_only_when_something_is_at_stake`, `test_escalation_on_regime_flip_to_crisis`, `test_low_confidence_with_position_escalates_and_brain_can_only_cut`, `test_brain_output_cannot_open_or_enlarge`, `test_escalator_cooldown_and_daily_cap`, `test_escalator_turns_brain_errors_into_hold` |
| R7 Opus の呼び出し方 | `test_clients.py::test_claude_brain_request_uses_opus_structured_output_and_fallback`, `test_claude_brain_refusal_raises` |
| R8 夜間レビュー | `test_review.py::test_nightly_review_end_to_end_never_touches_risk_config`, `test_brier_scores`, `test_barrier_label`, `test_calibration_fit_shrinks_overconfidence`, `test_proposal_cannot_change_option_names` |
| R9 ゲート | `test_gate_detects_changes_after_approval`, `test_schema_ship_requires_gate` |
| Jev の HTTP | `test_typesafe_request_shape_and_auth`, `test_typesafe_retries_429_then_succeeds`, `test_typesafe_does_not_retry_auth_errors` |
| 再起動 | `test_high_water_mark_survives_restart` |

`tests/fixtures/typesafe_openapi_excerpt.json` は、2026-11-30 に `https://api.typesafe.ai/openapi.json`(版 0.2.0)から抜き出した必須項目です。
