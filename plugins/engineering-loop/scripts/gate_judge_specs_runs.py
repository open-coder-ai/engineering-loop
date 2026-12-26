"""The loop runs and the staging rules of the specs-repo rules of the loop gate's judge."""
import gate_gitargs
import gate_layout2
from gate_once import once
import gate_trust
import loop_paths
import os
import re
from gate_base import (
    BRANCH, COMMIT_LONG_VALUES, COMMIT_VALUES, Named, UNREADABLE, git, head_branch, names,
)
from gate_gitrepo import (
    folder_projects, known, operands, outside_run, short_flags,
)
from gate_judge_specs_names import EXCLUDING


class JudgeSpecsRuns:
    """The loop runs and the staging rules of the specs-repo rules of the loop gate's judge."""

    def specs_runs(self, where, any_branch=False):
        """Return (specs repo, project folder, run folder) for each loop run whose specs repo is the one at where.

        With any_branch, a known repo off a loop branch (a project branch, the default one, a detached HEAD) counts
        too, with no run folder, and a project folder the loop cannot read or that names another repo still counts.
        """
        top = loop_paths.production_root(where)
        if top is None:
            return []
        try:
            saved = loop_paths.load()["projects"].values()
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            saved = []
        roots = {entry.get("root") for entry in saved if isinstance(entry, dict) and entry.get("specs")
                 and os.path.realpath(str(entry["specs"])) == top}
        roots.add(loop_paths.production_root(self.start or where))
        roots.add(loop_paths.production_root(os.environ.get("CLAUDE_PROJECT_DIR") or self.start or where))
        session = loop_paths.production_root(os.environ["CLAUDE_PROJECT_DIR"]) \
            if os.path.isdir(os.environ.get("CLAUDE_PROJECT_DIR") or "") else None
        runs = []
        for root in sorted(root for root in roots if root and root != top):
            branch = BRANCH.match(head_branch(root))
            paths = None
            checkout = gate_layout2.checkout_feature(root)  # a feature's work checkout is that feature's, on any branch
            for read in ((loop_paths.resolve,) if branch else ()) + ((loop_paths.locate,) if any_branch or checkout
                                                                      else ()):
                try:
                    paths = (read(root) if read is loop_paths.resolve else read(root, owners=False)) \
                        if known(root) else None
                    break
                except (loop_paths.NotSet, OSError, ValueError, KeyError, TypeError):
                    paths = None
            if paths and os.path.realpath(paths["specs"]) == top:
                folder = os.path.realpath(paths["folder"])
                if paths.get("layout") == 2 and checkout:
                    if session and root != session:
                        if not any_branch:
                            continue  # another feature's checkout: the call is judged by the session's own checkout
                        branch = None
                    else:
                        branch = Named(checkout)
                elif paths.get("layout") == 2 and branch and session and root != session:
                    if not any_branch:
                        continue
                    branch = None
                if not branch and not any_branch:
                    continue
                runs.append((top, folder, self.run_folder(paths, branch.group(1)) if branch else None))
        return runs

    def state_runs(self, where):
        """Return specs_runs(where, any_branch=True), or, in a recorded folder-mode project (it has no specs repo), the
        folders that may hold state files as (folder, folder, None): state files are judged there as in git mode."""
        return once(("state runs", where, self.start), lambda: self.specs_runs(where, any_branch=True) or [
            (top, top, None) for top in folder_projects(where)])

    def specs_rules(self, word, args, where):
        """Return the findings for staging or committing in the specs repo of a loop run: only the run's own folder."""
        runs = self.specs_runs(where)
        if not runs:
            return []
        top = loop_paths.production_root(where)
        owned = [run for _, project, run in runs if run and gate_layout2.is_layout2(project)]
        found = self.shared_index(word, args, where, owned) + self.specs_allowed(word, args, where, owned)
        if word not in ("add", "commit", "rm", "mv"):
            return found
        if any(token.startswith("--pathspec-from-file") for token in args):
            return found + [f"{UNREADABLE} (a specs repo command takes its paths from a file during a run)."]
        if word == "commit":
            paths = operands(args, COMMIT_VALUES, COMMIT_LONG_VALUES)
            staged = not paths or "--include" in args or "i" in short_flags(args)
            listed = []
            if staged:
                listed = names(git(top, "diff", "--cached", "--name-only", "--no-renames", "-z", check=False))
            if "--all" in args or "a" in short_flags(args):
                listed += names(git(top, "diff", "--name-only", "--no-renames", "-z", check=False))
            chosen = [os.path.join(top, name) for name in listed]
        else:
            paths = operands(args, "", ("--pathspec-from-file", "--chmod"))
            if word == "add" and not paths and gate_gitargs.given(word, args, "all", "update"):
                paths = [top]
            chosen = []
        for token in paths:
            if EXCLUDING.match(token):
                continue
            base = top if token.startswith(":/") else where
            chosen.append(os.path.join(base, re.sub(r"^:(?:/|\(top\))", "", os.path.expanduser(token))))
        for specs, project, run in runs:
            hidden = os.path.join(run, ".run")
            relative = gate_trust.relative(hidden, specs).replace(os.sep, "/")
            for path in dict.fromkeys(os.path.realpath(path) for path in chosen):
                found += outside_run(path, specs, project, run)
                if word == "add" and path == run and os.path.isdir(hidden) and git(
                        top, "check-ignore", "-q", "--", relative + "/x", check=False) is None:
                    found.append(f"specs repo: {relative}/ holds working files, which are never committed. Name the "
                                 "files to stage: spec.md, plan.md, tests-lock.json, verify.md, run-summary.md.")
        return found
