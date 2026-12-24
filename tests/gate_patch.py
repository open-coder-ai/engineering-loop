"""Patch a name of the loop gate where it is used: the gate is split into modules, and each looks a name up itself."""
import contextlib
import sys
from unittest import mock

GATE_MODULES = ("gate_base", "gate_base_clock", "gate_base_consts", "gate_base_files", "gate_base_git",
                "gate_ghwords", "gate_shell", "gate_shell_config", "gate_shell_env", "gate_shell_split",
                "gate_shell_words", "gate_gitconfig", "gate_gitrepo", "gate_gitrefs",
                "gate_gitrepo_known", "gate_gitrepo_attacks", "gate_gitrepo_scripts", "gate_gitrepo_commits",
                "gate_gitrepo_paths", "gate_gitrepo_specs",
                "gate_rules", "gate_rules_specs", "gate_rules_locks", "gate_rules_approval", "gate_rules_refs",
                "gate_hooks", "gate_judge_core", "gate_judge_core_names", "gate_judge_core_run",
                "gate_judge_core_hidden", "gate_judge_core_roots", "gate_judge_core_simple", "gate_judge_core_item",
                "gate_judge_git", "gate_judge_git_names",
                "gate_judge_git_rules", "gate_judge_git_home", "gate_judge_git_push", "gate_judge_specs", "gate_judge_specs_names",
                "gate_judge_specs_runs", "gate_judge_specs_files", "gate_judge_specs_words", "gate_judge_specs_shell",
                "gate_judge_gh", "gate_judge_gh_names", "gate_judge_gh_api", "gate_judge_gh_rules", "gate_ghwrites",
                "gate_judge_l2",
                "gate_gitconfig_dynamic", "gate_gitconfig_flags", "gate_gitconfig_runtime", "gate_gitconfig_text",
                "gate_confread_keys", "gate_confread_lock", "gate_confread_read",
                "gate_gitrefs_push", "loop_gate_names", "loop_gate_judge", "loop_gate_hookio", "loop_gate_push",
                "loop_gate_hook", "loop_gate_unjudged", "loop_gate")


def binding_modules(name):
    """Return the loaded gate modules that hold a global of this name: its owner and every module that imports it."""
    return [sys.modules[module] for module in GATE_MODULES if module in sys.modules and name in vars(sys.modules[module])]


@contextlib.contextmanager
def patch_gate(name, *given, **configure):
    """Replace the name in every gate module that holds it, with one value or one mock, like patch.object does."""
    modules = binding_modules(name)
    if not modules:
        raise AttributeError(f"no gate module holds {name}")
    new = given[0] if given else mock.MagicMock(**configure)
    with contextlib.ExitStack() as stack:
        for module in modules:
            stack.enter_context(mock.patch.object(module, name, new))
        yield new
