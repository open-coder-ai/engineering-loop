"""Tests that the README figure names exactly what the plugin ships, and that both READMEs show it."""
import hashlib
import json
import os
import re
import unittest
from xml.etree import ElementTree

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, "plugins", "engineering-loop")
ASSETS = os.path.join(ROOT, "docs", "assets")


def figures():
    """Return the stages of the single-run figure and the cards of the project figure."""
    return load(ASSETS, "engineering-loop.json")["stages"], load(ASSETS, "project-loop.json")["cards"]


def load(*parts):
    """Return the parsed JSON file at the path."""
    with open(os.path.join(*parts), encoding="utf-8") as handle:
        return json.load(handle)


# the light loop's agents: these figures draw the full path, as they leave out the lean scripts below
LEAN_AGENTS = {"skills/run/agents/coder-agent.md", "skills/run/agents/reader-agent.md"}


LIBRARIES = (
    # the lean path: run by lean_step.py and the lines its steps print, or imported; no skill names them yet
    "gate_judge_lean.py", "gate_lean_taken.py", "gate_lean_text.py", "gate_mcp_lean.py", "gate_rules_lean.py", "gate_rules_lean_carried.py",
    "lean_beside.py",
    "lean_builder.py", "lean_client.py", "lean_check.py", "lean_check_stop.py", "lean_commands.py", "lean_drop.py", "lean_end.py", "lean_end_claims.py",
    "lean_end_shown.py", "lean_facts_alone.py", "lean_facts_cut.py", "lean_facts_titles.py", "lean_facts_whole.py",
    "lean_end_facts.py", "lean_end_git.py", "lean_end_held.py", "lean_end_read.py",
    "lean_end_say.py", "lean_end_title.py", "lean_points_text.py",
    "lean_end_who.py", "lean_facts.py", "lean_facts_hollow.py", "lean_facts_named.py", "lean_facts_near.py",
    "lean_facts_new.py", "lean_new_packages.py", "lean_new_readers.py",
    "lean_facts_old.py", "lean_facts_origin.py", "lean_facts_own.py", "lean_facts_points.py", "lean_facts_red.py",
    "lean_facts_lacks.py",
    "lean_facts_report.py", "lean_facts_run.py", "lean_facts_scan.py", "lean_facts_sheet.py", "lean_facts_shims.py", "lean_facts_tree.py",
    "lean_asked.py", "lean_kept.py", "lean_kinds.py",
    "lean_limits.py", "lean_lost.py", "lean_lost_place.py", "lean_told.py", "lean_said.py", "lean_modules.py", "lean_moved.py", "lean_named.py", "lean_next.py", "lean_next_points.py",
    "lean_open.py",
    "lean_facts_broken.py", "lean_facts_collected.py", "lean_facts_printed.py", "lean_facts_runners.py",
    "lean_facts_reach.py", "lean_facts_same.py", "lean_facts_tests.py", "lean_facts_tests_lines.py", "lean_facts_weak.py",
    "lean_place.py", "lean_points.py", "lean_reader.py", "lean_reader_inputs.py", "lean_rule_files.py",
    "lean_reader_reply.py",
    "lean_record.py", "lean_runs.py", "lean_setup.py", "lean_ship.py", "lean_ship_said.py", "lean_show.py",
    "lean_step.py", "lean_tests.py", "lean_wish.py",
    # RULES-FINDER: the written rules of a repository, read by project_rules.py for project_rules_hook.py; not drawn
    "project_rules.py", "project_rules_git.py", "project_rules_match.py", "project_rules_md.py",
    # RULES-ACT: the hook for those rules; its entry in hooks/ is not made yet, and the hook imports the rest
    "project_rules_hook.py", "project_rules_state.py", "project_rules_act.py", "project_rules_act_git.py",
    "project_rules_act_push.py", "project_rules_act_commit.py", "project_rules_act_deps.py",
    # the findings line shapes, imported by collect_run_summary_findings.py
    "collect_run_summary_shapes.py",
    "gate_fed.py",  # the texts a shell is given on stdin: read by the gate, no CLI
    "gate_has_project.py",  # C1: asks whether a repo has a project and loads the add-on; no CLI
    "gate_plain_folder.py",  # C1: the answers outside git where no folder mode was recorded
    # EL-SIZE: the Size line check, run by check_coverage.py (--stage spec and --stage plan), drawn as that check
    "check_size.py",
    # the fix tasks beside that line, imported by it; the scratch copy of run_in_checkout.py, imported by that
    "check_fix_tasks.py", "run_in_scratch.py",
    "check_new_dependencies.py",  # run by gate_installs.py and check_task.py; the figure draws neither call
    "onboard_rules.py",  # read by the short setup; no CLI
    # EL-MOD: the person's model answers (model_choice.py) and the permission mode word of a launch (project_run_launch.py)
    "model_choice.py", "project_run_launch.py",
    "collect_run_summary_render.py",  # L3: the rendered rows of run-summary.md and progress.md; imported, no CLI
    "collect_run_summary_rows.py",  # F-EL-RUNLOG: the counted rows of run-summary.md; imported by write, no CLI
    "project_run_merge.py", "project_run_transcripts.py",  # F-EL-STATE2: the driver's clean merge and its output files; imported by project_run.py, no CLI
    "project_run_stall.py",  # EL-WATCH: the stall retry of project_run.py; imported by it, no CLI
    "project_run_failure.py",  # RUN4-START: the failed-check text of project_run.py; imported by it, no CLI
    "preflight_commands_why.py",  # CHECK6-CAUSE: imported by preflight_commands.py, no CLI
    "preflight_commands_new.py",  # CHECK6-NEW-TESTS: imported by preflight_commands.py, no CLI
    "project_net.py", "project_guard_merge.py",  # LEAD-FIX-2: imported by project_run.py and project_guard_run.py, no CLI
    # EL-X2: reads another agent's hook input as Claude Code's and prints its refusal; imported by gate_rules.py
    "gate_agents.py",
    "gate_graphql_read.py",  # EL-GATE-GH: reads a GraphQL document's mutations for the gh rules; imported, no CLI
    # RUN3-GATE: program text of sed/awk/grep, the plugin-script variable rule, carried_findings; imported by the gate, no CLI
    "gate_programtext.py", "gate_trust_scripts.py", "gate_trust_names.py", "gate_trust_develop.py", "gate_layout2_carried.py",
    "gate_named_branch.py",
    # EL-LOGVIS: the Agent tool's run-log hook (hooks/claude-hooks.json); a record writer, not a check
    "run_log_hook.py",
    "run_models.py",  # RUN2-B: records a direct run's models in its own state; a record writer, not a check
    "interpreter.py",  # F-EL-PY: names the python that starts here; imported by preflight, no CLI
    "command_log.py",  # F-EL-SKILLS: the --log file of run_in_checkout.py and run_in_worktree.py; imported, no CLI
    # ES-2: intake's settings sync and the person's accept of a preflight fail; the preflight and the format check import
    "sync_settings.py", "preflight_accept.py", "check_backlog_consistency.py",
    "specs_remote.py",  # SPECS-REMOTE-STEP: a person's step that gives the specs repo its remote; not a stage's check
    "records_accept.py",  # a person's step that takes the notes as the home's copy; not a stage's check
    "onboard.py", "onboard_make.py", "onboard_undo.py", "onboard_remote.py", "loop_paths_gh.py",
    "onboard_doctor.py", "onboard_project.py", "onboard_fix.py", "onboard_resume.py", "onboard_status.py",
    "onboard_detect.py", "onboard_first.py",
    "onboard_short.py",  # the short setup; imported by onboard.py, no CLI
    "onboard_suites.py",  # a project's test suites; imported by the setup and the facts, no CLI
    "preflight_remotes.py",  # LOCAL-EARLY: the `remotes` line of preflight.py, imported by it; no CLI of its own
      # F-EL-ONBOARD: first-run setup in one step; not a stage's check
    "check_settings.py",  # F-EL-SKILLS: the settings file's lines, checked at step 0 and by setup; not one of a stage's checks
    # EL-TOOLCHAIN: the venv table and its provisioning, imported by preflight_commands.py and project_run.py; no CLI
    "toolchain.py", "toolchain_venv.py", "preflight_toolchain.py",
    # FM-4d: the specs store in folder mode; imported by project_run.py, project_verify_base.py and others, no CLI
    "folder_specs.py", "folder_specs_verify.py", "project_run_job.py",
    # a runner for other scripts, no command line of its own
    "loop_run_ended.py",
    # H5b gate_judge_core split
    "gate_judge_core_names.py", "gate_judge_core_run.py", "gate_judge_core_hidden.py", "gate_judge_core_roots.py",
    "gate_judge_core_simple.py", "gate_judge_core_item.py",
    # H5b gate_judge_gh split
    "gate_judge_gh_names.py", "gate_judge_gh_api.py", "gate_judge_gh_rules.py", "gate_ghwrites.py",
    # H5b gate_judge_specs split
    "gate_judge_specs_names.py", "gate_judge_specs_runs.py", "gate_judge_specs_files.py", "gate_judge_specs_words.py", "gate_judge_specs_code.py",
    "gate_judge_specs_shell.py",
    "gate_script_words.py",
    # H5b gate_gitrefs split
    "gate_gitrefs_push.py",
    # H5b gate_judge_git split
    "gate_judge_git_names.py", "gate_judge_git_rules.py", "gate_judge_git_home.py", "gate_judge_git_push.py",
    # H5b gate_records split
    "gate_records_base.py", "gate_records_scan.py", "gate_records_where.py",
    "gate_records_carried.py", "gate_records_find.py", "gate_records_inside.py", "onboard_card.py", "onboard_card_seen.py", "onboard_changes.py",
    "records_place.py", "records_setup.py", "records_start.py",
    # the copy of the records in the loop's home: imported by the steps and the gate; no CLI
    "records_step.py", "records_witness.py", "records_witness_files.py", "records_witness_past.py",
    "records_witness_gone.py", "records_witness_store.py", "records_witness_said.py", "records_looked.py",
    # H5b gate_base split
    "gate_base_clock.py", "gate_base_consts.py", "gate_base_files.py", "gate_base_git.py",
    # H5b gate_confread split
    "gate_confread_keys.py", "gate_confread_lock.py", "gate_confread_read.py",
    # H5b gate_wrappers split
    "gate_wrappers_specs.py",
    # H5b gate_gitconfig split
    "gate_gitconfig_dynamic.py", "gate_gitconfig_flags.py", "gate_gitconfig_runtime.py", "gate_gitconfig_text.py",
    # H5 check_tests_locked split 2 (the git readers and the lock, record and verify_lock commands)
    "check_tests_locked_git.py", "check_tests_locked_history.py", "check_tests_locked_lock.py",
    "check_tests_locked_lockread.py", "check_tests_locked_reach.py", "check_tests_locked_verify.py",
    "check_tests_locked_content.py", "collect_run_summary_red.py", "red_record_reach.py",  # libraries, no CLI
    # H5 loop_gate split 2
    "loop_gate_hook.py",  # moved out of loop_gate.py: imported by it, no CLI
    "gate_once.py",  # a library of the gate, no CLI
    # H5b gate_layout2.py split
    "gate_layout2_base.py", "gate_layout2_state.py", "gate_layout2_specs.py",
    "gate_layout2_account.py", "gate_layout2_verify.py", "gate_layout2_home.py",
    "gate_heredoc_data.py", "person_step_script.py",
    # H5b gate_gitrepo split
    "gate_gitrepo_known.py", "gate_gitrepo_attacks.py", "gate_gitrepo_scripts.py", "gate_gitrepo_commits.py",
    "gate_gitrepo_paths.py", "gate_gitrepo_specs.py",
    # H5b gate_shell split
    "gate_shell_config.py", "gate_shell_env.py", "gate_shell_split.py", "gate_shell_words.py",
    # H5 gate_rules split
    "gate_rules_locks.py", "gate_rules_approval.py", "gate_rules_refs.py",
    # H5 preflight split 2
    "preflight_agent.py", "preflight_commands.py", "preflight_launch.py", "preflight_runner.py", "preflight_ci.py", "project_run_probe.py",
    # H5 loop_paths split: imported by loop_paths.py, no CLI
    "loop_paths_files.py", "loop_paths_gitargs.py", "loop_paths_kept.py", "loop_paths_notice.py", "loop_paths_layout.py", "loop_paths_records.py", "loop_paths_say.py", "loop_paths_snapfiles.py", "loop_paths_restore.py", "loop_paths_keep.py", "loop_migrate_check.py", "loop_paths_remotes.py", "loop_paths_lock.py",
    # F-EL-WINNATIVE: the snapshot's folder calls (descriptors, or Windows handles), imported by loop_paths.py
    "loop_paths_below.py", "loop_paths_win.py", "loop_paths_wincalls.py",
    # H5 check_backlog split
    "check_backlog_amend.py", "check_backlog_budget.py", "check_backlog_command.py", "check_backlog_links.py", "check_backlog_mock.py",
    "check_backlog_scope.py", "check_backlog_text.py",
    # H5 preflight split
    "preflight_base.py", "preflight_context.py", "preflight_files.py", "preflight_probe.py",
    "preflight_repo.py", "preflight_rules.py", "preflight_settings.py",
    "preflight_settings_calls.py","preflight_token.py", "process_start.py",
    # H5 check_tests_locked split
    "check_tests_locked_approved.py", "check_tests_locked_files.py",
    "check_tests_locked_parse.py", "check_tests_locked_project.py", "check_tests_locked_snapshot.py",
    "check_tests_locked_red.py",
    # H5 loop_gate split
    "loop_gate_names.py", "loop_gate_judge.py", "loop_gate_hookio.py", "loop_gate_push.py",  # moved out of loop_gate.py: imported by it, no CLI
    # H5 project_run split 1
    "project_run_base.py", "project_run_text.py", "project_run_usage.py", "project_run_session.py",
    "project_run_folder.py", "project_run_outside.py",  # FM-4f2: imported by project_run.py, no CLI
    "project_run_folder_help.py",  # FM-4j: the helpers moved out of project_run_folder.py, imported by it, no CLI
    "project_finish_folder.py",  # FM-4g2: imported by project_run.py, no CLI
    "project_run_stop.py", "project_run_recover.py", "project_run_amend.py", "project_run_record.py",
    # H5 project_step split
    "project_step_claim.py", "project_step_clone.py", "project_step_steps.py", "project_step_work.py",
    "folder_lock.py", "folder_lock_check.py",  # FM-4c: folder-mode tests-lock reads; imported by project_run.py, no CLI
    "project_close.py",  # SEC-1e: finish asks close_review for an open blocking row; imported by project_run.py
    "folder_context.py",  # H1 (FM-1b, FM-4a): a recorded folder stands where a git repo does; imported, not drawn
    "tip_box.py",  # imported by project_step.py (W2-04b): a green tip with the suite's box state; no CLI
    "verify_box_env.py",  # imported by verify_box.py (W2-30a): the env scrub and the --checkout guard; no CLI
    # R1 verify_record (this PR)
    "verify_record_base.py", "verify_record_ci.py", "verify_record_form.py", "verify_record_git.py",
    "verify_record_ran.py", "verify_record_stale.py", "verify_record_table.py",
    "dry_run_repeat_report.py",  # the report of dry_run.py repeat, imported by dry_run_repeat.py; not drawn
    "dry_run_home.py",  # where a dry run keeps its sandbox's loop home and the record that proves start made it; not drawn
    "dry_run_exec.py",  # dry_run.py's exec and drive commands, imported by dry_run.py; not drawn
    "dry_run_state.py",  # what a dry run keeps of itself and its report reads back, imported by dry_run.py; not drawn
    "close_witness.py",  # imported by close_review.py (SEC-1d): the note of a close review begun, in the loop home
    # W2-41 (#465)
    "verify_record_summaries.py",
    # R1 scrub_content (#475)
    "scrub_content_chars.py", "scrub_content_clock.py", "scrub_content_html.py", "scrub_content_links.py",
    "scrub_content_md.py", "scrub_content_inline.py",
    # R1 check_dependencies (#478)
    "check_dependencies_names.py", "check_dependencies_json.py", "check_dependencies_requirements.py",
    "check_dependencies_toml.py", "check_dependencies_files.py", "check_dependencies_manifests.py",
    # R1 select_checks (#479)
    "select_checks_read.py", "select_checks_diff.py", "select_checks_areas.py",
    # R1 project_trust (#480)
    "project_trust_anchor.py", "project_trust_lock.py", "project_trust_sweep.py",
    # R1 project_verify (#481)
    "project_verify_base.py", "project_verify_packages.py", "project_verify_sections.py", "project_verify_judged.py",
    "project_verify_branch.py", "project_verify_folder.py",  # FM-4g1: imported by project_verify.py, no CLI
    # R1 loop_features (#484)
    "loop_features_git.py", "loop_features_state.py", "loop_features_reserve.py",
    # R1 project_guard (#485)
    "project_guard_blocks.py",
    "loop_md.py", "loop_md_base.py", "loop_md_git.py", "loop_md_gitenv.py", "loop_md_text.py", "loop_unasked.py",
    "gate_lines.py", "gate_push.py", "gate_options.py", "gate_wrappers.py", "gate_address.py", "gate_trust.py", "gate_unread.py", "gate_unlinked.py", "gate_elsewhere.py", "gate_elsewhere_runs.py", "gate_bootstrap.py", "gate_reads.py", "gate_reads_uses.py",
    "gate_reads_inert.py", "gate_reads_forms.py", "gate_trust_home.py", "gate_values.py",
    "gate_values_line.py", "gate_values_run.py",
    "gate_hooks_lock.py", "gate_readings.py", "gate_folders.py", "gate_gitargs.py", "gate_config.py", "gate_commands.py", "gate_session.py", "loop_paths.py", "dry_run.py",
    "verify_sweep.py",
    "project_guard.py", "project_guard_run.py", "project_guard_text.py", "project_trust.py", "suite_clone.py", "suite_box.py",
    "hidden_text.py", "project_unpark.py", "person_step.py", "person_step_lock.py", "person_step_text.py", "process_ancestry.py", "process_ancestry_read.py", "process_ancestry_ns.py", "project_sync.py",  # read by project_verify, project_run, project_step and the gate; not drawn alone
    "project_status_rebuild.py", "project_run_floor.py", "project_step_retry.py", "project_step_stale.py",  # EL-STAT: read by project_run and project_step; not drawn
    "loop_features.py",  # TEMPORARY: removed by L2 P6/P7 once the figure draws it (specs-layout-2 P1 added the script)
    "loop_migrate.py",  # TEMPORARY: removed by L2 P6/P7 once the figure draws it (specs-layout-2 P8 added the script)
    "dry_run_agent.py",  # dry_run.py's agent-led mode; part of the dry run, which is not drawn
    "collect_run_summary_agent.py", "collect_run_summary_budget.py", "collect_run_summary_findings.py",
    "collect_run_summary_log.py", "collect_run_summary_progress.py", "collect_run_summary_record.py", "collect_run_summary_stubs.py",
    "collect_run_summary_review.py", "collect_run_summary_tool.py",  # collect_run_summary.py split: no CLI, not drawn
    "collect_run_summary_close.py", "collect_run_summary_gate.py", "collect_run_summary_spend.py",  # EL-REC: no CLI
    "collect_run_summary_ci.py", "collect_run_summary_reply.py", "collect_run_summary_lock.py",
    "collect_run_summary_plan.py", "run_log_background.py", "run_log_clients.py", "run_log_reply.py", "gate_pr_text.py", "run_log_refusals.py",  # RUN2-A: libraries of collect_run_summary and the hook
    "run_log_notice.py", "project_run_find.py", "collect_run_summary_usage.py",  # RUNLOG-FIX: libraries of the run-log hook and of project_run
    "dry_run_repeat.py",  # dry_run.py repeat: a person's repeated agent-led dry runs; part of the dry run, not drawn
    "import_spec_publish_files.py", "import_spec_publish_text.py", "import_spec_publish_write.py",  # import_spec_publish.py split (R1)
    "ignore_build_output.py",  # EL-G1: setup runs it once for a new repo; it checks nothing, so it is not drawn
    "run_trace.py",  # the retro skill runs it; it checks nothing, so it is not drawn
    "run_trace_text.py", "run_trace_labels.py", "run_trace_read.py", "run_trace_trace.py",  # its split modules
    "run_trace_agents.py", "run_trace_antigravity.py", "run_trace_codex.py", "run_trace_copilot.py", "run_trace_cursor.py",
    "run_trace_devin.py", "run_trace_opencode.py",  # its readers of other agents' sessions
    "run_in_checkout.py",  # it runs the verifier's commands in the checkout; it checks nothing, so it is not drawn
    "run_in_worktree.py",  # W2-30 Part 2b: runs the build's commands in its work checkout; checks nothing, not drawn
    "gate_project.py", "gate_project_config.py", "gate_project_gh.py", "gate_project_graphql.py",
    "gate_project_names.py", "gate_project_paths.py", "gate_project_push.py", "gate_project_read.py",
    "gate_project_state.py",  # the project branch rule's modules: read by the gate (wired in C4), no CLI; not drawn
    "gate_project_stored.py", "gate_project_wire.py", "gate_records.py", "gate_step_env.py", "gate_seen.py",  # the same
    "gate_last_net.py",  # the hook's timer: an answer before the client's time is up; no CLI
    "gate_trust_positional.py", "gate_names.py", "gate_trust_tar.py", "gate_trust_pathspec.py", "gate_option_words.py", "gate_sed.py", "gate_braces.py", "gate_judge_core_texts.py",  # split out of gate_trust.py and gate_judge_core.py: no CLI
    "gate_heredoc.py", "gate_launchers.py", "gate_pull.py",  # the heredoc reader, the launchers and the one pull: no CLI
    "gate_once.py", "gate_shell_quotes.py",  # one hook call's answers, and where a quote ends: libraries, no CLI
    "gate_awk_regex.py",  # where an awk regular expression ends: a library of the gate, no CLI
    "gate_shell_flat.py", "gate_program_writes.py",  # modules of the gate's readers: no CLI
    "gate_confread.py",  # the stage-end read-back of protected git settings (W2-06c): read by the gate, no CLI
    "gate_layout2.py",  # the gate's layout-2 and grant-folder rules: read by the gate, no CLI; not drawn
    "gate_snapshot.py",  # the gate's folder-mode stage-end check (SC-3g): run as loop_gate.py check snapshot; not drawn
    "gate_base.py", "gate_ghwords.py", "gate_shell.py", "gate_gitconfig.py", "gate_gitrepo.py", "gate_gitrefs.py",
    "gate_rules.py", "gate_rules_specs.py", "gate_hooks.py", "gate_hook_write.py", "gate_judge_core.py", "gate_judge_git.py", "gate_judge_specs.py",
    "gate_judge_gh.py", "gate_judge_l2.py",  # the modules loop_gate.py was split into (W3-54): read by it, no CLI
    "check_dependencies.py",  # imported by select_checks.py; part of the diff check, not drawn alone
    "check_tool_configs_git.py", "check_tool_configs_match.py", "check_tool_configs_meaning.py", "check_tool_configs_parts.py",  # modules of check_tool_configs.py (R1 split): no CLI
    "check_tool_configs.py",  # TEMPORARY: the fourth check of check_task.py (W3-05); drawn when the P6 redo names it
    "check_tool_configs_attributes.py", "loop_git_text.py",  # modules of check_tool_configs.py and loop_git.py: no CLI
    "agent_seal.py", "agent_identity.py",  # read by the Agent hook: no CLI
    "agent_seal_review.py", "agent_seal_findings.py",  # the reviewers' seals: read by the hook and checks, no CLI
    "agent_seal_ask.py",  # prints the Agent call whose APPROVE the lock counts; judges no change itself
    "pr_text_check.py",  # the commit rule's matcher, read by the gate alone
    "gate_ghleaks.py", "gate_outbound.py", "gate_installs.py", "gate_person_settings.py",  # what is sent out or installed: read by the gate, no CLI
    "keep_run_log.py",  # the ship skill runs it; it copies a projection of the run log and judges no change
    "plugin_skew.py",  # a person runs it on an installed plugin (against files.sha256); no stage runs it; judges no change
    "verify_box.py",  # TEMPORARY (W2-02): the verify box's launcher, not wired yet; W2-03 runs it from run_in_checkout
    "verify_box_cfg.py", "verify_box_ns.py", "verify_box_scan.py", "verify_box_sys.py",  # the modules verify_box.py was split into (R1): no CLI
    "folder_step.py", "person_step_lead.py",  # TYPED-2: the snapshot step's grant check and word order; imported, no CLI
    "loop_folder.py",  # TEMPORARY (SC-3c): library of the folder-mode hooks in four scripts; not drawn
    "folder_backend.py",  # TEMPORARY (SC-3a): standalone folder backend, wired by SC-3b to SC-3g; not drawn
    "verify_folder.py",  # TEMPORARY (SC-3e): library of verify_checkout.py, run_in_checkout.py and verify_record.py; not drawn
    "close_review.py",  # TEMPORARY (SEC-1c): the close review's stop; drawn when SEC-1d and SEC-1e wire it into ship and finish
    "ship_folder.py",  # TEMPORARY (SC-3f): library of keep_run_log.py's folder mode; not drawn
    # VERIFY-FIX: modules split out of verify_checkout.py, verify_folder.py and ship_folder.py (no CLI, imported by them)
    "verify_checkout_status.py", "verify_folder_scan.py", "ship_scrub.py",
    "verify_checkout_ignored.py", "verify_record_command.py", "verify_record_runners.py",  # libraries of the verify checkout and record; no command
    "project_folder.py",  # TEMPORARY (FM-4b): standalone, wired by FM-4f
    "approval_chain.py",  # library: approval chain readers of check_backlog.py and project_verify.py; not drawn
    "open_findings.py",  # library of the gate, the run summary and close_review.py: the reviewers' open rows; not drawn
)


class Figure(unittest.TestCase):
    """docs/assets/engineering-loop.json against the plugin."""

    def setUp(self):
        """Read the figure's text."""
        self.figure = load(ASSETS, "engineering-loop.json")
        self.stages = self.figure["stages"]

    def test_stages_are_the_five_stage_skills_in_order(self):
        self.assertEqual([stage["id"] for stage in self.stages], ["spec", "plan", "build", "verify", "ship"])
        for stage in self.stages:
            self.assertTrue(os.path.exists(os.path.join(PLUGIN, "skills", stage["id"], "SKILL.md")), stage["id"])

    def test_the_outer_loop_is_the_run_skill_and_every_stage_names_its_inner_loop(self):
        self.assertEqual(self.figure["outer"]["skill"], "/engineering-loop:run")
        self.assertTrue(os.path.exists(os.path.join(PLUGIN, "skills", "run", "SKILL.md")))
        self.assertEqual(self.figure["inner"]["skill"], "/engineering-loop:")
        for stage in self.stages:
            self.assertTrue(stage["loop"], stage["id"])

    def test_agents_are_exactly_the_agents_the_plugin_lists(self):
        drawn = {agent["file"] for stage in self.stages for group in stage["groups"] for agent in group["agents"]}
        drawn |= {agent["file"] for card in figures()[1] for agent in card.get("agents", [])}
        listed = {path[2:] for path in load(PLUGIN, ".claude-plugin", "plugin.json")["agents"]}
        self.assertEqual(drawn, listed - LEAN_AGENTS)

    def test_each_agent_is_labelled_with_its_own_name(self):
        agents = [agent for stage in self.stages for group in stage["groups"] for agent in group["agents"]]
        agents += [agent for card in figures()[1] for agent in card.get("agents", [])]
        for agent in agents:
            name = os.path.basename(agent["file"])[: -len(".md")].replace("-", " ")
            self.assertEqual(agent["label"], name)

    def test_checks_are_exactly_the_scripts_the_plugin_ships(self):
        drawn = {check["script"] for stage in self.stages for check in stage["checks"]}
        drawn |= {check["script"] for card in figures()[1] for check in card.get("checks", [])}
        shipped = {name for name in os.listdir(os.path.join(PLUGIN, "scripts"))
                   if name.endswith(".py") and name not in LIBRARIES}
        self.assertEqual(drawn, shipped)

    def test_only_the_gate_script_is_drawn_as_a_gate(self):
        checks = [check for stage in self.stages for check in stage["checks"]]
        checks += [check for card in figures()[1] for check in card.get("checks", [])]
        for check in checks:
            self.assertEqual(bool(check.get("gate")), check["script"] == "loop_gate.py", check["label"])

    def test_the_five_rules_are_named(self):
        self.assertEqual(len(self.figure["rules"]), 5)

    def test_both_readmes_show_the_image(self):
        self.assertTrue(os.path.exists(os.path.join(ASSETS, "engineering-loop.svg")))
        for readme, link in ((os.path.join(ROOT, "docs", "architecture.md"), "assets/engineering-loop.svg"),):
            with open(readme, encoding="utf-8") as handle:
                text = handle.read()
            self.assertTrue(f'src="{link}"' in text or f"]({link})" in text, link)
            self.assertTrue(os.path.exists(os.path.join(os.path.dirname(readme), link)))


class ProjectFigure(unittest.TestCase):
    """docs/assets/project-loop.json against the plugin, and both figures against each other."""

    def setUp(self):
        """Read the project figure's text."""
        self.figure = load(ASSETS, "project-loop.json")
        self.cards = self.figure["cards"]
        self.ids = [card["id"] for card in self.cards]

    def test_it_is_a_project_layout_with_unique_cards(self):
        self.assertEqual(self.figure["layout"], "project")
        self.assertEqual(len(self.ids), len(set(self.ids)))

    def test_every_arrow_and_the_band_join_cards_that_exist(self):
        for arrow in self.figure["arrows"]:
            self.assertIn(arrow["from"], self.ids)
            self.assertIn(arrow["to"], self.ids)
        self.assertIn(self.figure["band"]["from"], self.ids)
        self.assertIn(self.figure["band"]["to"], self.ids)
        self.assertIn(self.figure["intake_band"]["from"], self.ids)
        self.assertIn(self.figure["intake_band"]["to"], self.ids)

    def test_it_names_only_agent_files_and_scripts_that_exist(self):
        for card in self.cards:
            for agent in card.get("agents", []):
                self.assertTrue(os.path.exists(os.path.join(PLUGIN, agent["file"])), agent["file"])
            for check in card.get("checks", []):
                self.assertTrue(os.path.exists(os.path.join(PLUGIN, "scripts", check["script"])), check["script"])

    def test_it_names_the_idea_to_pr_skill_and_the_project_scripts(self):
        self.assertTrue(os.path.exists(os.path.join(PLUGIN, "skills", "idea-to-pr", "SKILL.md")))
        scripts = {check["script"] for card in self.cards for check in card.get("checks", [])}
        self.assertLessEqual({"check_backlog.py", "preflight.py", "project_step.py", "project_run.py",
                              "project_verify.py", "loop_gate.py"}, scripts)

    def test_the_lead_agent_calls_the_step_script_and_the_gate_stands_beside_it(self):
        lead = next(card for card in self.cards if card["id"] == "lead")
        self.assertEqual([check["script"] for check in lead["checks"]], ["project_step.py", "loop_gate.py"])
        for command in ("start", "run --item", "tip", "resume", "finish"):
            self.assertIn(command, lead["checks"][0]["label"])
        self.assertNotIn("driver", [card["id"] for card in self.cards])

    def test_each_item_is_one_run_step_from_its_checks_to_its_delivery(self):
        self.assertEqual(self.figure["band"]["skill"], "project_step.py run --item")
        self.assertEqual((self.figure["band"]["from"], self.figure["band"]["to"]), ("step", "delivery"))
        rows = {card["id"]: card["row"] for card in self.cards}
        self.assertLess(rows["step"], rows["item"])
        self.assertLess(rows["item"], rows["gate"])
        self.assertLess(rows["gate"], rows["delivery"])
        self.assertIn({"from": "delivery", "to": "lead"},
                      [{"from": arrow["from"], "to": arrow["to"]} for arrow in self.figure["arrows"]])

    def test_the_persons_steps_are_drawn(self):
        text = {card["id"]: card["line"] for card in self.cards}
        self.assertIn("Your first step", text["folder"])
        self.assertIn("Your second step", text["parked"])
        self.assertIn("Your last step", text["merge"])
        self.assertIn("steps are four", text["merge"])

    def test_the_single_run_figure_points_to_this_one_and_no_longer_draws_project_only_parts(self):
        single = load(ASSETS, "engineering-loop.json")
        self.assertIn("project-loop.svg", single["project_note"])
        drawn = {check["script"] for stage in single["stages"] for check in stage["checks"]}
        self.assertFalse(drawn & {"check_backlog.py", "preflight.py", "project_run.py", "project_verify.py"})
        self.assertNotIn("skills/idea-to-pr/agents/backlog-challenger-agent.md",
                         {agent["file"] for stage in single["stages"] for group in stage["groups"]
                          for agent in group["agents"]})

    def test_both_readmes_show_the_project_image_with_an_alt_text(self):
        self.assertTrue(os.path.exists(os.path.join(ASSETS, "project-loop.svg")))
        for readme, link in ((os.path.join(ROOT, "docs", "architecture.md"), "assets/project-loop.svg"),):
            with open(readme, encoding="utf-8") as handle:
                text = handle.read()
            found = (re.search(r'<img src="%s" alt="([^"]+)"' % re.escape(link), text)
                     or re.search(r'!\[([^\]]+)\]\(%s\)' % re.escape(link), text))
            self.assertTrue(found, link)
            self.assertGreater(len(found.group(1)), 200)
            self.assertTrue(os.path.exists(os.path.join(os.path.dirname(readme), link)))


if __name__ == "__main__":
    unittest.main()


class OverviewFigure(unittest.TestCase):
    """docs/assets/overview.json: the one picture of the root README."""

    def setUp(self):
        """Read the overview's text."""
        self.figure = load(ASSETS, "overview.json")
        self.ids = {box["id"] for box in self.figure["cards"]}

    def test_arrows_join_cards_that_exist_in_a_direction_the_renderer_draws(self):
        for arrow in self.figure["arrows"]:
            self.assertIn(arrow["from"], self.ids)
            self.assertIn(arrow["to"], self.ids)
            self.assertIn(arrow["dir"], ("down", "right", "both", "back"))
        for band in self.figure["bands"]:
            self.assertLessEqual({band["from"], band["to"]}, self.ids)

    def test_it_names_no_script_file_and_no_agent_file(self):
        for box in self.figure["cards"]:
            for chip in box.get("chips", []):
                self.assertNotIn(".py", chip["label"])
                self.assertIn(chip["kind"], ("gate", "script", "loop"))

    def test_each_stage_it_draws_is_a_stage_skill_and_each_loop_names_a_limit(self):
        names = {box["name"].split(",")[0].lower() for box in self.figure["cards"]}
        for stage in ("spec", "plan", "build", "verify"):
            self.assertIn(stage, names)
            self.assertTrue(os.path.exists(os.path.join(PLUGIN, "skills", stage, "SKILL.md")), stage)
        loops = [chip["label"] for box in self.figure["cards"] for chip in box.get("chips", []) if chip["kind"] == "loop"]
        self.assertEqual(len(loops), 5)
        for label in loops:
            self.assertRegex(label, r"at most")

    def test_the_lead_agent_and_the_run_step_are_drawn_each_with_its_actor(self):
        boxes = {box["id"]: box for box in self.figure["cards"]}
        self.assertEqual(boxes["lead"]["actor"], ["AGENT"])
        self.assertEqual(boxes["step"]["actor"], ["SCRIPT"])
        self.assertIn("project_step.py run", boxes["step"]["line"])
        self.assertNotIn("driver", boxes)
        joined = {(arrow["from"], arrow["to"]) for arrow in self.figure["arrows"]}
        self.assertLessEqual({("lead", "step"), ("step", "lead"), ("verify", "pbranch"), ("step", "spec")}, joined)
        delivery = next(arrow for arrow in self.figure["arrows"] if arrow["to"] == "pbranch")
        self.assertEqual(delivery["label"], "the run step delivers")

    def test_the_overview_page_shows_the_overview_then_the_guardrails(self):
        self.assertTrue(os.path.exists(os.path.join(ASSETS, "overview.svg")))
        with open(os.path.join(ROOT, "docs", "overview.md"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertEqual(re.findall(r'<img src="([^"]+)"', text), ["assets/overview.svg", "assets/guardrails.svg", "assets/skills-and-agents.svg"])


class GuardrailsFigure(unittest.TestCase):
    """docs/assets/guardrails.json: the figure of what the loop's guardrails protect."""

    def setUp(self):
        """Read the figure's text."""
        self.figure = load(ASSETS, "guardrails.json")
        self.ids = {box["id"] for box in self.figure["cards"]}

    def test_arrows_join_boxes_that_exist(self):
        for arrow in self.figure["arrows"]:
            self.assertIn(arrow["from"], self.ids)
            self.assertIn(arrow["to"], self.ids)

    def test_every_script_it_names_exists_and_every_chip_has_a_kind(self):
        text = json.dumps(self.figure)
        for name in re.findall(r"[a-z_]+\.py", text):
            self.assertTrue(os.path.exists(os.path.join(PLUGIN, "scripts", name)), name)
        for box in self.figure["cards"]:
            for chip in box.get("chips", []):
                self.assertIn(chip["kind"], ("gate", "script", "client"))

    def test_the_hook_matcher_it_describes_is_the_one_in_the_hooks_file(self):
        hooks = load(PLUGIN, "hooks", "claude-hooks.json")["hooks"]["PreToolUse"][0]["matcher"]
        hook_line = next(box["line"] for box in self.figure["cards"] if box["id"] == "hook")
        tools, mcp, writes = hooks.partition("|mcp__")  # the code host's write tools are one group, said in words
        for tool in tools.split("|"):
            self.assertIn(tool, hook_line)
        self.assertTrue(mcp and "merge_pull_request" in writes, hooks)
        self.assertIn("MCP code-host writes", hook_line)

    def test_the_run_step_and_the_persons_four_steps_are_drawn(self):
        names = {box["id"]: box["name"] for box in self.figure["cards"]}
        self.assertEqual([names[one][0] for one in ("approve", "unpark", "allow", "merge")], ["1", "2", "3", "4"])
        self.assertIn("project_step.py run", next(box["line"] for box in self.figure["cards"] if box["id"] == "driver"))
        gate = next(box for box in self.figure["cards"] if box["id"] == "gate")
        self.assertIn("the project branch moved by an agent's call", [chip["label"] for chip in gate["chips"]])
        for card in self.figure["cards"]:
            if card["id"] in ("p1", "p2", "p3", "p4", "p5", "p6"):  # what the gate guards, said on each
                self.assertIn(card["chips"][0]["label"], ("the gate guards it", "the gate guards them"), card["id"])

    def test_the_plugin_readme_shows_the_overview_and_the_guardrails(self):
        with open(os.path.join(PLUGIN, "README.md"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertEqual(re.findall(r'<img src="([^"]+)"', text),
                         ["../../docs/assets/overview.svg", "../../docs/assets/guardrails.svg"])

    def test_the_image_exists_and_three_places_show_it(self):
        self.assertTrue(os.path.exists(os.path.join(ASSETS, "guardrails.svg")))
        for parts in (("docs", "overview.md"), ("SECURITY.md",), ("docs", "architecture.md")):
            with open(os.path.join(ROOT, *parts), encoding="utf-8") as handle:
                self.assertIn("guardrails.svg", handle.read(), parts)


def words(lines):
    """Return the text of a banner's lines of spans, one string a line."""
    return ["".join(span["t"] for span in line) for line in lines]


def text_of(*parts):
    """Return the text of a repo file."""
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as handle:
        return handle.read()


def alt_of(name):
    """Return the alt text of the README picture with this png."""
    return re.search(rf'<img src="docs/assets/{name}\.svg" width="100%" alt="([^"]+)"', text_of("README.md")).group(1)


SMALL_STEPS = [
    ("You ask", "In your own words. No brief to approve.", True),
    ("It builds and checks", "Old tests, new tests, files and secrets.", False),
    ("You merge", "One pull request. The merge is yours.", True),
]
BIGGER_STEPS = [
    ("You answer", "Setup, then questions about your idea.", True),
    ("Agents plan it", "Every item, in order. Then a second check.", False),
    ("You approve", "The whole plan, before the building starts.", True),
    ("Agents build it", "Item by item. Scripts check each one.", False),
    ("You merge", "One pull request for the whole idea.", True),
]
ALSO_WAITS = "It also waits for you when the run stops, and before a new project's first push."
FOUR_STEPS =("Your steps are four: approve the plan, lift a park (let a stopped item go on), Allow a new project's "
              "first push, open and merge the pull request.")


class CoverFigure(unittest.TestCase):
    """docs/assets/hero.json: the cover at the very top of the root README."""

    def setUp(self):
        """Read the cover's text."""
        self.figure = load(ASSETS, "hero.json")

    def test_the_headline_is_two_lines_with_the_second_in_gold(self):
        self.assertEqual(words(self.figure["headline"]), ["Agents build it.", "You merge it."])
        accents = [span["t"] for line in self.figure["headline"] for span in line if span.get("accent")]
        self.assertEqual(accents, ["You merge it."])
        said = " ".join(words(self.figure["headline"]))
        self.assertIn(f'The README\'s cover says "{said}"', text_of("docs", "decisions.md"))
        self.assertIn('"From idea to one governed pull request" stays the line for bigger work', text_of("docs", "decisions.md"))

    def test_its_words_are_these_and_gold_is_the_persons(self):
        figure, card = self.figure, self.figure["card"]
        self.assertEqual((figure["name"], figure["eyebrow"]), ("Open Coder Engineering Loop", "A plugin for coding agents"))
        self.assertEqual(figure["description"], ["Ask for a change. It is built without stopping.",
                                                 "A program checks it, then one pull request."])
        self.assertEqual([(label["t"], label.get("you", False)) for label in figure["labels"]],
                         [("You ask", True), ("Old tests run", False), ("Proof shown", False), ("You merge", True)])
        self.assertEqual((card["tag"], card["title"]), ("One small task", "Join words with hyphens"))
        self.assertEqual((card["approve"]["label"], " ".join(card["approve"]["lines"])),
                         ("YOU ASK", "For the change, in your own words."))
        self.assertEqual((card["get"]["label"], " ".join(card["get"]["lines"])),
                         ("YOU GET", "One pull request that says what is proven."))
        self.assertEqual((card["start"], card["command"]), ("Start with", "/engineering-loop:run"))

    def test_the_root_readme_shows_it_first_with_an_alt_text_that_says_every_word(self):
        figure, card = self.figure, self.figure["card"]
        for name in ("hero.svg", "hero-narrow.svg"):
            self.assertTrue(os.path.exists(os.path.join(ASSETS, name)), name)
        alt = alt_of("hero").lower()
        shown = [figure["name"], figure["eyebrow"], *words(figure["headline"]), *figure["description"],
                 *[label["t"] for label in figure["labels"]], card["tag"], card["title"], card["start"], card["command"]]
        shown += [f'{card[key]["label"]}: {" ".join(card[key]["lines"])}' for key in ("approve", "get")]
        for text in shown:
            self.assertIn(text.lower(), alt)


class StepFigures(unittest.TestCase):
    """docs/assets/small-task.json and bigger-work.json: the two step pictures, each wide and narrow."""

    def check(self, name, steps, eyebrow, headline):
        """Pin one picture's words, its wide form and its alt text."""
        figure, wide = load(ASSETS, name + ".json"), load(ASSETS, name + "-wide.json")
        self.assertEqual([(s["name"], " ".join(s["lines"]), s.get("you", False)) for s in figure["steps"]], steps)
        for step in figure["steps"]:
            self.assertEqual(step.get("you", False), step["name"].startswith("You "), step["name"])
            self.assertLessEqual(len(step["lines"]), 2, step["name"])
        self.assertEqual((figure["eyebrow"], " ".join(words(figure["headline"]))), (eyebrow, headline))
        self.assertEqual(wide["words"], name)
        self.assertFalse({"steps", "headline", "eyebrow", "footer"} & set(wide), "the wide form has no words of its own")
        for image in (name + ".svg", name + "-wide.svg"):
            self.assertTrue(os.path.exists(os.path.join(ASSETS, image)), image)
        alt = alt_of(name + "-wide")
        self.assertIn(f"{eyebrow}. {headline}", alt)
        for at, (title, line, you) in enumerate(steps, 1):
            self.assertIn(f'{at}, {"You" if you else "Agents"}: {title}. {line}', alt)
        return figure, alt

    def test_one_small_task_is_the_three_steps_of_the_list_under_it_with_every_fact(self):
        self.check("small-task", SMALL_STEPS, "What happens", "One small task. Three steps.")
        listed = text_of("README.md").split("## What happens")[1].split("\n## ")[0]
        self.assertEqual(re.findall(r"^(\d)\. \*\*(.+?)\.\*\*", listed, re.M),
                         [("1", "You ask"), ("2", "It builds and checks"), ("3", "You merge")])
        for fact in ("who will build", "No brief to approve", "as they stood before the change",
                     "fail without the change and pass with it", "done, shown by", "not shown", "not done",
                     "`loop/<name>` branch", "the loop watches CI"):
            self.assertIn(fact, listed)

    def test_bigger_work_is_five_steps_and_its_alt_names_the_persons_four(self):
        figure, alt = self.check("bigger-work", BIGGER_STEPS, "Bigger work", "One idea. One plan. One pull request.")
        self.assertEqual(figure["footer"], ALSO_WAITS)
        for said in ("You also open it.", ALSO_WAITS, FOUR_STEPS):
            self.assertIn(said, alt)

    def test_the_mould_loads_nothing_from_outside(self):
        code = text_of("docs", "assets", "mould.mjs")
        self.assertNotIn("http://", code.replace("http://www.w3.org/2000/svg", ""))
        for banned in ("https://", "<link", "<image", "@import"):
            self.assertNotIn(banned, code)
        for name in ("hero", "small-task", "bigger-work"):
            self.assertNotRegex(json.dumps(load(ASSETS, name + ".json")), r"https?://", name)


def luminance(colour):
    """Return the relative luminance of a #RRGGBB colour (WCAG 2)."""
    parts = [int(colour[at:at + 2], 16) / 255 for at in (1, 3, 5)]
    red, green, blue = [part / 12.92 if part <= 0.04045 else ((part + 0.055) / 1.055) ** 2.4 for part in parts]
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(text, fill):
    """Return the contrast ratio of a text colour on a fill (WCAG 2)."""
    high, low = sorted((luminance(text), luminance(fill)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def text_pairs(palette):
    """Return (text, fill, what) for every text colour the renderer draws on every fill."""
    pairs = [(palette[text], fill, f"{text} on fill {name}") for name, fill in palette["fill"].items()
             for text in ("ink", "soft")]
    mould = palette["mould"]
    pairs += [(mould[text], palette[fill], f"{text} on {fill}") for fill in ("card_specs", "card_production")
              for text in ("title", "text", "quiet")]
    pairs += [(palette["gate_ink"], palette["gate_fill"], "a refusal on a card")]
    pairs += [(palette["on_accent"], palette[fill], f"icon glyph on {fill}")
              for fill in ("agent_sign", "explore_sign")]
    pairs += [(palette[text], palette["sky"][foot], f"{text} on the sky's {foot}")
              for foot in ("top", "middle") for text in ("agent_sign", "gate_sign", "flow", "soft", "accent")]
    pairs +=[(mould[text], mould[fill], f"{text} on {fill}") for text, fill in (
        ("title", "card"), ("text", "card"), ("quiet", "card"), ("quiet", "quiet_fill"), ("title", "quiet_fill"),
        ("you_ink", "you_fill"), ("get_ink", "get_fill"), ("title", "get_fill"), ("code_ink", "quiet_fill"))]
    pairs += [(palette["accent"], mould["tag_you"], "gold on a person's label"), (palette["soft"], mould["tag"], "soft on a label"),
              (mould["lede"], palette["sky"]["middle"], "the cover's sentence on the sky"),
              (mould["lede"], palette["sky"]["low"], "the cover's sentence on the sky's foot")]
    pairs += [(palette[text], palette["paper"], f"{text} on paper")
              for text in ("ink", "soft", "muted", "accent", "highlight", "warm")]
    pairs += [(palette[text], palette["deep"], f"{text} on a chip") for text in ("ink", "muted", "accent", "soft", "warm")]
    pairs += [(palette[text], palette["raised"], f"{text} on the banner's lightest corner")
              for text in ("ink", "soft", "muted", "highlight")]
    pairs += [(palette["soft"], palette["band"], "soft on a band")]
    pairs += [(palette["on_accent"], palette[fill], f"icon glyph on {fill}") for fill in ("accent", "ok", "unsure")]
    return pairs


class Palette(unittest.TestCase):
    """docs/assets/palette.json: the one palette of every figure, and the contrast of its text."""

    def setUp(self):
        """Read the palette."""
        self.palette = load(ASSETS, "palette.json")

    def test_it_is_the_horizon_palette(self):
        horizon = {"paper": "#0B1220", "deep": "#0B1220", "raised": "#1D2944", "panel": "#141E33", "line": "#2C3A57",
                   "ink": "#FFFFFF", "soft": "#D0DCF2", "muted": "#B3C0DA", "accent": "#FFDF99", "accent2": "#8A7440",
                   "highlight": "#FFDF99", "ok": "#9FE3C4", "warm": "#F1CF9B", "unsure": "#C9C5FF", "on_accent": "#0B1220"}
        self.assertEqual({name: self.palette[name] for name in horizon}, horizon)

    def test_every_text_colour_reads_on_every_fill_it_is_drawn_on(self):
        for text, fill, what in text_pairs(self.palette):
            self.assertGreaterEqual(contrast(text, fill), 4.5, what)

    def test_the_banners_words_read_on_its_night_sky(self):
        sky = dict(self.palette["sky"], gold=self.palette["accent"])
        for name in ("top", "middle", "node"):
            for text, what in ((self.palette["ink"], "ink"), (self.palette["soft"], "soft"), (sky["gold"], "gold"), (sky["star"], "star")):
                self.assertGreaterEqual(contrast(text, sky[name]), 4.5, f"{what} on the sky's {name}")
        self.assertGreaterEqual(contrast(sky["mark_ink"], sky["mark"]), 4.5, "the words on the mark")

    def test_the_renderer_has_no_colour_of_its_own(self):
        for module in ("engineering-loop.mjs", "mould.mjs"):
            code = text_of("docs", "assets", module)
            self.assertEqual(re.findall(r"#[0-9A-Fa-f]{6}\b|#[0-9A-Fa-f]{3}\b|rgba?\(", code), [], module)
        for name in ("overview", "project-loop", "guardrails", "engineering-loop", "hero", "small-task", "bigger-work"):
            self.assertEqual(re.findall(r"#[0-9A-Fa-f]{6}\b", json.dumps(load(ASSETS, name + ".json"))), [], name)

    def test_the_renderer_refuses_a_line_outside_its_box_and_boxes_that_lie_on_each_other(self):
        with open(os.path.join(ASSETS, "engineering-loop.mjs"), encoding="utf-8") as handle:
            code = handle.read()
        self.assertIn("await page.evaluate(FITS)", code)
        self.assertIn("outside its box: ", code)
        self.assertIn("overlap: ", code)
        mould = text_of("docs", "assets", "mould.mjs")
        for refusal in ("text wider than its box: ", "text outside the picture: ", "no width given: ",
                        "a card reaches the sunrise: ", "text reaches the sunrise: "):
            self.assertIn(refusal, mould)
        self.assertIn("DRAW: CHECK", mould)
        self.assertIn("await page.evaluate(DRAW)", code)

    def test_every_fill_a_figure_names_is_in_the_palette(self):
        named = {card["fill"] for card in load(ASSETS, "project-loop.json")["cards"]}
        for name in ("overview", "guardrails"):
            named |= {card["fill"] for card in load(ASSETS, name + ".json")["cards"]}
        named |= {stage["id"] for stage in load(ASSETS, "engineering-loop.json")["stages"]} | {"you", "orchestrator"}
        self.assertLessEqual(named, set(self.palette["fill"]))

    def test_gold_is_the_persons_and_nothing_else_is_drawn_in_it(self):
        golds = {self.palette[name] for name in ("accent", "highlight", "warm")}
        others = ("agent_sign", "explore_sign", "gate_sign", "flow", "arrow", "agent_ink", "script_ink", "gate_ink",
                  "ok", "unsure")
        for name in others:
            self.assertNotIn(self.palette[name], golds, name)
        for group in load(ASSETS, "skills-and-agents.json")["groups"].values():
            self.assertNotIn(self.palette[group], golds, group)
        code = text_of("docs", "assets", "engineering-loop.mjs")
        self.assertIn(".ico.human{--c:${C.accent}}", code)
        self.assertIn(".ico.agent{--c:${C.agent_sign}}", code)
        for name in ("overview", "guardrails"):
            for box in load(ASSETS, name + ".json")["cards"]:
                if box.get("actor") == ["HUMAN"]:
                    self.assertIn(box["fill"], ("human", "you"), box["id"])


def drawings():
    """Return {picture: the files it is drawn from} for every picture the renderer records in hashes.json."""
    found = {}
    for entry in sorted(os.listdir(ASSETS)):
        if not entry.endswith(".json") or entry in ("hashes.json", "palette.json", "skills-and-agents.hash.json"):
            continue
        figure, name = load(ASSETS, entry), entry[:-len(".json")]
        if figure.get("layout") == "catalog":
            continue
        words = [figure["words"] + ".json"] if figure.get("words") else []
        found[name] = [entry, *words, "engineering-loop.mjs", "mould.mjs", "to-svg.mjs", "palette.json"]
    return found


README_PICTURES = ("hero", "hero-narrow", "small-task", "small-task-wide", "bigger-work", "bigger-work-wide")
BOARDS = ("overview", "guardrails", "project-loop", "project-loop-item", "project-loop-finish", "engineering-loop",
          "skills-and-agents")


class SharpPictures(unittest.TestCase):
    """Every picture is an SVG with real text, shown in GitHub's column without being shrunk into a blur."""

    def test_each_is_real_text_and_loads_nothing(self):
        self.assertEqual(sorted(entry for entry in os.listdir(ASSETS) if entry.endswith((".svg", ".png", ".gif"))),
                         sorted(name + ".svg" for name in README_PICTURES + BOARDS))
        for name in README_PICTURES + BOARDS:
            code = text_of("docs", "assets", name + ".svg")
            ElementTree.fromstring(code)
            self.assertIn("<text ", code, name)
            for banned in ("foreignObject", "<image", "@import", "@font-face", "href=", "data-w", "https://"):
                self.assertNotIn(banned, code, name)
            self.assertNotIn("http://", code.replace("http://www.w3.org/2000/svg", ""), name)

    def test_at_838_px_and_at_390_no_word_is_under_its_least_size(self):
        """A README picture: 17 px for reading and 14 for a label; a board: 15 and 13."""
        for name in README_PICTURES + BOARDS:
            drawing = ElementTree.fromstring(text_of("docs", "assets", name + ".svg"))
            width = float(drawing.get("width"))
            self.assertIn(width, (838, 358) if name in README_PICTURES else (838,), name)
            shown = min(838, width) / width
            words = [element for element in drawing.iter() if element.tag.endswith("}text")]
            self.assertTrue(words, name)
            for element in words:
                label = element.get("class") == "label"
                least = (14 if label else 17) if name in README_PICTURES else (13 if label else 15)
                self.assertGreaterEqual(float(element.get("font-size")) * shown, least, (name, "".join(element.itertext())))

    def test_every_box_and_word_stands_on_a_whole_pixel(self):
        def placed(element):  # an icon's own drawing inside the picture has its own units
            for child in element:
                if not child.tag.endswith("}svg"):
                    yield child
                    yield from placed(child)

        for name in README_PICTURES + BOARDS:
            for element in placed(ElementTree.fromstring(text_of("docs", "assets", name + ".svg"))):
                if element.tag.endswith(("}text", "}rect")):
                    for said in ("x", "y", "width", "height", "font-size"):
                        self.assertRegex(element.get(said, "0"), r"^-?\d+$", (name, said))

    def test_a_wide_cards_own_line_breaks_say_the_same_words(self):
        for step in load(ASSETS, "small-task.json")["steps"]:
            self.assertEqual(" ".join(step.get("wide", step["lines"])), " ".join(step["lines"]), step["name"])

    def test_no_star_stands_beside_a_letter(self):
        mould = text_of("docs", "assets", "mould.mjs")
        for said in ("const CLEARANCE = 6;", "a star beside a letter", "${STARFREE};"):
            self.assertIn(said, mould)

    def test_the_renderer_refuses_small_text_and_a_box_with_less_than_6_percent_spare(self):
        mould = text_of("docs", "assets", "mould.mjs")
        self.assertIn("t.classList.contains('label') ? 14 : 17", mould)
        self.assertIn("off the pixel grid: ", mould)
        self.assertIn("wide > 0.94 * t.dataset.w", mould)


class Drawings(unittest.TestCase):
    """Every picture in docs/assets is the drawing of the json beside it, small enough and in the mould's look."""

    def test_a_picture_belongs_to_its_words_and_to_the_renderer(self):
        record = load(ASSETS, "hashes.json")
        self.assertEqual(sorted(record), sorted(drawings()))
        for name, sources in drawings().items():
            redraw = f"run node docs/assets/engineering-loop.mjs {name}"
            said = "\0".join(text_of("docs", "assets", source) for source in sources)
            self.assertEqual(record[name]["source"], hashlib.sha256(said.encode("utf-8")).hexdigest(),
                             f"{name} was not drawn from these words or this renderer: {redraw}")
            # text: a checkout may write its line ends another way
            drawn = text_of("docs", "assets", name + ".svg").encode("utf-8")
            self.assertEqual(record[name]["picture"], hashlib.sha256(drawn).hexdigest(), redraw)

    def test_no_picture_is_left_without_words_and_none_is_over_100_kb(self):
        pictures = sorted(entry for entry in os.listdir(ASSETS) if entry.endswith((".png", ".svg")))
        self.assertEqual(pictures, sorted(name + ".svg" for name in [*drawings(), "skills-and-agents"]))
        for name in pictures:
            self.assertLess(os.path.getsize(os.path.join(ASSETS, name)), 100_000, name)

    def test_every_board_has_the_moulds_heading_with_its_last_part_in_gold(self):
        figures = [load(ASSETS, name + ".json") for name in ("overview", "guardrails", "engineering-loop",
                                                             "skills-and-agents")]
        figures += [load(ASSETS, name + ".json")["part"] for name in PARTS]
        for figure in figures:
            self.assertTrue(figure["eyebrow"])
            self.assertEqual([span.get("accent", False) for span in figure["headline"]][-1], True, figure["eyebrow"])
        self.assertEqual(load(ASSETS, "overview.json")["eyebrow"], "Bigger work, in detail")

    def test_the_renderer_loads_nothing_from_outside_and_refuses_small_text_and_covered_arrows(self):
        code = text_of("docs", "assets", "engineering-loop.mjs")
        for banned in ("https://", "<link", "@import", "Instrument", "JetBrains"):
            self.assertNotIn(banned, code)
        self.assertIn("const COLUMN = 838, LEAST = 15, LEAST_LABEL = 13;", code)
        for refusal in ("text under ' + least + ' px at 838: ", "headline too wide: ", "label on something: ",
                        "tag on something: ", "arrow head under: ", "on a dashed line: "):
            self.assertIn(refusal, code)
        for run in ("await page.evaluate(SHADES)", "await page.evaluate(CLEAR)", "await page.evaluate(TO_SVG)",
                    "await page.evaluate(STARFREE)"):
            self.assertIn(run, code)
        self.assertNotIn("foreignObject", text_of("docs", "assets", "to-svg.mjs").split("export const", 1)[1])


PARTS = ("project-loop", "project-loop-item", "project-loop-finish")


class ProjectParts(unittest.TestCase):
    """The project figure is drawn in three parts, and no card and no arrow's words are lost between them."""

    def test_the_parts_show_every_card_once(self):
        shown = [card for name in PARTS for card in load(ASSETS, name + ".json")["part"]["cards"]]
        self.assertEqual(sorted(shown), sorted(card["id"] for card in load(ASSETS, "project-loop.json")["cards"]))

    def test_an_arrow_between_two_parts_is_said_under_the_part_it_leaves(self):
        parts = [load(ASSETS, name + ".json")["part"] for name in PARTS]
        cut = []
        for arrow in load(ASSETS, "project-loop.json")["arrows"]:
            if not any({arrow["from"], arrow["to"]} <= set(part["cards"]) for part in parts):
                leaves = next(part for part in parts if arrow["from"] in part["cards"])
                self.assertIn(arrow["label"], leaves["footer"])
                cut.append(arrow["label"])
        self.assertEqual(cut, ["approval verified, then", "no item left"])

    def test_the_architecture_page_shows_each_part_under_its_own_heading_with_an_alt_text(self):
        text = text_of("docs", "architecture.md")
        section = text.split("## The whole flow in detail")[1].split("\n## ")[0]
        found = re.findall(r"^### .+\n\n!\[([^\]]+)\]\(assets/([\w-]+)\.svg\)$", section, re.M)
        self.assertEqual([name for _, name in found], list(PARTS))
        for alt, name in found:
            self.assertGreater(len(alt), 200, name)
