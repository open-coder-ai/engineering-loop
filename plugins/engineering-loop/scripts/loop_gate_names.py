"""The names loop_gate.py re-exports from the gate modules, kept in one place (H5 split of loop_gate.py)."""



from gate_base import (  # noqa: F401
    LOOP_FILE, RefMatcher, Named, BRANCH, LOOP_PREFIX, UNREAD_REF, BUILT, ENV_SET, COMMAND_ENV, UNPARSED,
    STDIN_PUSH, STDIN_CONFIG, STDIN_GIT, POSITIONAL, CARRIED, XARGS_SHELL, STEP_ENV, SCRIPT, LOOP_REF, EXPANSION,
    GITWORD, WRAPPED, BRACES, CURRENT, PUSH_LIKE, PR_LINK, HOOKS_REFUSAL, ZEROS, COMMIT_VALUES, SCRIPT_DEPTH,
    ALIAS_DEPTH, HOOK_VERSION, UNREADABLE, SHELLS, GIT_VALUE_FLAGS, WINDOWS, REDIRECTED, BARE_REFUSAL, UNREAD_WORD,
    EVAL_WORD, NETWORK_WORDS, UNREADABLE_INPUT, WRITE_VALUES, COMMIT_LONG_VALUES, SPECS_FILES, STATE_FILES,
    SPEC_STATE_FILES, STATE_REFUSAL, HOOK_SECONDS, RUN_PROCESS, SECRET_FILES, GH_VALUE_FLAGS, EDIT_VALUE_FLAGS,
    MERGE_VALUE_FLAGS, CannotCheck, OutOfTime, DryRun, CLOCK, run_in_time, within, git, head_branch, names,
    loop_branch, item_number, spec_folder, specs_paths, read, committed_file, secret_names, secret_paths,
    secret_refusal, write_json_atomically, subprocess_ok, check_clock, tick, TickingText, CHECK_EVERY, WORK,
)
from gate_ghwords import (  # noqa: F401
    PULL_URL, GRAPHQL_PATH, gh_repo, api_path, api_method, is_graphql, gh_slug, allowed_ansi, merge_target,
    merge_operand, pr_base, edit_target, api_values, CHECKS_REFUSAL, REVIEW_REFUSAL, APPROVE_REFUSAL, approves,
    api_bases, only_expansions, loop_refs, letters, flag_values,
)
from gate_shell import (  # noqa: F401
    ASSIGN, VARIABLE, WRAPPERS, CONFIG_ENV, GIT_ENV, XARGS_VALUES, PARALLEL_VALUES, FIND_RUNS, KEYWORDS, REDIRECT,
    HEREDOC, PROGRAM_SUFFIX, WINDOWS_PATH_CHAR, PROCESS_FILE, PLAIN_ENV, program_name, windows_word,
    keep_backslashes, split_words, words, comment_at, uncommented, ansi_quotes, redirect_end, simple_commands,
    split_heredocs, heredoc_substitutions, without_heredocs, expand, assigned, unwrapped, settled, carried,
    shell_arguments, inner_command, subcommand, option_pairs, drive_path, git_folder, cd_target, closing,
    substitutions, config_options, with_git_env, moved_to, stdin_push, PREVIOUS_FOLDER, CD_SEARCH, cd_search_path,
    cd_destinations, programs, placeholders, xargs_git_unreadable, GIT_CONFIG_VARIABLE, DECLARING,
    run_time_bindings, shell_words, words_after_a_built_subcommand, stdin_config,
)
from gate_gitconfig import (  # noqa: F401
    EXEC_OFF, INCLUDE_KEY, BARE_KEY, INCLUDE_REFUSAL, IFS_WORD, PROTECTED_TEXT, KEY_UNRESOLVED_REFUSAL,
    BACKSTOP_REFUSAL, config_pairs, config_alias, sets_hooks_path, writes_config, RUNTIME_PART, EXPANDED,
    SUBSTITUTED, unquoted_expansions, resplit, could_name, standalone, resolved_word, plain_config_read,
    config_unread_word, bare_write, plain_text, ifs_touched, assigned_names, LITERAL_WORD, literal, known_values,
    not_resolved, config_key_problem, SHELL_NAME, DYNAMIC, DYNAMIC_REFUSAL, dynamic_execution, config_write_in,
    only_held_literals, backstop, bare_option, widens_config, GUARDED_SECTION, GUARDED_KEY, guarded_key,
    CODE_KEY, CODE_SECTION, SUBMODULE_SECTION, SUBMODULE_UPDATE, CODE_OPTION_REFUSAL, LOCAL_IGNORED,
    code_key, code_setting,
    guarded_section, edits_in_place, removes_exec, skips_hooks, builtins,
    long_flags, abbreviates, injects_config,
    NEW_REPO_WORDS, NEW_REPO_SHORT, NEW_REPO_LONG, NEW_REPO_CONFIG_REFUSAL, NEW_REPO_TEMPLATE_REFUSAL,
    new_repo_options, code_pair, new_repo_refusals, inert_value, HELPER_KEY, HOOKS_KEY, HELPER_NAME,
)
from gate_gitrepo import (  # noqa: F401
    SHELL_SHEBANG, SUBSTITUTION, MODE_WORD, SCRIPT_LIMIT, OUTPUT_REFUSAL, EXTERNAL_REFUSAL, CONFIG_OPTION_REFUSAL,
    OUTPUT_WORDS, PACK_REFUSAL, REMOTE_REFUSAL, FILE_REFUSAL, GIT_DIR_REFUSAL, REPO_OPTION_REFUSAL, BUILT_REFUSAL,
    OUTSIDE_REFUSAL, moves_repo, in_git_dir, work_tree_top, path_arguments, outside_paths, two_paths_outside_a_repo,
    built_at_run_time, remote_names, file_options, outside_repo, network_attacks, git_attacks, known, stuck_repo,
    stuck_refusal, judges, judges_config, item_branch_known, refusable, nearest_folder, hooks_folders,
    alias_of, script_of, mentioned, read_script, operands, amends, moves_head, short_flags, written_paths,
    commit_subject, NONBLOCK, MESSAGE_BYTES, HEREDOC_OPERATOR, CAT_HEREDOC, heredoc_subject,
    directory_sources, sweep, default_names, outside_run, state_file, specs_projects, number_in_use, name_in_use,
    plain_name, feeds_writer, programs_flat, DRY_RUN_RECORD, recorded_sandboxes, dry_run_sandbox, inside, pushed_to,
    named_elsewhere, watching, watching_command, command_folders, folder_root, folder_projects, folder_record_error,
)
from gate_gitrefs import (  # noqa: F401
    HEADS, PROJECT_REF, CURRENT_BRANCH, named_branches, rewritten_ref, branch_switch, creates_from, local_branch,
    reads_head, foreign_tree, commit_event, push_config, push_remote, bare_specs, pushed_refs, push_flags,
    fetched_onto, push_operands, named_specs, reaches_default, current_branch_pushes, REMOTE_TRACKING, SHORT_TRACKING,
    tracks_default, tracking_update,
)
from gate_rules import (  # noqa: F401
    TESTS_COMMIT, FIXED, merging, foreign_merge, edited_by_run, base_ref, blob_of, automatic_tree, hand_edited,
    commit_message, rule_commit_attribution, working_file, rule_item_approval,
    rule_project_approved, approval_of, rule_item_approval2,
    rule_project_approved2, rule_project_lock2, read_item2, project_split, item_of, base_commit, tests_locks,
    rule_lock_file, has_lock, rule_tests_locked, rule_no_secret_files, rule_no_loop_files, rule_spec_first,
    rule_verified, rule_pushed, default_remote_ref, rule_base, named_bases, rule_item_base, rule_default_merge,
    rule_base_change, rule_specs_recorded, rule_lock_kept, rule_project_lock, project_branch, rule_final_pr2,
    rule_final_pr, check, deny, refusal_text,
)
from gate_hooks import (  # noqa: F401
    HOOK_MARK, HOOK_VERSION_LINE, HOOK_BUDGET, mark_hook_seen, lock_holder, break_stale_lock, holder_gone, not_a_file,
    hook_environment, HOOK_SCRIPT, HOOK_CHECKS, HOOKS_LIMIT, hooks_folder, hook_state, hook_version, release,
    RELEASE_TRIES,
)
from gate_judge_core import (  # noqa: F401
    DEFAULT_REF, HOOK_CALL_REFUSAL, LINK_REFUSAL, WRAPPER_REFUSAL, HIDDEN_PUSH, REF_WRITERS, AFTER_SWITCH, FILTERS,
    WRITERS, EDITORS, READ_BY_WORDS, STDIN_GIT_REFUSAL, STDIN_CONFIG_REFUSAL, ENV_REFUSAL, PREFLIGHT_REPO_REFUSAL,
)
from gate_judge_git import (  # noqa: F401
    HOME_GIT_REFUSAL, LINK_TO_REFUSAL, PUSH_CONFIG, PUSH_CONFIG_REFUSAL, FETCH_CONFIG, FETCH_CONFIG_REFUSAL,
    forged_fetch, BOUNDARY_KEY, UNRESOLVED_REFUSAL,
    CONFIG_UNREAD_REFUSAL, CONFIG_ENV_REFUSAL, CONFIG_SCOPE_ENV, CONFIG_IFS_REFUSAL, SUBCOMMAND_REFUSAL,
    NOT_RESOLVED_REFUSAL, SETTINGS_REFUSAL, PERMISSION_PROGRAMS, HOME_PERMISSION_REFUSAL,
)
from gate_judge_specs import (  # noqa: F401
    SLUG, EXCLUDING, PYTHON_WRITE, PYTHON_STRING,
)
from gate_judge_gh import (  # noqa: F401
    REVIEW_ENDPOINT, GRAPHQL_REVIEW, MERGE_ENDPOINT, PULL_ENDPOINT, PULL_CREATE, PULL_EDIT, GRAPHQL_UPDATE,
    GRAPHQL_MERGE, GRAPHQL_REF, GRAPHQL_REF_ANY, CONTENTS_ENDPOINT, REF_ENDPOINT, MERGES_ENDPOINT, CHECKS_ENDPOINT,
    GRAPHQL_CHECKS,
)
