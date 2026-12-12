"""Preflight's report-only lines on the token's rights and on the rules of the default and project branches."""
import urllib.parse

import loop_paths
from preflight_base import no_gh, plain, raw
from preflight_rules import effective_rules, gh_json, github_base


def bypass_text(ctx, base, branch, admin):
    """Return what the rulesets applying to the branch say about who may bypass them (admin: the token's, read)."""
    rules = gh_json(ctx["gh"], f"{base}/rules/branches/{urllib.parse.quote(branch, safe='/')}")
    if not isinstance(rules, list) or not all(isinstance(rule, dict) for rule in rules):
        return "ruleset bypass: unmeasured (no ruleset answer read)"
    ids = sorted({rule["ruleset_id"] for rule in rules if isinstance(rule.get("ruleset_id"), int)})
    if not ids:
        return f"ruleset bypass: none (no ruleset applies to {branch})"
    parts = []
    for number in ids:
        answer = gh_json(ctx["gh"], f"{base}/rulesets/{number}")
        actors = answer.get("bypass_actors") if isinstance(answer, dict) else None
        if not isinstance(actors, list) or not all(isinstance(actor, dict) for actor in actors):
            parts.append(f"ruleset {number} bypass: unmeasured (bypass actors not readable)")
            continue
        kinds = [actor.get("actor_type") for actor in actors]
        if admin and any(a.get("actor_type") == "RepositoryRole" and a.get("actor_id") == 5 for a in actors):
            parts.append(f"ruleset {number} bypass: repository role admin covers the token")
        else:
            parts.append(f"ruleset {number} bypass: {kinds.count('Integration')} app and {kinds.count('Team')} team "
                         "listed; whether the token is one is unmeasured")
    return "; ".join(parts)


def token_rights(ctx):
    """Return one report-only line: is the token preflight runs with an admin, and do bypass actors cover it. WARN
    when it is; never a verdict and never inferred: what GitHub did not report is unmeasured."""
    base, why = github_base(loop_paths.project_key(ctx["root"]))
    if base is None or no_gh(ctx):
        return [f"token: unmeasured ({why or 'no gh: the gh command is not on PATH, so GitHub was not asked'})"]
    repo = gh_json(ctx["gh"], base)
    permissions = repo.get("permissions") if isinstance(repo, dict) else None
    admin = permissions.get("admin") if isinstance(permissions, dict) else None
    if not isinstance(admin, bool):
        return ["token: unmeasured (the repo answer did not say whether the token is an admin)"]
    name = base.removeprefix("repos/")
    bypass = bypass_text(ctx, base, plain(raw(ctx["pre"], "Default branch")) or "main", admin)
    if admin or "covers the token" in bypass:
        return [f"WARN token: admin on {name} (permissions.admin true); an admin token can merge past the rules, so "
                f"the rules alone do not stop the loop's token; {bypass}"]
    return [f"token: not admin on {name} (permissions.admin false); {bypass}"]


def report_rules(ctx):
    """Return the rule lines of the default branch, then of the project branch when it is a different project/ name.
    A branch not created yet is asked the same way: rulesets answer for a name, classic protection 404s (unmeasured)."""
    default = plain(raw(ctx["pre"], "Default branch")) or "main"
    project = plain(raw(ctx["pre"], "Project branch"))
    branches = [default] + ([project] if project != default and loop_paths.PROJECT_BRANCH.match(project) else [])
    return [line for branch in branches for line in effective_rules(ctx, branch)]
