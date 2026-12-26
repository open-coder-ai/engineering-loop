"""Tests that what the skills and agent files tell the orchestrator agent to run or start exists and accepts it."""
import functools
import glob
import importlib
import json
import os
import re
import subprocess
import sys
import unittest
import helpers  # noqa: F401  (sets the suite's own HOME and git config)
from helpers import skill_text

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN = os.path.join(ROOT, "plugins", "engineering-loop")
SCRIPTS = os.path.join(PLUGIN, "scripts")
SKILLS = os.path.join(PLUGIN, "skills")
HELPERS = {
    # the lean path: run by lean_step.py and the lines its steps print, or imported; no skill names them yet
    "gate_judge_lean.py", "gate_lean_taken.py", "gate_lean_text.py", "gate_mcp_lean.py", "gate_rules_lean.py", "gate_rules_lean_carried.py",
    "open_findings.py",  # imported by the gate, the run summary and close_review.py; no command of its own
    "lean_beside.py",
    "lean_builder.py", "lean_client.py", "lean_check.py", "lean_check_stop.py",
    "lean_drop.py", "lean_end.py", "lean_end_claims.py", "lean_end_facts.py",
    "lean_end_shown.py", "lean_facts_alone.py", "lean_facts_cut.py", "lean_facts_titles.py", "lean_facts_whole.py",
    "lean_end_git.py", "lean_end_held.py", "lean_end_read.py",
    "lean_end_say.py", "lean_end_title.py", "lean_end_who.py", "lean_facts.py",
    "lean_modules.py", "lean_facts_hollow.py", "lean_facts_named.py", "lean_facts_near.py",
    "lean_facts_new.py", "lean_facts_old.py", "lean_facts_origin.py", "lean_new_packages.py", "lean_new_readers.py",
    "lean_facts_lacks.py",
    "lean_facts_own.py", "lean_facts_points.py", "lean_facts_red.py", "lean_facts_report.py", "lean_facts_run.py",
    "lean_facts_scan.py", "lean_facts_sheet.py", "lean_facts_shims.py", "lean_facts_tree.py", "lean_asked.py", "lean_facts_reach.py", "lean_facts_same.py", "lean_facts_tests.py", "lean_facts_tests_lines.py", "lean_facts_weak.py", "lean_kept.py",
    "lean_kinds.py",
    "lean_limits.py", "lean_lost.py", "lean_lost_place.py", "lean_told.py", "lean_said.py", "lean_moved.py", "lean_named.py", "lean_next.py", "lean_next_points.py", "lean_open.py",
    "lean_facts_broken.py", "lean_facts_collected.py", "lean_facts_printed.py", "lean_facts_runners.py",
    "lean_place.py", "lean_points.py", "lean_points_text.py",
    "gate_records_carried.py", "gate_records_find.py", "gate_records_inside.py", "onboard_card.py", "onboard_card_seen.py", "onboard_changes.py",
    "records_place.py", "records_setup.py", "records_start.py",
    "records_step.py", "records_witness.py", "records_witness_files.py", "records_witness_past.py",
    "records_witness_gone.py", "records_witness_said.py", "records_looked.py",
    "records_witness_store.py",  # the copy of the records in the loop's home: imported by the steps and the gate
    "lean_reader.py", "lean_reader_inputs.py", "lean_rule_files.py",
    "lean_reader_reply.py", "lean_runs.py", "lean_setup.py",
    "lean_ship.py", "lean_ship_said.py", "lean_show.py", "lean_step.py", "lean_tests.py", "lean_wish.py",
    # RULES-FINDER: no hook or skill runs project_rules.py yet; the others are imported by it
    "project_rules.py", "project_rules_git.py", "project_rules_match.py", "project_rules_md.py",
    # RULES-ACT: the hook for those rules; its entry in hooks/ is not made yet, and the hook imports the rest
    "project_rules_hook.py", "project_rules_state.py", "project_rules_act.py", "project_rules_act_git.py",
    "project_rules_act_push.py", "project_rules_act_commit.py", "project_rules_act_deps.py",
    # the findings line shapes, imported by collect_run_summary_findings.py, never run on their own
    "collect_run_summary_shapes.py",
    "gate_fed.py",  # the texts a shell is given on stdin: imported by the gate, never run on its own
    "gate_has_project.py",  # C1: asks whether a repo has a project and loads the add-on; no CLI
    "lean_modules.py",  # the submodules of a small run: imported by the small run's steps, never run on its own
    "gate_last_net.py",  # the hook's time: imported by loop_gate_hook.py, never run on its own
    "gate_plain_folder.py",  # C1: the answers outside git where no folder mode was recorded
    # F-EL-ONBOARD: the steps and the undo stack of onboard.py; imported by it, never run on their own
    "onboard_make.py", "onboard_undo.py", "onboard_remote.py", "loop_paths_gh.py", "onboard_doctor.py",
    "onboard_project.py", "onboard_fix.py", "onboard_resume.py", "onboard_status.py", "preflight_remotes.py",
    "onboard_detect.py", "onboard_first.py",
    "onboard_short.py",  # the short setup; imported by onboard.py, no CLI
    "onboard_suites.py",  # a project's test suites; imported by the setup and the facts, no CLI
    "onboard_rules.py", "agent_seal.py", "agent_identity.py", "agent_seal_review.py", "agent_seal_findings.py",
    # F-EL-SKILLS: the --log file of run_in_checkout.py and run_in_worktree.py; imported, never run
    "command_log.py",
    # the scratch copy of run_in_checkout.py and the fix tasks of check_size.py; imported, never run
    "run_in_scratch.py", "check_fix_tasks.py",
    # L4: the quick path's checks, reached through check_coverage.py --quick and check_size.py --quick; imported
    "check_coverage_quick.py", "check_size_quick.py",
    # EL-MOD: the person's model answers, parsed and refused when missing; imported by project_run.py and dry_run.py
    "model_choice.py", "project_run_launch.py",
    "collect_run_summary_render.py",  # L3: the rendered rows of run-summary.md and progress.md; imported, no CLI
    "collect_run_summary_rows.py",  # F-EL-RUNLOG: the counted rows of run-summary.md; imported by collect_run_summary_tool.py
    "project_run_stall.py",  # EL-WATCH: the stall retry of project_run.py; imported by it, no CLI
    "project_run_failure.py",  # RUN4-START: the failed-check text of project_run.py; imported by it, no CLI
    "project_net.py",  # LEAD-FIX-2: brief network failures and their count; imported by project_run.py, no CLI
    "project_guard_merge.py",  # LEAD-FIX-2: a merge's scans and what they keep; imported by project_guard_run.py, no CLI
    # EL-ENV: preflight's runner probe and CI reading; imported by preflight_commands.py, preflight_repo.py, no CLI
    "preflight_runner.py", "preflight_ci.py", "project_run_probe.py",
    # EL-TOOLCHAIN: the venv table and its provisioning; imported by preflight_commands.py and project_run.py, no CLI
    "toolchain.py", "toolchain_venv.py", "preflight_toolchain.py",
    "preflight_commands_new.py",  # CHECK6-NEW-TESTS: a test folder a feature makes is not run; imported by preflight_commands.py
    "preflight_commands_why.py",  # CHECK6-CAUSE: the cause and output tail of a failed check-6 command; imported by preflight_commands.py, no CLI
    # EL-X2: reads another agent's hook input as Claude Code's; imported by gate_rules.py, no CLI
    "gate_agents.py",
    "project_run_merge.py", "project_run_transcripts.py",  # F-EL-STATE2: the driver's clean merge and its output files; imported by project_run.py, no CLI
    "gate_graphql_read.py",  # EL-GATE-GH: reads a GraphQL document's mutations for the gh rules; imported, no CLI
    # EL-GATE-HOOKS: the unlinked-repo and PowerShell path checks of the pre-tool hook; imported by loop_gate_hook.py
    "gate_unlinked.py", "gate_elsewhere.py", "gate_elsewhere_runs.py",
    "gate_bootstrap.py",
    # EL-MERGE: fetches origin and names the remote ref for loop_gate.py check --branch; imported by it, no CLI
    "gate_named_branch.py",
    # FM-4d: the specs store in folder mode; imported by project_run.py, project_verify_base.py and others, no CLI
    "folder_specs.py", "folder_specs_verify.py", "project_run_job.py",
    # a runner for other scripts, no command line of its own
    "loop_run_ended.py",
    # EL-STAT: imported by project_run.py and project_step.py, no skill runs them
    "project_status_rebuild.py", "project_run_floor.py", "project_step_retry.py", "project_step_stale.py",
    # H5b gate_judge_core split
    "gate_judge_core_names.py", "gate_judge_core_run.py", "gate_judge_core_hidden.py", "gate_judge_core_roots.py",
    "gate_judge_core_simple.py", "gate_judge_core_item.py",
    # H5b gate_judge_gh split
    "gate_judge_gh_names.py", "gate_judge_gh_api.py", "gate_judge_gh_rules.py", "gate_ghwrites.py",
    "gate_ghleaks.py", "gate_outbound.py", "gate_installs.py", "gate_person_settings.py",  # what is sent out or installed: no CLI
    # H5b gate_judge_specs split
    "gate_judge_specs_names.py", "gate_judge_specs_runs.py", "gate_judge_specs_files.py", "gate_judge_specs_words.py", "gate_judge_specs_code.py",
    "gate_judge_specs_shell.py",
    # H5b gate_gitrefs split
    "gate_gitrefs_push.py",
    # H5b gate_judge_git split
    "gate_judge_git_names.py", "gate_judge_git_rules.py", "gate_judge_git_home.py", "gate_judge_git_push.py",
    # H5b gate_records split
    "gate_records_base.py", "gate_records_scan.py", "gate_records_where.py",
    # H5b gate_base split
    "gate_base_clock.py", "gate_base_consts.py", "gate_base_files.py", "gate_base_git.py",
    # H5b gate_confread split
    "gate_confread_keys.py", "gate_confread_lock.py", "gate_confread_read.py",
    # RUN3-GATE: program text of sed/awk/grep, the plugin-script variable rule, carried_findings; imported by the gate, no CLI
    "gate_programtext.py", "gate_trust_scripts.py", "gate_trust_names.py", "gate_trust_develop.py", "gate_layout2_carried.py",
    # EL-LIVE-4: a script's $1 read as the words written for it; imported by the gate, no CLI
    "gate_script_words.py",
    # H5b gate_wrappers split
    "gate_wrappers_specs.py",
    # H5b gate_gitconfig split
    "gate_gitconfig_dynamic.py", "gate_gitconfig_flags.py", "gate_gitconfig_runtime.py", "gate_gitconfig_text.py",
    # H5 check_tests_locked split 2 (the git readers and the lock, record and verify_lock commands)
    "check_tests_locked_git.py", "check_tests_locked_history.py", "check_tests_locked_lock.py",
    "check_tests_locked_lockread.py", "check_tests_locked_reach.py", "check_tests_locked_verify.py",
    "check_tests_locked_content.py", "collect_run_summary_red.py", "red_record_reach.py",  # libraries, no CLI
    # H5 loop_gate split 2
    "run_log_hook.py",  # EL-LOGVIS: the Agent tool's hook (hooks/claude-hooks.json); reads hook input, no CLI
    "interpreter.py",  # F-EL-PY: the interpreter name for messages; imported by preflight, no CLI
    "loop_gate_hook.py",  # moved out of loop_gate.py: imported by it
    "gate_once.py",  # a library of the gate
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
    "gate_rules_locks.py", "gate_rules_approval.py", "gate_rules_refs.py", "gate_rules_quick.py",
    # H5 preflight split 2
    "preflight_agent.py", "preflight_commands.py", "preflight_launch.py",
    # H5 loop_paths split: imported by loop_paths.py, no CLI
    "loop_paths_files.py", "loop_paths_gitargs.py", "loop_paths_kept.py", "loop_paths_notice.py", "loop_paths_layout.py", "loop_paths_records.py", "loop_paths_say.py", "loop_paths_snapfiles.py", "loop_paths_restore.py", "loop_paths_keep.py", "loop_migrate_check.py", "loop_paths_remotes.py", "loop_paths_lock.py", "loop_paths_below.py", "loop_paths_win.py", "loop_paths_wincalls.py",
    # H5 check_backlog split
    "check_backlog_consistency.py",  # ES-2: what a later preflight reads, found by `check`; imported by check_backlog.py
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
    "loop_gate_names.py", "loop_gate_judge.py", "loop_gate_hookio.py", "loop_gate_push.py",  # moved out of loop_gate.py: imported by it
    # H5 project_run split 1
    "project_run_base.py", "project_run_text.py", "project_run_usage.py", "project_run_session.py",
    "project_run_folder.py", "project_run_outside.py",  # FM-4f2: imported by project_run.py, no CLI
    "project_run_folder_help.py",  # FM-4j: the helpers moved out of project_run_folder.py, imported by it, no CLI
    "project_finish_folder.py",  # FM-4g2: imported by project_run.py, no CLI
    "project_run_stop.py", "project_run_recover.py", "project_run_amend.py", "project_run_record.py",
    # H5 project_step split
    "project_step_claim.py", "project_step_clone.py", "project_step_steps.py", "project_step_work.py",
    "folder_lock.py", "folder_lock_check.py",  # FM-4c: folder-mode tests-lock reads; imported by project_run.py
    "project_close.py",  # SEC-1e: finish asks close_review for an open blocking row; imported by project_run.py
    "folder_context.py",  # H1 (FM-1b, FM-4a): folder mode's project context, imported by loop_paths.py
    "tip_box.py",  # imported by project_step.py (W2-04b): a green tip with the suite's box state; no CLI
    "verify_box_env.py",  # imported by verify_box.py (W2-30a): the env scrub and the --checkout guard; no CLI
    # R1 verify_record (this PR)
    "verify_record_base.py", "verify_record_ci.py", "verify_record_form.py", "verify_record_git.py",
    "verify_record_ran.py", "verify_record_stale.py", "verify_record_table.py",
    "dry_run_repeat_report.py",  # the report of dry_run.py repeat (imported by dry_run_repeat.py)
    "dry_run_home.py",  # a dry run's loop-home and record helpers (DR-ISO-1)
    "dry_run_state.py",  # what a dry run keeps of itself, imported by dry_run.py (no command line of its own)
    "dry_run_exec.py",  # dry_run.py's exec and drive commands, imported by dry_run.py (it has no command line of its own)
    "close_witness.py",  # imported by close_review.py (SEC-1d)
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
    "gate_base.py", "gate_ghwords.py", "gate_shell.py", "gate_gitconfig.py", "gate_gitrepo.py", "gate_gitrefs.py",
    "gate_rules.py", "gate_rules_specs.py", "gate_hooks.py", "gate_hook_write.py", "gate_judge_core.py", "gate_judge_git.py", "gate_judge_specs.py",
    "gate_judge_gh.py", "gate_judge_l2.py",  # loop_gate.py split (W3-54)
    "loop_md.py", "loop_md_base.py", "loop_md_git.py", "loop_md_gitenv.py", "loop_md_text.py", "loop_unasked.py",
    "gate_lines.py", "gate_push.py", "gate_options.py", "gate_wrappers.py", "gate_address.py", "gate_trust.py", "gate_unread.py", "gate_reads.py", "gate_reads_uses.py",
    "gate_reads_inert.py", "gate_reads_forms.py", "gate_trust_home.py", "gate_values.py", "gate_values_line.py", "gate_values_run.py",
"gate_hooks_lock.py", "gate_readings.py", "gate_folders.py", "gate_gitargs.py", "gate_config.py", "gate_commands.py", "gate_session.py", "verify_sweep.py",
    "project_guard.py", "project_guard_run.py", "project_guard_text.py", "project_trust.py", "suite_clone.py", "suite_box.py",
    "hidden_text.py", "project_unpark.py", "person_step.py", "person_step_lock.py", "person_step_text.py", "project_sync.py", "dry_run_agent.py", "dry_run_repeat.py",
    "import_spec_publish_files.py", "import_spec_publish_text.py", "import_spec_publish_write.py",  # import_spec_publish.py split (R1)
    "gate_project.py", "gate_project_gh.py", "gate_project_names.py", "gate_project_state.py",
    "gate_project_read.py", "gate_project_config.py", "gate_project_push.py", "gate_project_graphql.py", "gate_project_paths.py",
    "gate_trust_positional.py", "gate_names.py", "gate_trust_tar.py", "gate_trust_pathspec.py", "gate_option_words.py", "gate_sed.py", "gate_braces.py", "gate_pr_text.py", "run_log_reply.py", "gate_judge_core_texts.py",  # split out of gate_trust.py, gate_judge_core.py
    "gate_heredoc.py", "gate_launchers.py", "gate_pull.py",  # the heredoc reader, the launchers and the one pull: no CLI
    "gate_once.py", "gate_shell_quotes.py",  # one hook call's answers, and where a quote ends: libraries, no CLI
    "gate_awk_regex.py",  # where an awk regular expression ends: a library of the gate, no CLI
    "gate_shell_flat.py", "gate_program_writes.py",  # modules of the gate's readers: no CLI
    "collect_run_summary_agent.py", "collect_run_summary_budget.py", "collect_run_summary_findings.py",
    "collect_run_summary_log.py", "collect_run_summary_progress.py", "collect_run_summary_record.py", "collect_run_summary_stubs.py",
    "collect_run_summary_review.py", "collect_run_summary_tool.py",  # collect_run_summary.py split (R1)
    "collect_run_summary_close.py", "collect_run_summary_gate.py", "collect_run_summary_spend.py",  # EL-REC: no CLI
    "collect_run_summary_ci.py", "collect_run_summary_reply.py", "collect_run_summary_lock.py",
    "collect_run_summary_plan.py", "run_log_background.py", "run_log_clients.py", "run_log_refusals.py",  # RUN2-A: libraries of collect_run_summary and the hook
    "run_log_notice.py", "project_run_find.py", "collect_run_summary_usage.py",  # RUNLOG-FIX: libraries of the run-log hook and of project_run
    "gate_confread.py",  # the stage-end read-back of protected git settings (W2-06c): read by the gate, no CLI
    "run_trace_text.py", "run_trace_labels.py", "run_trace_read.py", "run_trace_trace.py",  # run_trace.py split: no CLI
    "run_trace_agents.py", "run_trace_antigravity.py", "run_trace_codex.py", "run_trace_copilot.py", "run_trace_cursor.py",
    "run_trace_devin.py", "run_trace_opencode.py",  # run_trace.py readers of other agents' sessions
    "gate_project_stored.py", "gate_project_wire.py", "gate_records.py", "gate_step_env.py", "gate_seen.py", "gate_layout2.py", "gate_snapshot.py",
    "check_dependencies.py",  # imported by select_checks.py; no command of its own
    "loop_git_text.py",  # what loop_git.py, the diff selection and the run summary import: no CLI
    "check_tool_configs_attributes.py", "check_tool_configs_git.py","check_tool_configs_match.py", "check_tool_configs_meaning.py", "check_tool_configs_parts.py",  # modules of check_tool_configs.py (R1 split): no CLI
    "check_tool_configs.py",  # TEMPORARY: run by check_task.py (W3-05); no skill names it until the P6 redo
    "pr_text_check.py",  # the commit rule's matcher, read by the gate alone
    "verify_box.py",  # TEMPORARY (W2-02): not wired yet; W2-03 runs it from run_in_checkout.py
    "verify_box_cfg.py", "verify_box_ns.py", "verify_box_scan.py", "verify_box_sys.py",  # the modules verify_box.py was split into (R1): no CLI
    "loop_folder.py",  # TEMPORARY (SC-3c): library; no skill names it
    "folder_step.py", "person_step_lead.py", "process_ancestry.py", "process_ancestry_read.py", "process_ancestry_ns.py",  # TYPED-2: the snapshot step's grant check and its word order; imported, no CLI
    "verify_folder.py",  # TEMPORARY (SC-3e): imported by verify_checkout.py and verify_record.py; no skill names it until then
    "ship_folder.py",  # TEMPORARY (SC-3f): imported by keep_run_log.py; no command of its own
    # VERIFY-FIX: modules split out of verify_checkout.py, verify_folder.py and ship_folder.py (no CLI, imported by them)
    "verify_checkout_status.py", "verify_folder_scan.py", "ship_scrub.py",
    "verify_checkout_ignored.py", "verify_record_command.py", "verify_record_runners.py",  # libraries of the verify checkout and record; no command
    "project_folder.py",  # TEMPORARY (FM-4b): standalone, wired by FM-4f
    "approval_chain.py",  # library: the approval chain readers of check_backlog.py and project_verify.py; no command
}
PLACEHOLDER = "§"
SPAN = re.compile(r"`([^`]+)`", re.DOTALL)
SCRIPT_IN_SPAN = re.compile(r"(\w+\.py)\"?\s*(.*)$")
OPTION_LINE = re.compile(r"^ {2}(?:-\w, )?(--[\w-]+)(?: (\S+))?")
CHOICES_LINE = re.compile(r"^\s+\{([^}]+)\}")
DRIVER_SCRIPTS = ("project_step.py", "project_run.py", "loop_features.py")
RUNNING_TEXT = re.compile(r"(\w+\.py)\"?[ \t\n]+([a-z][\w-]*)((?:[ \t\n]+(?:--[\w-]+|\[[^\]]*\]|<[^>]*>))+)")


def read(path):
    """Return a file's text."""
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def relative(path):
    """Return a path as written from the plugin folder, for messages."""
    return os.path.relpath(path, PLUGIN).replace(os.sep, "/")


def instruction_files():
    """Return every Markdown file under skills/: any of them may tell an agent what to run or start."""
    return sorted(glob.glob(os.path.join(SKILLS, "**", "*.md"), recursive=True))


def stage_text(stage):
    """Return the text of a skill's SKILL.md and every file under its folder but the agent files."""
    paths = sorted(glob.glob(os.path.join(SKILLS, stage, "**", "*.md"), recursive=True),
                   key=lambda path: (os.path.basename(path) != "SKILL.md", path))
    agents = os.path.join(SKILLS, stage, "agents") + os.sep
    return "\n".join(read(path) for path in paths if not path.startswith(agents))


def shipped_scripts():
    """Return the names of the Python files in scripts/."""
    return sorted(name for name in os.listdir(SCRIPTS) if name.endswith(".py"))


@functools.lru_cache(maxsize=None)
def interface(script, subcommand=None):
    """Return what a script (or one of its subcommands) accepts, read from its own --help."""
    command = [sys.executable, os.path.join(SCRIPTS, script), *([subcommand] if subcommand else []), "--help"]
    result = subprocess.run(  # no input: a hook script reads stdin and would wait for ever on an open one
        command, stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False,
        env={**os.environ, "COLUMNS": "200"}
    )
    flags, positionals, section = {}, [], None
    for line in result.stdout.splitlines():
        if line and not line.startswith(" "):
            section = line.rstrip(":")
            continue
        option = OPTION_LINE.match(line)
        if section == "options" and option:
            metavar = option.group(2)
            choices = set(metavar.strip("{}").split(",")) if metavar and metavar.startswith("{") else None
            flags[option.group(1)] = {"value": metavar is not None, "choices": choices}
        choice = CHOICES_LINE.match(line)
        if section == "positional arguments" and choice:
            positionals.append(set(choice.group(1).split(",")))
    return {"exit": result.returncode, "usage": result.stdout.startswith("usage:"), "flags": flags,
            "positionals": positionals}


def subcommands(script):
    """Return the subcommands a script has, or an empty set when it takes its arguments directly."""
    choices = interface(script)["positionals"]
    return choices[0] if choices else set()


def tokens(arguments):
    """Return the words of an invocation, with every [placeholder] and <placeholder> reduced to one marker."""
    text = re.sub(r"\[[^\]]*\]|<[^>]*>", PLACEHOLDER, arguments.replace('"', " "))
    return [word for word in text.split() if word != "..."]


def invocations():
    """Return (file, script, words) for every script invocation written in a skill or agent file."""
    found = []
    for path in instruction_files():
        previous = None
        for span in SPAN.findall(read(path)):
            text = " ".join(span.split())
            named = SCRIPT_IN_SPAN.search(text)
            if named:
                previous = named.group(1)
                found.append((relative(path), previous, tokens(named.group(2))))
                continue
            words = tokens(text)
            if previous in shipped_scripts() and words and words[0] in subcommands(previous):
                found.append((relative(path), previous, words))
    return found


def driver_invocations_in_text(text):
    """Return (script, words) for a driver command written in running text, outside backticks, with its flags or placeholders.

    A word that is no subcommand counts as a misspelt one only when a flag follows it: "project_step.py starts [the
    split]" is prose and is left alone (a plain-text name with no flag is not checked). A fence of another language is
    skipped.
    """
    text = re.sub(r"```(?!(?:bash|sh|shell|console)?\n).*?```", " ", text, flags=re.DOTALL)
    found = []
    for match in RUNNING_TEXT.finditer(text.replace("`", " ")):
        script, first, rest = match.groups()
        if script not in DRIVER_SCRIPTS:
            continue
        subs = subcommands(script)
        if subs and first not in subs and "--" not in rest:
            continue
        found.append((script, tokens(first + " " + rest)))
    return found


def driver_problems(script, words):
    """Return what is wrong with a driver command's subcommand and flag names; a flag's value is not checked."""
    return [problem for problem in problems(script, words) if not problem.endswith("needs a value")]


def problems(script, words):
    """Return what is wrong with one invocation's subcommand, flags and fixed words; nothing when it would parse."""
    wrong, subs, accepted = [], subcommands(script), interface(script)
    if subs:
        if not words:
            return wrong
        while words[0] in accepted["flags"] and words[0] != "--help":  # the script's own option, before its subcommand
            words = words[2 if accepted["flags"][words[0]]["value"] else 1:] or [""]
        if words[0] not in subs:
            return [f"{words[0]!r} is not a subcommand ({', '.join(sorted(subs))})"]
        accepted, words = interface(script, words[0]), words[1:]
    allowed = set().union(*accepted["positionals"]) if accepted["positionals"] else None
    position = 0
    while position < len(words):
        word = words[position]
        position += 1
        if word.startswith("--"):
            flag = accepted["flags"].get(word)
            if flag is None:
                wrong.append(f"{word} is not accepted ({', '.join(sorted(accepted['flags']))})")
            elif flag["value"]:
                value = words[position] if position < len(words) else None
                position += 1
                if value is None or value.startswith("--"):
                    wrong.append(f"{word} needs a value")
                elif flag["choices"] and PLACEHOLDER not in value and value not in flag["choices"]:
                    wrong.append(f"{word} {value}: not one of {', '.join(sorted(flag['choices']))}")
        elif allowed is not None and PLACEHOLDER not in word and "/" not in word and word not in allowed:
            wrong.append(f"{word!r} is not one of {', '.join(sorted(allowed))}")
    return wrong


def frontmatter(path):
    """Return the keys and values of a file's frontmatter block."""
    parts = read(path).split("---\n", 2)
    if len(parts) < 3 or parts[0].strip():
        return {}
    return dict(line.split(":", 1) for line in parts[1].splitlines() if re.match(r"^[\w-]+:", line))


def full_path():
    """Return run's full-path text with its whitespace collapsed."""
    return " ".join(read(os.path.join(SKILLS, "run", "references", "full.md")).split())


class ScriptInvocations(unittest.TestCase):
    """Every script a skill or agent file names, and every argument it passes."""

    def setUp(self):
        """Read every invocation once."""
        self.found = invocations()

    def test_every_script_named_exists(self):
        missing = sorted({f"{path}: {script}" for path, script, _ in self.found if script not in shipped_scripts()})
        self.assertEqual(missing, [])

    def test_the_extractor_finds_invocations_of_every_runnable_script(self):
        invoked = {script for _, script, words in self.found if words}
        # no skill types these: check_coverage.py and check_task.py run them. They still answer --help below.
        by_stages = {"check_size.py", "check_new_dependencies.py"}
        self.assertEqual(invoked, set(shipped_scripts()) - HELPERS - by_stages)
        self.assertGreater(len(self.found), 25)

    def test_every_subcommand_flag_and_fixed_word_is_accepted_by_the_script(self):
        wrong = []
        for path, script, words in self.found:
            if script in shipped_scripts():
                wrong += [f"{path}: {script} {' '.join(words)}: {problem}" for problem in problems(script, words)]
        self.assertEqual(wrong, [])

    def test_every_driver_command_written_in_running_text_names_a_subcommand_and_flags_the_driver_accepts(self):
        wrong, seen = [], 0
        for path in instruction_files():
            for script, words in driver_invocations_in_text(read(path)):
                seen += 1
                wrong += [f"{relative(path)}: {script} {' '.join(words)}: {p}" for p in driver_problems(script, words)]
        self.assertGreater(seen, 3)
        self.assertEqual(wrong, [])

    def test_the_check_would_catch_a_renamed_driver_subcommand_or_flag_written_outside_backticks(self):
        text = 'run python "${D}/project_step.py" run --featur [feature] or\nuse project_step.py reopen --splt [split]\n'
        text += "and loop_features.py shipp [split] --repo [r], but loop_features.py ship [split] --repo [r] is right"
        bad = [(s, w) for s, w in driver_invocations_in_text(text) if driver_problems(s, w)]
        self.assertEqual([w[0] for _, w in bad], ["run", "reopen", "shipp"])
        self.assertEqual(len(driver_invocations_in_text(text)), 4)

    def test_prose_after_a_driver_script_name_is_not_taken_for_a_command(self):
        for sentence in ("The project_run.py handles [the] merge", "project_step.py owns [state]",
                         "project_run.py wrapper [deprecated]", "loop_features.py ship it later",
                         "see project_step.py has [no] preflight", "project_step.py starts [the split] when",
                         "loop_features.py ships [the feature] after", "project_step.py resumes [split] where"):
            found = driver_invocations_in_text(sentence)
            self.assertEqual([(w, driver_problems(s, w)) for s, w in found if driver_problems(s, w)], [], sentence)

    def test_the_check_would_catch_an_invented_flag_subcommand_and_value(self):
        self.assertTrue(problems("check_sizing.py", tokens("[spec-folder]/plan.md T[nn] --dry-run")))
        self.assertTrue(problems("loop_paths.py", tokens("install --specs [folder]")))
        self.assertTrue(problems("loop_gate.py", tokens("check deploy")))
        self.assertTrue(problems("check_coverage.py", tokens("[spec-folder] --stage ship")))
        self.assertTrue(problems("check_tests_locked.py", tokens("check --manifest")))
        self.assertEqual(problems("select_checks.py", tokens("diff --base [c] --plan [x]/plan.md --task T[nn]")), [])

    def test_no_shipped_text_tells_a_session_to_run_a_denied_git_c_form(self):
        denied = re.compile(r"git\s+-C\s+\S+(?:\s+-\S+(?:\s+[^\s-]\S*)?)*?\s+(?:status|diff|ls-tree)\b")
        explained = (("project-case.md", "denies `git -C [folder] status` and `git -C [folder] diff`"),)
        found = []
        for folder, _, names in os.walk(PLUGIN):
            for name in names:
                path = os.path.join(folder, name)
                if not name.endswith(".md") or "templates" in path:
                    continue
                with open(path, encoding="utf-8") as handle:
                    text = handle.read()
                for hit in denied.finditer(text):
                    line = text[text.rfind("\n", 0, hit.start()) + 1:].split("\n", 1)[0]
                    if not any(name == file and part in line for file, part in explained):
                        found.append(f"{name}: {line.strip()}")
        self.assertEqual(found, [])

    def test_the_dry_run_skill_gives_the_judge_the_loop_git_forms(self):
        with open(os.path.join(SKILLS, "dry-run", "references", "project-case.md"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("loop_git.py status [folder]", text)
        self.assertIn("diff-stat [folder] [base] [head]", text)

    def test_every_runnable_script_answers_help(self):
        for script in sorted(set(shipped_scripts()) - HELPERS):
            answer = interface(script)
            self.assertEqual((script, answer["exit"], answer["usage"]), (script, 0, True))
            for subcommand in sorted(subcommands(script)):
                self.assertEqual((script, subcommand, interface(script, subcommand)["exit"]), (script, subcommand, 0))

    def test_the_run_log_kinds_the_rules_list_are_the_kinds_the_script_records(self):
        log = read(os.path.join(SKILLS, "rules", "run-log.md"))
        bullet = log.split("**Record kinds.**", 1)[1].split("\n- **", 1)[0]
        record = interface("collect_run_summary.py", "record")
        kinds = set().union(*record["positionals"])
        words = [" ".join(span.split()) for span in SPAN.findall(bullet)]
        single = [word for word in words if " " not in word and ".py" not in word]
        self.assertEqual({word for word in single if not word.startswith("--")}, kinds)
        self.assertEqual([word for word in single if word.startswith("--") and word not in record["flags"]], [])

    def test_every_skill_that_tells_the_orchestrator_to_record_a_run_log_kind_names_run_log_md(self):
        records = re.compile(r"collect_run_summary\.py\"? record|--wrong-report|`fix-round`|\brecord\w*\b[^.]{0,60}\brefusal")
        for path in sorted(glob.glob(os.path.join(SKILLS, "*", "SKILL.md"))):
            stage = os.path.basename(os.path.dirname(path))
            if stage == "rules":
                continue
            if records.search(stage_text(stage)):
                if stage == "run":  # its records are the full path's
                    path = os.path.join(SKILLS, "run", "references", "full.md")
                self.assertIn("run-log.md", read(path), relative(path))


class FindingsFiles(unittest.TestCase):
    """The findings agents end with a count line, and the stages check the saved file against it."""

    def test_each_stage_that_saves_findings_does_it_with_save_findings_which_checks_the_count(self):
        for stage in ("spec", "plan", "build"):
            text = " ".join(read(os.path.join(SKILLS, stage, "SKILL.md")).split())
            if stage == "build":
                self.assertIn("`save-findings --file`", text, stage)
                self.assertIn("findings=[spec-folder]/.run/handoff/T[nn]/findings-review.md", text, stage)
            self.assertIn("-round2", text, stage)
            self.assertIn("`run-log.md`", text, stage)
        self.assertIn("the count, not the wording", " ".join(read(os.path.join(SKILLS, "build", "SKILL.md")).split()))
        for stage in ("spec", "plan"):
            text = " ".join(read(os.path.join(SKILLS, stage, "SKILL.md")).split())
            self.assertIn("Saving a reply", text, stage)
        rules = " ".join(read(os.path.join(SKILLS, "rules", "run-log.md")).split())
        self.assertIn("the count, not the wording", rules)
        self.assertIn("save the reply again, in full", rules)
        self.assertIn("never retype, rewrite, shorten or reorder", rules.lower())
        self.assertIn("never overwrite an earlier round's file", rules)

    def test_the_reviewers_stay_read_only_and_return_their_findings_as_the_reply(self):
        for path in ("build/agents/reviewer-agent", "build/agents/security-reviewer-agent",
                     "ship/agents/close-security-reviewer-agent"):
            text = " ".join(read(os.path.join(SKILLS, path + ".md")).split())
            self.assertIn("tools: Read, Grep, Glob, Bash model", text, path)
            self.assertIn("your whole reply is the findings, in the findings format; the orchestrator agent saves it (you have no Write tool)", text, path)
            self.assertIn("Your whole reply is the findings", text, path)
            self.assertIn("with `save-findings --file`", text, path)
            self.assertNotIn("here-document", text, path)
            self.assertNotIn("on stdin", text, path)
        build = " ".join(read(os.path.join(SKILLS, "build", "SKILL.md")).split())
        self.assertIn("Both are read-only and return their findings as their reply", build)
        self.assertIn("Write it with the Write tool to a file of its own in `.run`", build)
        self.assertIn("never retyped", build)
        self.assertIn("the count, not the wording", build)
        self.assertIn("after a `## Verdicts` line",
                      " ".join(read(os.path.join(SKILLS, "build", "references", "branch-review.md")).split()))

    def test_the_four_findings_agents_end_with_the_count_line_and_label_every_finding(self):
        shared = " ".join(read(os.path.join(SKILLS, "rules", "findings-format.md")).split())
        self.assertIn("findings: N blocking, M non-blocking (findings: 0 blocking, 0 non-blocking when", shared)
        self.assertNotIn("`findings: N", shared)
        self.assertIn("starting with `blocking:` or `non-blocking:`", shared)
        for name in ("spec/agents/spec-critic-agent", "plan/agents/plan-challenger-agent",
                     "build/agents/reviewer-agent", "build/agents/security-reviewer-agent"):
            text = " ".join(read(os.path.join(SKILLS, name + ".md")).split())
            self.assertIn("findings format of `findings-format.md`", text, name)

    def test_every_save_findings_invocation_is_accepted_by_the_script(self):
        shown = [(path, words) for path, script, words in invocations()
                 if script == "collect_run_summary.py" and words[:1] == ["save-findings"]]
        self.assertGreaterEqual(len(shown), 2)
        for path, words in shown:
            self.assertEqual(problems("collect_run_summary.py", words), [], path)


class SpecsRepoAndBudget(unittest.TestCase):
    """What the skills tell the orchestrator agent to stage, keep and check before it starts an agent."""

    def text(self, stage):
        """Return a skill's text with its whitespace collapsed."""
        return " ".join(skill_text(stage).split())

    def reference(self, name):
        """Return a rules reference's text with its whitespace collapsed."""
        return " ".join(read(os.path.join(SKILLS, "rules", "references", name)).split())

    def test_the_specs_repo_is_staged_by_file_never_as_a_project_or_everything(self):
        rules = self.reference("specs-repo.md")
        self.assertIn("add -- [spec-folder]/spec.md [spec-folder]/plan.md", rules)
        self.assertIn("Never `add [project]` or `add -A`, and never stage `.run/`", rules)
        self.assertNotIn("add [project]`,", rules)

    def test_working_files_are_never_committed_and_are_deleted_at_the_end(self):
        for stage in os.listdir(SKILLS):
            text = " ".join(stage_text(stage).split())
            self.assertNotRegex(text, r"[Cc]ommit them as you go|remove `\.run/`", stage)
        self.assertIn("except the kept log, are deleted", self.reference("loop-rules.md"))
        self.assertIn("Git-ignore it in the specs", self.reference("specs-repo.md"))
        self.assertIn("Resuming a run on another machine is not supported", self.reference("specs-repo.md"))
        self.assertIn("resuming on another machine is not supported", full_path())
        end_of_run = " ".join(read(os.path.join(SKILLS, "ship", "references", "end-of-run.md")).split())
        self.assertIn("delete `.run/` with `python", end_of_run)

    def test_the_budget_is_checked_before_a_start_is_recorded_and_a_cancelled_start_is_recorded(self):
        rules = self.reference("agent-runs.md")
        self.assertRegex(rules, r"the hook checks the budget and records the `start` \(a reached budget, a call with no `model`, or an unreadable run log refuses it: start nothing")
        self.assertRegex(rules, r"Before starting each agent, run `[^`]*budget [^`]*`\. On exit 1")
        self.assertIn("record no `start`", rules)
        self.assertIn("record `cancelled` for it", rules)
        build = self.text("build")
        self.assertIn("RUN-LOG line with `stage=build task=T[nn]`, as the rules say (Run log;", build)
        verify = self.text("verify")
        self.assertIn("`stage=verify agent=verifier-agent`", verify)
        self.assertIn("(a RUN-LOG line, `stage=verify", " ".join(verify.split()))

    def test_the_rules_say_once_where_a_changed_locked_test_needs_a_person_at_merge(self):
        rules = self.text("rules")  # the skill and the references it names, loop-rules.md among them, each once
        self.assertIn(self.reference("loop-rules.md")[:80], rules)
        self.assertEqual(rules.count("`verify_record.py ci --merge` refuses any such change"), 1)
        self.assertEqual(rules.count("A changed locked test needs a person at merge only where "
                                     "`verify_record.py ci --merge` runs"), 1)
        build = " ".join(read(os.path.join(SKILLS, "build", "references", "tests-first.md")).split())
        self.assertIn("when a changed locked test needs a person at merge is in the rules, rule 1", build)
        for text in (rules, build, self.text("ship")):
            self.assertNotIn("always needs a person at merge", text)
        self.assertNotIn("needs a person at merge", self.text("ship"))

    def test_no_skill_rule_or_readme_teaches_a_merge_into_the_default_branch(self):
        shapes = [r"--match-head-commit", r"--squash\s+--delete-branch", r"--auto\b", r"\bmerged? only when\b",
                  r"merges? only when\b", r"merged by the loop", r"unattended merge", r"\bloop merges\b"]
        files = glob.glob(os.path.join(SKILLS, "**", "*.md"), recursive=True)
        files += [os.path.join(ROOT, "README.md"), os.path.join(PLUGIN, "README.md")]
        for path in files:
            text = " ".join(read(path).split())
            for shape in shapes:
                self.assertIsNone(re.search(shape, text, re.I), f"{path}: {shape}")
        self.assertNotIn("go back to build", self.text("run"))
        self.assertNotIn("on pass, fail or interruption alike", self.text("verify"))


def ordered_by_a_program():
    """Return the agents a program's printed order starts, by the name each such module holds as AGENT."""
    modules = (os.path.basename(path)[: -len(".py")] for path in glob.glob(os.path.join(SCRIPTS, "lean_*.py")))
    if SCRIPTS not in sys.path:
        sys.path.insert(0, SCRIPTS)
    held = (getattr(importlib.import_module(name), "AGENT", "") for name in modules)
    return {name.split(":")[-1] for name in held if name}


class AgentsTemplatesAndPacks(unittest.TestCase):
    """Every agent a skill starts, every template and every check pack it names."""

    def setUp(self):
        """Read the skills, the agent files and the manifest."""
        self.skills = {relative(path): read(path) for path in instruction_files()
                       if os.path.basename(os.path.dirname(path)) != "agents"}
        self.instructions = {relative(path): read(path) for path in instruction_files()}
        manifest = json.loads(read(os.path.join(PLUGIN, ".claude-plugin", "plugin.json")))
        self.listed = {os.path.basename(path)[: -len(".md")] for path in manifest["agents"]}

    def named(self, pattern, texts):
        """Return {name: a file that names it} for a pattern over the given files."""
        found = {}
        for path, text in sorted(texts.items()):
            for name in re.findall(pattern, text):
                found.setdefault(name, path)
        return found

    def unused(self, listed):
        """Return the listed agents that no skill starts and no program's printed order starts."""
        started = set(self.named(r"engineering-loop:([a-z-]+-agent)\b", self.skills))
        return listed - started - ordered_by_a_program()

    def test_every_agent_a_skill_starts_is_listed_and_every_listed_agent_is_started(self):
        started = self.named(r"engineering-loop:([a-z-]+-agent)\b", self.skills)
        self.assertEqual({name: path for name, path in started.items() if name not in self.listed}, {})
        self.assertEqual(ordered_by_a_program() - self.listed, set())
        self.assertEqual(self.unused(self.listed), set())

    def test_an_agent_nobody_starts_is_seen(self):
        self.assertEqual(self.unused(self.listed | {"idle-agent"}), {"idle-agent"})

    def test_every_skill_another_skill_points_to_exists(self):
        pointed = self.named(r"engineering-loop:([a-z-]+)\b", self.skills)
        pointed.update(self.named(r"(?:\.\./|skills/)([a-z-]+)/SKILL\.md", self.instructions))  # by its path
        skills = {os.path.dirname(path).split("/")[-1] for path in self.skills}
        missing = {name: path for name, path in pointed.items() if not name.endswith("-agent") and name not in skills}
        self.assertEqual(missing, {})
        self.assertIn("rules", pointed)

    def test_every_template_named_exists(self):
        templates = self.named(r"templates/([\w.-]+\.md)", self.instructions)
        self.assertGreaterEqual(len(templates), 4)
        folder = os.path.join(SKILLS, "rules", "templates")
        self.assertEqual({name: path for name, path in templates.items()
                          if not os.path.exists(os.path.join(folder, name))}, {})

    def test_every_check_pack_named_exists(self):
        packs = {name[: -len(".md")] for name in os.listdir(os.path.join(SKILLS, "rules", "checks"))}
        named = self.named(r"\bthe (\w+) (?:check )?pack\b", self.instructions)
        named.pop("check", None)
        named.update(self.named(r"checks/(\w+)\.md", self.instructions))
        self.assertTrue({"security", "dependencies"} <= set(named), named)
        self.assertEqual({name: path for name, path in named.items() if name not in packs}, {})
        lists = 0
        for path, text in sorted(self.instructions.items()):
            flat = re.sub(r", (a pack in checks/, )?or none\b", "", " ".join(text.replace("*", "").split()))  # not areas
            for listed in re.findall(r"\b[a-z]+(?:, [a-z]+){3,}\b", flat):
                areas = listed.split(", ")
                if len(packs & set(areas)) >= 3:
                    lists += 1
                    self.assertEqual((path, sorted(set(areas) - packs)), (path, []))
        self.assertGreaterEqual(lists, 3)


class NothingStale(unittest.TestCase):
    """No instruction still points at a path or a line the loop no longer has."""

    def lines(self):
        """Return (file, line) for every line of every Markdown file under skills/."""
        found = []
        for path in sorted(glob.glob(os.path.join(SKILLS, "**", "*.md"), recursive=True)):
            found += [(relative(path), line) for line in read(path).splitlines()]
        return found

    def test_no_spec_folder_inside_the_production_repo(self):
        stale = [f"{path}: {line.strip()}" for path, line in self.lines() if re.search(r"specs/(\[nnn\]|<|\*/)", line)]
        self.assertEqual(stale, [])

    def test_templates_name_the_feature_not_a_number(self):
        stale = [f"{path}: {line.strip()}" for path, line in self.lines()
                 if "/templates/" in path and re.search(r"\[nnn\]|loop/\[nnn\]-\[slug\]", line)]
        self.assertEqual(stale, [])
        for name in ("spec.md", "progress.md"):
            self.assertIn("Branch: loop/[feature]", read(os.path.join(SKILLS, "rules", "templates", name)))

    def test_no_settings_file_in_the_production_repo(self):
        stale = [f"{path}: {line.strip()}" for path, line in self.lines()
                 if ".engineering-loop.md" in line and "refus" not in line.lower()]
        self.assertEqual(stale, [])

    def test_no_security_check_switch(self):
        stale = [f"{path}: {line.strip()}" for path, line in self.lines() if re.search(r"security check: ?on", line)]
        self.assertEqual(stale, [])


class Frontmatter(unittest.TestCase):
    """Every skill and agent file is named what its folder or file says."""

    def test_every_skill_has_a_name_equal_to_its_folder_and_a_description(self):
        skills = glob.glob(os.path.join(SKILLS, "*", "SKILL.md"))
        self.assertGreaterEqual(len(skills), 9)
        for path in sorted(skills):
            fields = frontmatter(path)
            self.assertEqual((relative(path), fields.get("name", "").strip()),
                             (relative(path), os.path.basename(os.path.dirname(path))))
            self.assertTrue(fields.get("description", "").strip(), relative(path))

    def test_every_agent_file_has_a_name_equal_to_its_file_and_a_description(self):
        agents = glob.glob(os.path.join(SKILLS, "*", "agents", "*.md"))
        self.assertGreaterEqual(len(agents), 10)
        for path in sorted(agents):
            fields = frontmatter(path)
            self.assertEqual((relative(path), fields.get("name", "").strip()),
                             (relative(path), os.path.basename(path)[: -len(".md")]))
            self.assertTrue(fields.get("description", "").strip(), relative(path))


class StepOneFixes(unittest.TestCase):
    """What the proving runs showed: every run records what it ran, and setup checks what it relies on."""

    def text(self, stage):
        """Return a stage's SKILL.md with its whitespace collapsed."""
        return " ".join(skill_text(stage).split())

    def test_setup_tests_github_with_an_api_call_and_never_with_auth_status(self):
        text = " ".join(read(os.path.join(SKILLS, "setup", "references", "current-repo.md")).split())
        self.assertIn("gh api \"repos/[owner]/[repo]\" --jq .full_name", text)
        self.assertIn("never `gh auth status`", text)
        self.assertEqual(text.count("gh auth status"), 1)

    def test_setup_checks_the_git_identity_before_it_commits(self):
        text = self.text("setup")
        self.assertLess(text.index("loop_paths.py\" identity"), text.index("Commit the settings file"))
        self.assertIn("commit nothing", text)
        self.assertIn("`user.name` and `user.email`", text)

    def test_build_and_verify_record_the_model_of_every_agent_and_the_small_path_too(self):
        build = self.text("build")
        rules = " ".join(read(os.path.join(SKILLS, "rules", "references", "agent-runs.md")).split())
        by_hand = " ".join(read(os.path.join(SKILLS, "rules", "run-log.md")).split())
        self.assertIn("--stage [stage] --agent [name] --task T[nn] --model [model]", by_hand)
        self.assertIn("the small path included", rules)
        self.assertIn("the small path's builder and reviewer agents included", " ".join(build.split()))
        self.assertIn("`stage=build task=T[nn]`", build)
        self.assertIn("`stage=verify agent=verifier-agent`", self.text("verify"))

    def test_verify_runs_the_suite_twice_checks_the_record_once_and_hands_over_the_template(self):
        verify = self.text("verify")
        agent = " ".join(read(os.path.join(SKILLS, "verify", "agents", "verifier-agent.md")).split())
        self.assertNotIn("Run the full suite yourself.", verify)
        self.assertEqual(verify.count("re-run the full suite once yourself"), 1)
        self.assertEqual(verify.count("verify_record.py\" check"), 1)
        self.assertEqual(verify.count("check_coverage.py"), 1)
        self.assertIn("Do not read `templates/verify.md`", verify)
        self.assertIn("the path of `templates/verify.md`", verify)
        self.assertIn("the path of the verify.md template", agent)

    def test_verify_fix_tasks_are_written_by_the_planner_and_checked_by_the_challenger(self):
        verify = self.text("verify")
        self.assertIn("the planner agent adds one fix task per failed requirement", verify)
        self.assertNotIn("the plan's tasks section gains", verify)
        self.assertIn("then run plan step 4 (`check_coverage.py --stage plan`) on the amended plan.md", verify)
        self.assertIn("have the plan challenger agent check only the new tasks", verify)

    def test_ship_records_its_stage_and_the_closing_report_reads_the_summary(self):
        self.assertIn("record [spec-folder] stage --stage ship", self.text("ship"))
        self.assertIn("from `run-summary.md`, never from memory", full_path())


    def test_run_reads_no_issue_and_the_skills_state_the_f4_rules_once(self):
        run, verify, ship = full_path(), self.text("verify"), self.text("ship")
        self.assertNotIn("gh issue view", run)
        self.assertIn("read nothing of it here", run)
        self.assertNotIn("until the spec stage names", run)
        spec = self.text("spec")
        self.assertIn("by number and title only", spec)
        self.assertIn("their bodies and comments are not read", spec)
        self.assertNotIn("log why and carry on", read(os.path.join(SKILLS, "rules", "check-packs.md")))
        self.assertIn("always a PLAN GAP back to plan", " ".join(read(os.path.join(SKILLS, "rules", "check-packs.md")).split()))
        self.assertIn("never a third", verify)
        self.assertIn("with cycle n", verify)
        agent = " ".join(read(os.path.join(SKILLS, "verify", "agents", "verifier-agent.md")).split())
        self.assertIn("[spec-folder]/verify.md", agent)
        self.assertIn("the spec folder's path", verify)
        self.assertIn("gh pr checks [N] --json bucket --jq '.[].bucket' | grep -qx pending", ship)
        self.assertIn("never in one foreground call", ship)
        self.assertNotIn("timeout 1800", ship)  # no 30-minute foreground command: the tool's own ceiling is shorter
        self.assertIn("abort", " ".join(read(os.path.join(SKILLS, "ship", "references", "base-moved.md")).split()))
        modes = " ".join(read(os.path.join(SKILLS, "rules", "project-mode.md")).split())
        self.assertIn("Base branch:", modes)
        self.assertIn("project branch, `project-mode.md`", verify)
        self.assertNotIn("confirmed with GitHub", modes)
        for stage in ("spec", "plan", "build", "verify"):
            self.assertIn("A stage used on its own", self.text(stage))


class ApproverText(unittest.TestCase):
    """What the skills and READMEs say about who approves a lock correction."""

    def test_nothing_tells_anyone_to_approve_as_the_test_author(self):
        paths = instruction_files() + [os.path.join(PLUGIN, "README.md"), os.path.join(ROOT, "README.md")]
        for path in paths:
            text = " ".join(read(path).split())
            for sentence in re.split(r"(?<=[.;])\s", text):
                if "approver" in sentence or "approve" in sentence:
                    self.assertNotRegex(sentence, r"approver is the test author|approved by the test author|"
                                        r"--approved-by \[?test", relative(path))


class SpecScope(unittest.TestCase):
    """The spec adds no requirement nobody asked for, and a requirement that cannot be met blocks and returns to the spec."""

    def flat(self, *parts):
        """Return a skill file's text with its whitespace collapsed."""
        return " ".join(read(os.path.join(SKILLS, *parts)).split())

    def test_the_spec_stage_refuses_a_requirement_the_request_does_not_ask_for(self):
        text = self.flat("spec", "SKILL.md")
        self.assertIn("Never write a requirement that the backlog item or the person's request does not ask for", text)
        self.assertIn("`## Questions for the plan`, as a question, never as an R row", text)

    def test_the_critic_points_to_the_spec_rule_without_copying_it(self):
        text = self.flat("spec", "agents", "spec-critic-agent.md")
        self.assertIn("does not ask for (spec step 2 says where it goes instead)", text)
        self.assertNotIn("Questions for the plan", text)

    def test_an_unmeetable_requirement_is_blocking_and_goes_back_to_the_spec(self):
        shared = self.flat("rules", "findings-format.md")
        self.assertIn("cannot be met as written, on this platform or at all, is `blocking:`. Never mark it `non-blocking:`", shared)
        self.assertIn("it goes back to the spec, not to a fix round", shared)
        build = self.flat("build", "references", "fix-round.md")
        self.assertIn("cannot be met as written (`findings-format.md`) is neither: it is a SPEC GAP (below)", build)
        self.assertIn("never send it to the implementer", build)


class SpecGap(unittest.TestCase):
    """A requirement that cannot be met has a route: record, re-spec once, bound, and park in an item run."""

    def flat(self, *parts):
        """Return a skill file's text with its whitespace collapsed."""
        return " ".join(read(os.path.join(SKILLS, *parts)).split())

    def test_build_routes_it_through_a_spec_gap_with_a_record_and_one_respec(self):
        text = self.flat("build", "references", "fix-round.md")
        self.assertIn("## A SPEC GAP", text)
        self.assertIn("record [spec-folder] spec-gap --task T[nn] --why", text)
        self.assertIn("run spec step 6 once for that requirement", text)
        self.assertIn("do not re-spec: end the item `parked`", text)

    def test_the_bound_and_the_log_kind_and_the_item_rule_are_stated_once_where_they_live(self):
        self.assertIn("At most one SPEC GAP (build) per run", self.flat("rules", "references", "fix-rounds.md"))
        self.assertIn("`spec-gap` for a SPEC GAP", self.flat("rules", "run-log.md"))
        text = self.flat("rules", "project-mode.md")
        self.assertIn("Never re-spec unattended", text)
        self.assertIn("`result.json` `parked`, the finding as the reason", text)

    def test_an_architectural_decision_may_cite_the_backlog_item_that_forces_it_and_nothing_else(self):
        rule = self.flat("rules", "project-mode.md")
        self.assertIn('Never mark a decision "architectural impact: yes" without citing an ID in `decisions.md` or, '
                      "when its only effect is what an approved backlog item's Must line requires, that item and "
                      "line (for example `W003 Must`)", rule)
        self.assertIn("Never cite a Must line that is not this item's, as `spec.md` states it, and never cite one "
                      "whose text does not require the decision, or cite one for a decision that goes beyond it: it needs an ID "
                      "in `decisions.md`, or the item parks", rule)
        for parts in (("plan", "agents", "planner-agent.md"), ("plan", "agents", "plan-challenger-agent.md")):
            text = self.flat(*parts)
            self.assertIn("`project-mode.md` (Plan)", text)
            self.assertNotIn("Never mark a decision", text)
        self.assertIn("citing nothing that covers it", self.flat("plan", "agents", "plan-challenger-agent.md"))
        self.assertIn("Compare the text of a cited Must line with the decision: a citation of another item's line, "
                      "or of a line that does not require the decision, is blocking",
                      self.flat("plan", "agents", "plan-challenger-agent.md"))

    def test_cannot_be_met_needs_evidence_and_the_spec_keeps_implied_precision(self):
        self.assertIn("a test that shows it, or a platform or language limit it cites from documentation",
                      self.flat("rules", "findings-format.md"))
        self.assertIn("is not an addition: state it", self.flat("spec", "SKILL.md"))
        self.assertIn("## Questions for the plan", self.flat("rules", "templates", "spec.md"))


class SaveFromFileText(unittest.TestCase):
    """The skills say Write, then --file, for a reply that goes through save-findings or save-evidence."""

    def test_the_saving_a_reply_rule_names_the_write_tool_and_the_file_option(self):
        rule = " ".join(read(os.path.join(SKILLS, "rules", "run-log.md")).split())
        rule = rule[rule.index("**Saving a reply.**"):]
        rule = rule[:rule.index(" - **", 1)]
        self.assertIn("Write the reply as a whole with the Write tool", rule)
        self.assertIn("save-findings [spec-folder] [the file named at its begin] --file", rule)
        self.assertIn("never a heredoc", rule)
        self.assertNotIn("the reply as a whole on stdin", rule)

    def test_verify_step_5a_saves_the_evidence_through_a_written_file(self):
        text = " ".join(skill_text("verify").split())
        step = text[text.index("5a. **Diff evidence.**"):text.index("With `0 items listed`")]
        self.assertIn("with the Write tool", step)
        self.assertIn("save-evidence [spec-folder] --file", step)
        self.assertNotIn("here-document", step)


if __name__ == "__main__":
    unittest.main()
