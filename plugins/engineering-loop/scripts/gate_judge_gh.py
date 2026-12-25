"""The gh rules of the loop gate's judge: JudgeGh is built from the mixins of the gate_judge_gh_* modules."""
import gate_has_project
import interpreter
import os
import re
import subprocess
from gate_base import BRACES, DryRun, EXPANSION, GH_VALUE_FLAGS, git, read
from gate_ghwords import api_method, gh_slug
from gate_shell import subcommand
from gate_gitrepo import dry_run_sandbox, known
from gate_judge_gh_api import JudgeGhApi
from gate_judge_gh_rules import JudgeGhRules
from gate_judge_gh_names import (  # noqa: F401
    REVIEW_ENDPOINT, GRAPHQL_REVIEW, MERGE_ENDPOINT, PULL_ENDPOINT, PULL_CREATE, PULL_EDIT, GRAPHQL_UPDATE,
    GRAPHQL_MERGE, GRAPHQL_REF, GRAPHQL_REF_ANY, CONTENTS_ENDPOINT, REF_ENDPOINT, MERGES_ENDPOINT, CHECKS_ENDPOINT,
    GRAPHQL_CHECKS,
)


class JudgeGh(JudgeGhRules, JudgeGhApi):
    """The gh rules of the loop gate's judge."""

    def contain_gh(self, rest, folder):
        """Return what a dry run refuses in a gh command: a pull request opened, edited or merged, or an api write.

        A refusal here ends the judging: the rules after it may ask GitHub, and a dry run asks it nothing.
        """
        index, word = subcommand(rest, GH_VALUE_FLAGS)
        if word not in ("pr", "api") or dry_run_sandbox(folder) is None:
            return []
        args = rest[index + 1:]
        if word == "pr":
            kind = subcommand(args, GH_VALUE_FLAGS)[1]
            return [DryRun(f"gh pr {kind}: a dry run stops before the pull request.")] if kind in (
                "create", "merge", "edit") else []
        method = api_method(args)
        fields = any(re.match(r"^(-f|-F|--field|--raw-field|--input)(=|$)", token) for token in args)
        if (method or ("POST" if fields else "GET")) != "GET":
            return [DryRun("gh api write: a dry run changes nothing on a git host.")]
        return []

    def head_of(self, folder, reference, repo):
        """Return the branch a pull request comes from, asked of gh in the folder; None when gh cannot say."""
        key = (folder, reference, repo)
        if key not in self.heads:
            asked = self.lookup(folder, reference, repo)
            program = interpreter.present("gh")
            command = [program, "pr", "view", asked, "--json", "headRefName", "--jq", ".headRefName"]
            try:
                if asked is None or program is None:
                    self.heads[key] = None
                    return None
                result = subprocess.run(command + (["-R", repo] if repo else []), cwd=folder, capture_output=True,
                                        text=True, encoding="utf-8", errors="replace", check=False, timeout=10)
                self.heads[key] = result.stdout.strip() or None if result.returncode == 0 else None
            except (OSError, subprocess.SubprocessError):
                self.heads[key] = None
        return self.heads[key]

    def base_of(self, folder, reference, repo):
        """Return the branch a pull request goes into, asked of gh in the folder; None when gh cannot say."""
        asked = self.lookup(folder, reference, repo)
        program = interpreter.present("gh")
        if asked is None or program is None:
            return None
        command = [program, "pr", "view"] + ([asked] if asked else []) + ["--json", "baseRefName", "--jq",
                                                                        ".baseRefName"]
        try:
            result = subprocess.run(command + (["-R", repo] if repo else []), cwd=folder, capture_output=True,
                                    text=True, encoding="utf-8", errors="replace", check=False, timeout=10)
        except (OSError, subprocess.SubprocessError):
            return None
        return result.stdout.strip() or None if result.returncode == 0 else None

    def project_mode(self, where):
        """Say whether the project branch rule holds in a folder: a repo the loop knows or a dry run holds, with a
        project in it (gate_has_project.project_mode); read once for each hook call."""
        key = os.path.realpath(where)
        if key not in self.modes:
            self.modes[key] = os.path.isdir(where) and (known(where) or dry_run_sandbox(where) is not None) \
                and gate_has_project.project_mode(where, git)
        return self.modes[key]

    def project_gh(self, rest, folder, text):
        """Return the project branch rule's refusals for a gh command, by its words as typed (gate_project_gh): in
        the known repo its -R names, else the folder it runs in, else the session's own known repo."""
        index, word = subcommand(rest, GH_VALUE_FLAGS)
        if word is None or word in self.gh_aliases or EXPANSION.search(word) or BRACES.search(word):
            return []
        slug = gh_slug(rest)
        home = self.repo_home(slug, folder) if slug else None
        roots = [] if home or known(folder) or dry_run_sandbox(folder) is not None else self.known_roots(folder)
        where = home or (roots[0] if roots else folder)
        if not self.project_mode(where):
            return []
        source = self.source or text
        before = source[:source.find(text)] if text and text in source else source
        wire = gate_has_project.load("gate_project_wire")
        return wire.gh_found(word, rest[index + 1:], where, self.project, self.switched,
                                          wire.reader(folder, before, read))
