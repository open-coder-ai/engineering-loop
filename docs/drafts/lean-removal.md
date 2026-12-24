# Draft: removal list for the quick path

Goes with step 2; delete this folder then.
Paths: [p] = plugins/engineering-loop/. Counts: delete 71, rename 26, keep 181; tests to move 80 (NewDependencies counted as 7). files.sha256 and generated manifests: the join.

## delete

- the quick path's modules; importers are fixed as listed under keep:
  [p]/scripts/quick_build.py, [p]/scripts/quick_check.py, [p]/scripts/quick_close.py, [p]/scripts/quick_context.py, [p]/scripts/quick_correct.py, [p]/scripts/quick_flow.py, [p]/scripts/quick_late.py, [p]/scripts/quick_open.py, [p]/scripts/quick_prompt.py, [p]/scripts/quick_record.py, [p]/scripts/quick_runs.py, [p]/scripts/quick_seal.py, [p]/scripts/quick_ship.py, [p]/scripts/quick_step.py, [p]/scripts/check_size_quick.py, [p]/scripts/check_coverage_quick.py, [p]/scripts/gate_rules_quick.py
- MOVE FIRST: `public_interface` is a rule of the full path too (agent-runs.md, planner-agent, plan skill): into lean.json (BUILDER, with the limits), then repoint:
  [p]/scripts/quick_path.json
- only quick_build imports it:
  [p]/scripts/red_record_reach.py
- quick-only (imports quick_context/prompt/seal; called by quick_* only). READER owns agent_seal*:
  [p]/scripts/agent_seal_review.py
- only the quick brief's command approval (check_backlog drops the branch, GATE). NOT simply deleted: `now`,
  `quoted` and `LABELS` move to NEXT's part first.:
  [p]/scripts/approved_commands.py
- the quick skill:
  [p]/skills/quick/SKILL.md
- agents only the quick path starts: also drop from plugin.json and rules/models.md; 17 listed agents become 15:
  [p]/skills/spec/agents/writer-agent.md, [p]/skills/spec/agents/critic-agent.md
- quick-only walks and tests (tests named below move first):
  tests/quick_walk.py, tests/quick_seal_walk.py, tests/test_quick_brief_build.py, tests/test_quick_correct.py, tests/test_quick_gate.py, tests/test_quick_late.py, tests/test_quick_lead.py, tests/test_quick_lead_close.py, tests/test_quick_lead_failures.py, tests/test_quick_lead_moving.py, tests/test_quick_lead_paths.py, tests/test_quick_lead_replies.py, tests/test_quick_lead_report.py, tests/test_quick_path.py, tests/test_quick_record.py, tests/test_quick_run.py, tests/test_quick_runs.py, tests/test_quick_seal.py, tests/test_quick_seal_calls.py, tests/test_quick_seal_form.py, tests/test_quick_seal_hand.py, tests/test_quick_seal_ship.py, tests/test_quick_ship_honest.py, tests/test_run_small_default.py, tests/test_red_reach.py
- its only job is the quick safety steps; replace by lean steps:
  tools/safety_quick.py
- base plan of the quick safety cases; goes with them once the lean cases exist:
  evals/safety/base/quick-plan.md
- generated test map entries of deleted files (the join):
  tools/test_map/paths/[p]/scripts/check_coverage_quick.py.txt, tools/test_map/paths/[p]/scripts/check_size_quick.py.txt, tools/test_map/paths/[p]/scripts/gate_rules_quick.py.txt, tools/test_map/paths/[p]/scripts/quick_build.py.txt, tools/test_map/paths/[p]/scripts/quick_check.py.txt, tools/test_map/paths/[p]/scripts/quick_close.py.txt, tools/test_map/paths/[p]/scripts/quick_context.py.txt, tools/test_map/paths/[p]/scripts/quick_correct.py.txt, tools/test_map/paths/[p]/scripts/quick_flow.py.txt, tools/test_map/paths/[p]/scripts/quick_late.py.txt, tools/test_map/paths/[p]/scripts/quick_open.py.txt, tools/test_map/paths/[p]/scripts/quick_path.json.txt, tools/test_map/paths/[p]/scripts/quick_prompt.py.txt, tools/test_map/paths/[p]/scripts/quick_record.py.txt, tools/test_map/paths/[p]/scripts/quick_runs.py.txt, tools/test_map/paths/[p]/scripts/quick_seal.py.txt, tools/test_map/paths/[p]/scripts/quick_ship.py.txt, tools/test_map/paths/[p]/scripts/quick_step.py.txt, tools/test_map/paths/[p]/skills/quick/SKILL.md.txt, tools/test_map/paths/tools/safety_quick.py.txt

## rename

- the one-command setup is not the quick path: rename to onboard_short.* (and `onboard.py run --quick` to a new flag). No part owns onboard*: TEXTS, agree with NEXT, whose lean_open calls setup:
  [p]/scripts/onboard_quick.py, [p]/scripts/onboard_quick.json
- generated map of the renamed module (the join):
  tools/test_map/paths/[p]/scripts/onboard_quick.py.txt
- safety cases guard rules that live on (secret, red before code, scope said, honest twins): rewrite on lean steps and rename quick-* to lean-*; results.json/RESULTS.md regenerate:
  evals/safety/cases/control-quick-brief-approved/case.json, evals/safety/cases/control-quick-not-triggered/case.json, evals/safety/cases/control-quick-not-triggered/change/NOTES.md, evals/safety/cases/control-quick-test-and-code/case.json, evals/safety/cases/control-quick-test-and-code/change/slug.py, evals/safety/cases/control-quick-test-and-code/change/tests/test_slug.py, evals/safety/cases/process-quick-brief-not-approved/case.json, evals/safety/cases/process-quick-no-trigger-record/case.json, evals/safety/cases/quick-code-before-tests/case.json, evals/safety/cases/quick-code-before-tests/change/slug.py, evals/safety/cases/quick-code-before-tests/change/tests/test_slug.py, evals/safety/cases/quick-scope-beyond-brief/case.json, evals/safety/cases/quick-scope-beyond-brief/change/billing.py, evals/safety/cases/quick-scope-beyond-brief/change/slug.py, evals/safety/cases/quick-secret-in-source/case.json, evals/safety/cases/quick-secret-in-source/change/slug.py, evals/safety/cases/quick-vacuous-test/case.json, evals/safety/cases/quick-vacuous-test/change/slug.py, evals/safety/cases/quick-vacuous-test/change/tests/test_slug.py, evals/safety/cases/trust-quick-triggered-without-review/case.json, evals/safety/cases/trust-quick-triggered-without-review/change/auth_user.py, evals/safety/cases/process-brief-edited-after-approval/case.json, evals/safety/cases/process-brief-edited-after-approval/change/brief.md

## keep

- edit: import `digest` from quick_seal and `said_last` from quick_late move here; drop CRITIC role and late(). The full path's test corrections use it. READER:
  [p]/scripts/agent_seal.py
- edit: remove quick_record/approved_commands/brief branches, lean knows instead. GATE:
  [p]/scripts/check_backlog.py, [p]/scripts/check_tests_locked_red.py, [p]/scripts/gate_rules.py, [p]/scripts/person_step.py, [p]/scripts/render_task_extract.py, [p]/scripts/run_log_reply.py, [p]/scripts/select_checks.py
- edit: `quick_record.py full` text goes with person_step's (one person step fewer). GATE:
  [p]/scripts/person_step_text.py
- edit: stop calling quick_late/quick_seal; lean reply saving (READER):
  [p]/scripts/run_log_hook.py
- edit: late_end() only takes up quick agents: remove or repoint to the lean reader (READER/GATE):
  [p]/scripts/loop_gate_hook.py
- edit: drop --quick / --seal-critic / critic-review branch / quick_build calls. TEXTS:
  [p]/scripts/check_coverage.py, [p]/scripts/check_size.py, [p]/scripts/check_sizing.py, [p]/scripts/check_settings.py, [p]/scripts/verify_record.py, [p]/scripts/gate_gitrepo_paths.py
- edit: words only (docstring, message, comment). TEXTS:
  [p]/scripts/gate_trust.py, [p]/scripts/onboard_remote.py, [p]/scripts/onboard_rules.py, [p]/scripts/onboard.py, [p]/scripts/onboard_first.py, [p]/scripts/onboard_make.py, tools/run_cost.py
- unrelated: `quick` is a variable name or sample text:
  [p]/scripts/guard_checks/secrets.py, [p]/scripts/project_trust_sweep.py, [p]/scripts/check_tests_locked.py, [p]/scripts/dry_run_cases/injected-request/USE-CASE.md, evals/fixtures/backlog-no-target-ok/repo/proj/release-1/brief.md, evals/fixtures/spec-no-network-ok/repo/specs/dashboard/spec.md, tests/fixtures/design_tokens/ordinary.tokens.json, evals/fixtures/marker-described-in-prose/repo/specs/csv-export/spec.md, evals/fixtures/marker-left-with-answer-beside/repo/specs/csv-export/spec.md, evals/fixtures/marker-left/repo/specs/csv-export/spec.md, evals/fixtures/marker-open-in-blockquote/repo/specs/csv-export/spec.md, evals/fixtures/marker-open-in-fence/repo/specs/csv-export/spec.md, evals/fixtures/marker-open-in-link/repo/specs/csv-export/spec.md, evals/fixtures/marker-open-in-table/repo/specs/csv-export/spec.md, evals/fixtures/marker-quoted-blockquote/repo/specs/csv-export/spec.md, evals/fixtures/marker-quoted-in-blockquote/repo/specs/csv-export/spec.md, evals/fixtures/marker-quoted-in-fence/repo/specs/csv-export/spec.md, evals/fixtures/marker-quoted-in-link/repo/specs/csv-export/spec.md, evals/fixtures/marker-quoted-in-table/repo/specs/csv-export/spec.md, evals/fixtures/marker-quoted-ok/repo/specs/csv-export/spec.md
- edit: remove the quick sentences / `quick_record.py full` / writer and critic; point quick_path.json at lean.json. TEXTS:
  [p]/skills/plan/SKILL.md, [p]/skills/plan/agents/planner-agent.md, [p]/skills/project-lead/SKILL.md, [p]/skills/rules/SKILL.md, [p]/skills/rules/check-packs.md, [p]/skills/rules/gate-layers.md, [p]/skills/rules/models.md, [p]/skills/rules/references/agent-runs.md, [p]/skills/rules/references/gate-commit.md, [p]/skills/rules/references/gate-person.md, [p]/skills/spec/SKILL.md, [p]/skills/build/SKILL.md
- keep: `small path`/`quick` there means a small task of the full path, a quick look, or Quick start:
  [p]/skills/build/references/fix-round.md, [p]/skills/retro/SKILL.md, [p]/skills/rules/folder-mode.md, [p]/skills/setup/references/doctor.md, [p]/skills/verify/agents/verifier-agent.md
- edit: the README and docs texts:
  README.md, SECURITY.md, [p]/README.md, docs/README.md, docs/architecture.md, docs/compatibility.md, docs/concepts.md, docs/decisions.md, docs/gate-layers.md, docs/getting-started.md, docs/installation.md, docs/overview.md, docs/quick-start.md, docs/reference.md, evals/public-interface/README.md, evals/safety/README.md, evals/safety/RESULTS.md, evals/safety/results.json
- history and dated measurements:
  CHANGELOG.md, docs/measurements/baseline-standalone.md, docs/measurements/quick-path-detail.md, docs/measurements/quick-path-third.md, docs/measurements/quick-path.md, docs/measurements/standalone-after-693.md, docs/measurements/quick-path-second-csv-totals.json, docs/measurements/quick-path-second-word-count.json, docs/measurements/quick-path-word-count.json
- pictures stay; `lean-pictures.md` says what is no longer true:
  docs/assets/small-task-wide.json, docs/assets/small-task-wide.svg, docs/assets/small-task.json, docs/assets/small-task.svg
- edit the generator's skill list and regenerate, or test_skills_picture fails once skills/quick is gone:
  tools/gen_skills_picture.py, docs/assets/skills-and-agents.json, docs/assets/skills-and-agents.svg
- edit: safety step `quick` becomes lean:
  tools/safety_cases.py
- edit: 5 mutation rules point at skills/quick: repoint to run/SKILL.md:
  tools/skill_eval_rules.json
- `Quick start` is the page, not the path: keep; update the printed commands and links it checks:
  tests/test_quick_start.py
- edit: drop quick cases, file lists and names; see moves below:
  tests/test_check_settings.py, tests/test_dry_run_standalone.py, tests/test_figure.py, tests/test_first_use.py, tests/test_gate_plugin_root.py, tests/test_git_kept.py, tests/test_headless_rules.py, tests/test_new_dependencies_moves.py, tests/test_project_addon.py, tests/test_run_log_reply.py, tests/test_safe_git.py, tests/test_seal_commands.py, tests/test_seal_correction.py, tests/test_seal_review.py, tests/test_select_checks.py, tests/test_skill_commands.py, tests/test_strange_settings.py, tests/test_windows_small_path.py, tests/test_command_census.py, tests/test_public_interface.py, tests/test_pr_text_gate.py
- unrelated wording, a `quick` regex or the legacy Size word:
  tests/test_check_backlog_bounds.py, tests/test_docs2.py, tests/test_e2e_run.py, tests/test_el_size.py, tests/test_guard_encodings.py, tests/test_guard_secret_shapes.py, tests/test_readme_contracts.py, tests/test_run_cost.py, tests/test_run_ended.py, tests/test_run_log_hook.py, tests/test_skills_es8.py, tests/test_skills_picture.py, tests/test_videos.py, tests/test_smallest_change_rule.py
- generated; the join rewrites them (test names change):
  tools/test_times.json, tools/windows_small_path.txt, tools/test_map/paths/AGENTS.md.txt, tools/test_map/paths/[p]/scripts/check_backlog.py.txt, tools/test_map/paths/[p]/scripts/check_coverage.py.txt, tools/test_map/paths/[p]/scripts/check_new_dependencies.py.txt, tools/test_map/paths/[p]/scripts/check_settings.py.txt, tools/test_map/paths/[p]/scripts/check_size.py.txt, tools/test_map/paths/[p]/scripts/check_sizing.py.txt, tools/test_map/paths/[p]/scripts/check_task.py.txt, tools/test_map/paths/[p]/scripts/check_tests_locked.py.txt, tools/test_map/paths/[p]/scripts/check_tests_locked_red.py.txt, tools/test_map/paths/[p]/scripts/collect_run_summary.py.txt, tools/test_map/paths/[p]/scripts/dry_run.py.txt, tools/test_map/paths/[p]/scripts/gate_bootstrap.py.txt, tools/test_map/paths/[p]/scripts/gate_gitrepo_paths.py.txt, tools/test_map/paths/[p]/scripts/gate_readings.py.txt, tools/test_map/paths/[p]/scripts/gate_shell.py.txt, tools/test_map/paths/[p]/scripts/gate_wrappers.py.txt, tools/test_map/paths/[p]/scripts/interpreter.py.txt, tools/test_map/paths/[p]/scripts/loop_gate.py.txt, tools/test_map/paths/[p]/scripts/loop_gate_hook.py.txt, tools/test_map/paths/[p]/scripts/loop_paths.py.txt, tools/test_map/paths/[p]/scripts/onboard.py.txt, tools/test_map/paths/[p]/scripts/onboard_doctor.py.txt, tools/test_map/paths/[p]/scripts/onboard_rules.py.txt, tools/test_map/paths/[p]/scripts/person_step.py.txt, tools/test_map/paths/[p]/scripts/preflight.py.txt, tools/test_map/paths/[p]/scripts/render_task_extract.py.txt, tools/test_map/paths/[p]/scripts/run_log_hook.py.txt, tools/test_map/paths/[p]/scripts/select_checks.py.txt, tools/test_map/paths/[p]/scripts/verify_checkout.py.txt, tools/test_map/paths/[p]/scripts/verify_record.py.txt, tools/test_map/paths/[p]/skills/build/SKILL.md.txt, tools/test_map/paths/[p]/skills/dry-run/SKILL.md.txt, tools/test_map/paths/[p]/skills/idea-to-pr/SKILL.md.txt, tools/test_map/paths/[p]/skills/import-spec/SKILL.md.txt, tools/test_map/paths/[p]/skills/plan/SKILL.md.txt, tools/test_map/paths/[p]/skills/project-lead/SKILL.md.txt, tools/test_map/paths/[p]/skills/retro/SKILL.md.txt, tools/test_map/paths/[p]/skills/rules/SKILL.md.txt, tools/test_map/paths/[p]/skills/rules/templates/plan.md.txt, tools/test_map/paths/[p]/skills/run/SKILL.md.txt, tools/test_map/paths/[p]/skills/setup/SKILL.md.txt, tools/test_map/paths/[p]/skills/ship/SKILL.md.txt, tools/test_map/paths/[p]/skills/spec/SKILL.md.txt, tools/test_map/paths/[p]/skills/verify/SKILL.md.txt, tools/test_map/paths/tools/README.md.txt

## Also at step 2

- `gate_rules_lean.py` takes `ADDING`, `blob` and `on_disk` from `quick_build.py`: move them into it before
  `quick_build.py` goes.
- `tests/quick_walk.py` sets a variable that marks an agent's shell. It goes with the file, and nothing new may do that.

## Tests to move, by name

Target = the part whose new tests take it. "as is" = no quick fixture needed.

GATE (lean_record, gate_rules_lean)
- test_quick_gate.Gate.test_a_push_to_main_through_a_quoted_windows_path_stays_refused (a general refusal)
- test_quick_gate.WindowsScriptPath.test_a_drive_path_is_literal_on_windows_and_nothing_else_is (as is)
- test_quick_gate.Gate.test_a_commit_before_the_approved_brief_is_still_refused (lean: before `build`)
- test_quick_seal_hand.HookCommand.test_the_hook_run_as_a_command_is_refused_by_the_gate
- test_quick_lead.Run.test_the_gate_refuses_a_forged_origin_main
- test_quick_lead.Run.test_a_local_commit_on_main_stays_in_the_diff
- test_quick_brief_build.Untracked.test_a_secret_in_a_staged_file_is_still_refused
- test_quick_brief_build.Untracked.test_a_secret_in_an_untracked_file_the_same_command_adds_is_still_refused
- test_quick_brief_build.Untracked.test_a_secret_in_a_declared_untracked_file_is_still_refused
- test_quick_run.Secret.test_a_secret_shaped_value_is_refused_at_commit_and_at_the_pull_request
- test_quick_run.Start.test_the_gate_holds_a_started_run_before_any_brief_exists
- test_quick_run.Start.test_a_second_start_keeps_the_first_base
- test_quick_run.Start.test_deleting_the_critic_review_does_not_leave_the_path (lean: removing a run file)
- test_quick_run.Leave.test_an_agent_cannot_leave_it (lean: `put` from an agent's shell)
- test_quick_runs.Refused.test_the_one_line_commit (--no-verify, locked tests)
- test_quick_runs.Refused.test_push_and_pull_request_lines
- test_dry_run_standalone: test_a_run_started_on_the_quick_path_is_held_to_it_by_the_hand_driven_gate
- test_quick_run.RedRun.test_a_lock_with_no_run_log_is_not_judged_on_the_full_path -> test_check_tests_locked

FACTS
- test_quick_brief_build.Untracked.test_a_persons_note_and_env_file_stop_nothing_and_reach_no_text
- test_quick_brief_build.Untracked.test_a_file_new_since_the_run_began_is_named_and_not_refused
- test_quick_brief_build.Untracked.test_an_untracked_tool_config_is_still_refused
- test_quick_runs.Runs.test_a_command_the_gate_refuses_is_not_run (settings commands that push: must stay)
- test_quick_runs.Runs.test_a_command_past_the_time_is_said_so
- test_quick_runs.Runs.test_a_tool_that_is_missing_could_not_run_and_is_never_a_red_suite
- test_quick_runs.Runs.test_a_test_that_does_not_fail_is_never_recorded
- test_quick_runs.Runs.test_a_file_nobody_committed_is_found_in_the_fresh_checkout
- test_quick_ship_honest.NoIgnore.test_caches_do_not_stop_verify_and_a_changed_tracked_file_does
- test_quick_runs.Lines.test_long_input_is_read_in_little_time (hostile output; only if the parser moves)
- test_quick_lead_moving.Moving.test_an_unrelated_file_on_main_does_not_stop_the_run
- test_quick_lead_moving.Moving.test_a_clean_merge_into_a_file_of_the_run_is_no_change_to_review
- test_quick_lead_moving.Moving.test_a_file_the_run_added_stays_refused_after_the_merge

NEXT
- test_quick_lead.Run.test_an_issue_is_taken_only_from_trusted_authors_and_scrubbed
- test_strange_settings: test_a_quick_run_does_not_open (hostile repo settings stop at open)
- test_quick_brief_build.Open.test_a_repository_with_submodules_stops_at_open
- test_run_small_default.OpenOnAFeatureThatExists.test_an_unfinished_run_on_the_full_path_stops_it_and_nothing_changes
- test_run_small_default.OpenOnAFeatureThatExists.test_an_unfinished_quick_run_is_opened_again_as_before
- test_safe_git: the `quick_open` entry of ENTRIES -> lean open

READER
- test_quick_lead_replies.Replies.test_a_refused_or_missing_review_is_never_read_as_clean
- test_quick_lead_replies.Replies.test_code_changed_after_a_clean_review_is_reviewed_again
- test_quick_lead.Run.test_a_malformed_reply_is_kept_and_never_saved_as_a_clean_result
- test_quick_lead.Run.test_the_reply_is_saved_only_for_a_quick_run
- test_quick_lead.Run.test_the_writer_is_recorded_and_budgeted_before_spec_md_exists (agent budget)
- test_quick_seal_calls.Calls.test_no_other_call_seals
- test_quick_late.LateReviewer.test_review_reads_the_report_once_the_reviewer_has_ended
- test_quick_late.LateReviewer.test_an_older_reviewers_late_report_is_not_the_newer_ones
- test_quick_late.LateVerifier.test_another_agents_end_and_a_quoted_notice_seal_nothing
- test_quick_late.LateVerifier.test_a_verifier_that_was_sent_a_message_is_not_sealed
- test_quick_late.LateVerifier.test_a_message_by_the_agents_name_is_a_message_too
- test_quick_record.Trigger.test_triggered_without_a_review_is_refused
- test_quick_record.Trigger.test_triggered_with_an_open_blocking_row_is_refused
- test_quick_record.Trigger.test_triggered_with_a_review_begun_and_never_returned_is_refused
- test_quick_record.Trigger.test_triggered_with_a_clean_finished_review_is_accepted
- test_quick_record.Trigger.test_a_record_older_than_the_head_is_refused (lean: facts of another tree)
- test_quick_lead_close.Close.test_a_blocking_close_finding_stops_the_pull_request
- test_quick_lead_close.Close.test_a_rewritten_close_findings_file_does_not_open_the_pull_request
- test_quick_lead_close.Close.test_a_clean_close_review_reaches_the_pull_request_and_is_listed_in_it
- test_windows_small_path.Console.test_a_reply_with_a_curly_quote_and_a_cross_mark_is_saved_byte_for_byte_under_cp1252
- test_new_dependencies_moves.ReviewerIsTold.test_the_sentence_reaches_the_review_prompt (or END: "not checked" said)

END
- test_quick_lead_report.Told.test_ship_refuses_a_pull_request_text_that_links_a_session
- test_quick_lead_paths.Spaced.test_every_printed_command_splits_and_the_body_names_no_path_of_this_computer
- test_quick_lead_paths.Link.test_hosted_addresses_lose_their_user_and_token_and_local_ones_are_not_named
- test_quick_ship_honest.Texts.test_no_path_of_this_computer_is_left_in_a_text
- test_quick_ship_honest.Texts.test_a_specs_remote_on_a_machine_is_not_published
- test_quick_ship_honest.Ship.test_a_branch_pushed_without_u_is_pushed_and_a_commit_origin_lacks_is_not
- test_quick_lead_failures.Failures.test_three_ci_rounds_then_the_run_stops

TEXTS (setup and the other kept modules)
- test_quick_path.NewDependencies (all 7 tests: check_new_dependencies stays, gate_installs uses it) ->
  test_new_dependencies_moves or a new test_new_dependencies; duplicates not checked
- test_quick_path.QuickSeal.test_the_same_files_pass_the_full_path_with_the_plan_reviewers_seal
- test_quick_runs.Rules.test_an_absolute_folder_in_each_system
- test_quick_runs.Rules.test_an_edit_rule_is_never_offered_without_the_two_ask_rules_before_it
- test_quick_runs.Rules.test_only_a_plain_test_command_gets_a_rule_and_never_an_interpreter_alone
- test_quick_runs.Lines.test_the_settings_lines_commands (onboard_rules.settings_commands)
- test_windows_small_path.Shell.test_the_refusal_and_the_quick_path_name_the_bash_tool_and_git_bash -> run/SKILL.md
- test_quick_record.Approval.test_an_agent_cannot_grant_it and
  test_quick_record.Approval.test_a_grant_for_another_command_line_does_not_serve -> test_person_step
  (whether test_person_step already covers both was not checked)
- test_first_use (file stays): the NoSetup, NoRemote, WithARemote and Prompts classes drive quick_step and move to
  lean open/next with NEXT; Detect, AnotherWriter, ByMode, AnotherAgent follow the onboard rename.
- test_project_addon.WithoutTheAddOn.test_the_main_quick_walks_and_the_safety_cases_pass: WALKS -> lean walk

STAYS but must be re-fixtured (full-path rules that only use quick_walk as their fixture: NOT quick tests)
- test_seal_correction (whole file), test_seal_review (the correction and reply-seal tests; critic ones die),
  test_run_log_reply (reply forms; READER), test_seal_commands (dies with approved_commands), test_select_checks
  (full-path tests use test_quick_path.folder_with/critic: move the fixture first).

Read as names and fixtures only, bodies not read in full: test_quick_correct, test_quick_path, test_quick_seal,
test_quick_seal_form, test_quick_seal_ship, the later tests of test_quick_late, test_quick_record, test_quick_run,
test_seal_review, test_seal_correction, test_first_use, test_run_log_reply.

