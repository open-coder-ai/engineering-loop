"""The loop gate's rules: what each check reads and when it refuses. The rules themselves are in gate_rules_*.py."""
import json

import check_tests_locked
import close_review
import gate_agents
import gate_confread
import gate_has_project
import loop_paths
from gate_base import BRANCH, CannotCheck, git, item_number, loop_branch, names, spec_folder, specs_paths
from gate_gitrepo import known
from gate_rules_approval import (  # noqa: F401
    FIXED, commit_message, rule_commit_attribution, rule_item_approval, rule_project_approved, approval_of,
    rule_item_approval2, rule_project_approved2, rule_project_lock2, read_item2, project_split, item_of,
)
from gate_rules_locks import (  # noqa: F401
    TESTS_COMMIT, working_file, tests_locks, rule_lock_file, has_lock, foreign_merge, merging, blob_of, automatic_tree,
    hand_edited, edited_by_run, rule_tests_locked, rule_lock_kept, rule_project_lock,
)
from gate_rules_refs import (  # noqa: F401
    base_ref, base_commit, rule_no_secret_files, rule_no_loop_files, rule_spec_first, rule_verified, rule_pushed,
    default_remote_ref, rule_base, named_bases, rule_item_base, rule_default_merge, rule_base_change, project_branch,
    rule_final_pr,
)
from gate_lean_taken import rule_taken_names, taken_by
from gate_rules_lean import (
    lean_run, rule_lean_commit, rule_lean_limit, rule_lean_mixed, rule_lean_pr, rule_lean_push,
)
from gate_rules_lean_carried import rule_lean_carried
from gate_rules_quick import (
    quick_rule, rule_quick_approved, rule_quick_build, rule_quick_seal, rule_quick_trigger,
)
from gate_rules_specs import rule_final_pr2, rule_specs_recorded  # noqa: F401


def check(repo, event, command="", **how):
    """Return the findings for an event: the branch's own, and for a push or pull request those of every lean run
    whose commits it holds (of_branch says what the other arguments mean)."""
    found = of_branch(repo, event, command, **how)
    if event in ("push", "pr"):
        found += rule_lean_carried(repo, event, how.get("head", "HEAD"), how.get("branch"), how.get("agent", False))
    return found


def of_branch(repo, event, command="", tests_commit=False, asked=False, message_known=True, head="HEAD", branch=None,
          target=None, agent=False, staged=False, only=None):
    """Return the findings for an event; off a loop branch none, unless a pull request or merge check was asked for.

    A push check may judge any commit (head) as the named branch, so what is pushed is judged, not what is checked out.
    In project mode (an item.json in the spec folder) the base is the project branch and a pull request or merge is
    judged by its base branch, target: the name, a function that returns it when asked, or None when it is unknown.
    With agent (a command the hook judges), an item opens no pull request (rule 6): the step merges it.
    With staged, a commit event judges the index (what a plain git commit commits), not the work tree; with only, the
    paths a git commit names, a lean run judges what those take.
    """
    read_back = gate_confread.findings(repo, known, tree=True)
    if read_back:
        return read_back
    named = BRANCH.match(branch or "")
    name = loop_branch(repo) if branch is None else named.group(1) if named else None
    legacy = loop_paths.SPEC_FOLDER.match(name or "")
    number = legacy.group(1) if legacy else name
    if name is None:
        final = project_branch(repo, branch) if event == "pr" and known(repo) else None
        if final:
            return rule_final_pr(repo, final, target() if callable(target) else target)
        if asked and event in ("pr", "merge"):
            raise CannotCheck("not on a loop branch: nothing was checked")
        return []
    paths = specs_paths(repo)
    folder = spec_folder(paths, name)
    try:
        history = check_tests_locked.history_of(folder) if folder else None
    except check_tests_locked.HistoryUnreadable as error:
        raise CannotCheck(str(error)) from error
    item, fixed = item_of(folder, paths, history)
    # a quick run's brief and scope rules say what the loop-file, spec-first and tests-commit rules say
    lean = lean_run(folder)  # its facts stand for the spec, the plan, the tests lock and verify.md
    other = rule_lean_mixed(folder, item) if lean else []
    quick = not (item or lean) and bool(quick_rule(folder, lambda: [True]))
    layout2 = paths.get("layout") == 2
    if item:
        fixed += rule_project_approved2(folder) if layout2 else rule_project_approved(paths)
    if event == "base":
        ref = default_remote_ref(repo, paths)
        return fixed + rule_base_change(item, target, ref.split("/", 1)[1] if ref else None)
    if other:
        return fixed + other
    fixed += rule_lean_limit(folder, event, agent) if lean else []
    tip, base = base_ref(repo, paths, head, item)
    if event == "commit":
        cached = ["--cached"] if staged else []
        pending = names(git(repo, "diff", *cached, "--name-only", "--no-renames",
                            "--ignore-submodules=dirty", "-z", "HEAD"))
        pending += [] if staged else names(git(repo, "ls-files", "--others", "--exclude-standard", "-z"))
        taken = taken_by(repo, only) if lean else None
        pending = pending if taken is None else taken
        findings = fixed + ([] if quick else
                            rule_no_loop_files(pending, paths)
                            + ([] if lean else rule_spec_first(folder, number, pending)))
        findings += rule_no_secret_files(repo) if taken is None else rule_taken_names(repo, taken)
        findings += [] if item else rule_quick_approved(folder)
        if not item and not merging(repo, tip):  # a merge's own files are judged by the push check, base..head
            findings += rule_quick_build(repo, folder, pending, staged=staged)
        findings += rule_lean_commit(repo, folder, pending, merging(repo, tip), staged, taken, agent) if lean else []
        findings += rule_lock_kept(folder, history, repo=repo)
        if item:
            findings += rule_project_lock2(repo, paths, folder, name, pending) if layout2 \
                else rule_project_lock(repo, folder, item_number(name), pending)
        if has_lock(folder):
            findings += rule_lock_file(repo, folder, against_head=False, staged=staged)
        elif message_known and not (quick or lean or tests_commit
                                    or TESTS_COMMIT.match(command.lstrip().partition("\n")[0])):
            findings += rule_tests_locked(repo, base, against_head=False, merge=merging(repo, tip), staged=staged)
        return findings
    changed = names(git(repo, "diff", "--name-only", "--no-renames", "--ignore-submodules=dirty",
                        "-z", base, head))
    findings = fixed + rule_lock_kept(folder, history, repo=repo)
    findings += (rule_lock_file(repo, folder, True, head) if has_lock(folder)
                 else [] if quick or lean else rule_tests_locked(repo, base, True, head, tip))
    findings += [] if quick else rule_no_loop_files(changed, paths)
    findings += rule_no_secret_files(repo, base, head)
    findings += [] if item else rule_quick_approved(folder)
    findings += [] if item else rule_quick_build(repo, folder, changed, base, head)
    findings += [] if quick or lean else rule_spec_first(folder, number, changed)
    if item:
        findings += rule_project_lock2(repo, paths, folder, name, changed, head, True) if layout2 \
            else rule_project_lock(repo, folder, item_number(name), changed, head, unparked=True)
    findings += rule_lean_push(repo, folder, base, head) if lean and changed else []
    if event == "push":
        return findings
    if event == "merge" and not item:
        findings += rule_default_merge(repo, target() if callable(target) else target)
    if item:
        findings += rule_item_base(item, target() if callable(target) else target, event)
        wire = gate_has_project.load("gate_project_wire") if agent and event == "pr" else None
        findings += [wire.ITEM_PR.format(base=item["base"])] if wire else []
    unsealed = rule_quick_seal(repo, folder, head) if quick and changed else []
    findings += rule_lean_pr(repo, folder, head) if lean else \
        unsealed or rule_verified(repo, folder, changed, merge=event == "merge", rev=head)
    if event == "pr" and not item and changed and folder:  # a standalone run's close security review
        findings += close_review.pr_findings(folder, git(repo, "rev-parse", head).strip().lower())
        findings += rule_quick_trigger(repo, folder, head, base)
    # a quick run's branch pushed without -u is pushed: its remote-tracking ref is read, not an upstream
    remote_ref = f"refs/remotes/origin/loop/{name}"
    tracked = (quick or lean) and git(repo, "rev-parse", "--verify", "--quiet", remote_ref, check=False)
    # a quick run in a repository with no remote ends on its branch: the loop's own check asks for no push there (a
    # command the hook judges, agent, and a repository with a remote are judged as before)
    if not ((quick or lean) and event == "pr" and not agent and not git(repo, "remote").strip()):
        findings += rule_pushed(repo, changed, head, f"loop/{name}" if branch is not None or tracked else None)
    if event == "merge":
        findings += rule_base(repo, paths, changed, item, head) + rule_specs_recorded(paths, folder)
    return findings


def deny(reason):
    """Print the refusal in the form the agent reads from a pre-tool hook: Claude Code's unless another is named."""
    gate_agents.STATE["denied"] = True
    if gate_agents.named(gate_agents.STATE["agent"]):
        print(gate_agents.refusal(gate_agents.STATE["agent"], reason))
        return
    decision = {"permissionDecision": "deny", "permissionDecisionReason": reason}
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", **decision}, **decision}))