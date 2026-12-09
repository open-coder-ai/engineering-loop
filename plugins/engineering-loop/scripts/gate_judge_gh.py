"""The gh rules of the loop gate's judge."""
import gate_options
import gate_project_wire
import json
import loop_paths
import os
import re
import shutil
import subprocess
from gate_base import (
    ALIAS_DEPTH, BRACES, BRANCH, DryRun, EXPANSION, GH_VALUE_FLAGS, LOOP_REF, UNREADABLE, git, head_branch, read,
)
from gate_ghwords import (
    APPROVE_REFUSAL, CHECKS_REFUSAL, REVIEW_REFUSAL, api_bases, api_method, api_path, api_values, approves,
    edit_target, gh_repo, gh_slug, is_graphql, merge_operand, merge_target, pr_base,
)
from gate_shell import subcommand, words
from gate_gitrepo import default_names, dry_run_sandbox, known, named_elsewhere, stuck_refusal, stuck_repo
from gate_gitrefs import named_branches
from gate_rules import rule_default_merge


REVIEW_ENDPOINT = re.compile(r"pulls/[^/\s]+/reviews\b")


GRAPHQL_REVIEW = re.compile(r"\b(?:addPullRequestReview|submitPullRequestReview)\b")


MERGE_ENDPOINT = re.compile(r"pulls/[^/\s]+/merge\b")


PULL_ENDPOINT = re.compile(r"repos/([^/\s]+/[^/\s]+)/pulls/(\d+)/merge\b")


PULL_CREATE = re.compile(r"repos/[^/\s]+/[^/\s]+/pulls/?(?:\?\S*)?$")


PULL_EDIT = re.compile(r"repos/([^/\s]+/[^/\s]+)/pulls/(\d+)(?:\?\S*)?$")


GRAPHQL_UPDATE = re.compile(r"updatePullRequest\b")


GRAPHQL_MERGE = re.compile(r"mergePullRequest|enablePullRequestAutoMerge|enqueuePullRequest")


GRAPHQL_REF = re.compile(r"\b(?:updateRef|createRef|mergeBranch|createCommitOnBranch)\b")


GRAPHQL_REF_ANY = re.compile(r"\b(?:updateRefs?|deleteRef)\b")


CONTENTS_ENDPOINT = re.compile(r"repos/[^/\s]+/[^/\s]+/contents/[^\s?]+(?:\?(\S*))?$")


REF_ENDPOINT = re.compile(r"repos/[^/\s]+/[^/\s]+/git/refs(?:/heads/([^\s?]+))?(?:\?\S*)?$")


MERGES_ENDPOINT = re.compile(r"repos/[^/\s]+/[^/\s]+/merges(?:\?\S*)?$")


CHECKS_ENDPOINT = re.compile(r"repos/[^/\s]+/[^/\s]+/(?:statuses/|check-runs(?:[/?]|$)|check-suites(?:[/?]|$))")


GRAPHQL_CHECKS = re.compile(r"\b(?:(?:un)?resolveReviewThread|resolvePullRequestReviewThread|createCheckRun|"
                            r"updateCheckRun|createCheckSuite|updateCheckSuitePreferences|rerequestCheckSuite)\b")


class JudgeGh:
    """The gh rules of the loop gate's judge."""

    def contain_gh(self, rest, folder):
        """Return what a dry run refuses in a gh command: a pull request, or an api call that writes."""
        index, word = subcommand(rest, GH_VALUE_FLAGS)
        if word not in ("pr", "api") or dry_run_sandbox(folder) is None:
            return []
        args = rest[index + 1:]
        if word == "pr":
            kind = subcommand(args, GH_VALUE_FLAGS)[1]
            return [DryRun(f"gh pr {kind}: a dry run stops before the pull request.")] if kind in (
                "create", "merge") else []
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
            program = shutil.which("gh")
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
        program = shutil.which("gh")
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

    def pull_request(self, event, folder, text, branches, reference, repo, base=None):
        """Return the findings for a pull request, or a merge, judged against the branch it is about.

        base is every base branch a pull request create or edit names; a merge's base is asked of gh when needed.
        """
        other = named_elsewhere(folder, branches)
        if other:
            return [f"{other} is not the branch checked out here. Run it from the branch, so it can be checked."]
        found, head = [], None
        if reference and known(folder):
            local = LOOP_REF.match(reference)
            head = local.group(1) if local else None if reference == "?" else self.head_of(folder, reference, repo)
            current = head_branch(folder)
            if head is None:
                found.append("the gate could not find which branch this pull request is. Run gh pr merge from its "
                             "branch, name it by its number, or check that gh can reach it. A URL or branch name from "
                             "the command is not looked up unless it is the origin's own.")
            elif BRANCH.match(head) and head != current:
                return [f"{head} is not the branch checked out here. Run it from the branch, so it can be checked."]
            elif event == "base" and not BRANCH.match(head):
                return []
        if event == "merge" and known(folder):
            if not reference:
                head = head_branch(folder) or None
            if head and not BRANCH.match(head):
                found += rule_default_merge(folder, None if reference == "?" else self.base_of(folder, reference, repo))
        if event in ("pr", "base"):
            target = base
        else:
            def target():
                """Ask gh which branch the pull request being merged goes into."""
                return None if reference == "?" else self.base_of(folder, reference, repo)
        return found + self.verdict(event, folder, text, target)

    def gh(self, rest, folder, text, depth=0, hops=0):
        """Return the findings for a gh command: a dry run's containment, then the loop's rules.

        A gh api call's words are read once as gh reads them, and every rule reads that one form.
        """
        if stuck_repo(folder):
            return [stuck_refusal(stuck_repo(folder))]
        index, word = subcommand(rest, GH_VALUE_FLAGS)
        moved = self.project_gh(rest, folder, text)
        if word == "api":
            after, self.unseen_files = self.api_words(rest[index + 1:], folder, text)
            rest = [*rest[:index + 1], *after]
        return moved + self.contain_gh(rest, folder) + self.gh_rules(rest, folder, text, depth, hops)

    def project_mode(self, where):
        """Say whether the project branch rule holds in a folder: a repo the loop knows or a dry run holds, with a
        project in it (gate_project_wire.project_mode); read once for each hook call."""
        key = os.path.realpath(where)
        if key not in self.modes:
            self.modes[key] = os.path.isdir(where) and (known(where) or dry_run_sandbox(where) is not None) \
                and gate_project_wire.project_mode(where, git)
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
        return gate_project_wire.gh_found(word, rest[index + 1:], where, self.project, self.switched,
                                          gate_project_wire.reader(folder, before, read))

    def api_words(self, args, folder, text):
        """Return (gh api's words in one spelling, the files it reads that the gate cannot read now).

        Each flag comes back as --name value (--method, --field, --raw-field, --input), the operands after them;
        a --field key=@file takes the file's text as gh does. A file that is stdin, missing, or named earlier in the
        same command (so it may be written before gh reads it) cannot be read now.
        """
        options, operands = gate_options.gh_api(args)
        source = self.source or text
        before = source[:source.find(text)] if text and text in source else source
        out, unseen = [], []
        for name, value in options:
            key, _, raw = (value or "").partition("=")
            named = value if name == "input" else raw[1:] if name == "field" and raw.startswith("@") else None
            if named is not None:
                try:
                    content = None if named in ("", "-") or named in before else read(
                        os.path.join(folder, os.path.expanduser(named)))
                except ValueError:
                    content = None
                if content is None:
                    unseen.append(named)
                elif name == "field":
                    value = f"{key}={content.strip()}"
            out += [f"--{name}"] + ([] if value is None else [value])
        out, operands = self.placeholders(out, operands, folder, unseen)
        return out + ["--"] + operands if any(word.startswith("-") for word in operands) else out + operands, unseen

    @staticmethod
    def placeholders(out, operands, folder, unseen):
        """Return (flags, operands) with {owner}, {repo} and {branch} filled as gh fills them, in the endpoint and in
        a --field value: from GH_REPO or origin, and the branch checked out. One the gate cannot fill is unseen."""
        if not any(re.search(r"\{(?:owner|repo|branch)\}", word) for word in out + operands):
            return out, operands
        named = os.environ.get("GH_REPO") or (git(folder, "remote", "get-url", "origin", check=False) or "").strip()
        found = re.search(r"([^/:]+)/([^/:]+?)(?:\.git)?/?$", named)
        branch = head_branch(folder)
        values = {"owner": found.group(1) if found else None, "repo": found.group(2) if found else None,
                  "branch": branch or None}

        def fill(word):
            for key, value in values.items():
                if "{" + key + "}" in word:
                    if value is None:
                        unseen.append("{" + key + "}")
                    else:
                        word = word.replace("{" + key + "}", value)
            return word
        fields = [fill(word) if at and out[at - 1] == "--field" else word for at, word in enumerate(out)]
        return fields, [fill(word) for word in operands]

    def gh_rules(self, rest, folder, text, depth=0, hops=0):
        """Return the findings for a gh command that opens or merges a pull request."""
        index, word = subcommand(rest, GH_VALUE_FLAGS)
        after, repo = rest[index + 1:], gh_repo(rest)
        if word is None:
            return []
        if EXPANSION.search(word) or BRACES.search(word):
            return self.unreadable(folder, "gh's subcommand is built at run time")
        if word == "alias":
            at, kind = subcommand(after, GH_VALUE_FLAGS)
            named = [token for token in after[at + 1:] if not token.startswith("-")]
            if kind == "set" and len(named) >= 2:
                self.gh_aliases[named[0]] = (named[1], any(token in ("-s", "--shell") for token in after))
            if kind in ("set", "import", "delete") and known(folder):
                return [f"gh alias {kind} changes what later gh commands mean, where the gate cannot follow. Only a "
                        "person sets gh aliases."]
            return []
        if word == "config":
            kind = subcommand(after, GH_VALUE_FLAGS)[1]
            if kind == "set" and known(folder):
                return ["gh config set changes how later gh commands run, where the gate cannot follow. Only a person "
                        "changes gh's settings."]
            return []
        if word in self.gh_aliases:
            expansion, shell = self.gh_aliases[word]
            if hops >= ALIAS_DEPTH:
                return self.unreadable(folder, "gh aliases nest too deep")
            if shell:
                return self.run(expansion, folder, depth, hops + 1)
            return self.gh(words(expansion) + after, folder, text, depth, hops + 1)
        cwd, slug = folder, gh_slug(rest)
        home = self.repo_home(slug, folder) if slug else None
        if home and loop_paths.production_root(folder) != home:
            folder = home
        if word == "pr":
            at, kind = subcommand(after, GH_VALUE_FLAGS)
            if kind is not None and (EXPANSION.search(kind) or BRACES.search(kind)):
                return self.unreadable(folder, "gh's subcommand is built at run time")
            if kind == "review" and approves(after[at + 1:]):
                return [APPROVE_REFUSAL]
            if kind == "edit" and pr_base(after[at + 1:]):
                args = after[at + 1:]
                reference = edit_target(args)
                return self.lost_folder(folder, "gh pr edit") + self.pull_request(
                    "base", folder, text, named_branches("edit", args), reference, repo, pr_base(args))
            if kind in ("create", "merge"):
                lost = self.lost_folder(folder, f"gh pr {kind}")
                args = after[at + 1:]
                if kind == "create":
                    named = [name for name in named_branches("create", args)
                             if not name.startswith("project/") or known(folder)]
                    return lost + self.pull_request("pr", folder, text, named, None, repo, pr_base(args))
                operand = merge_operand(args)
                named = merge_target(args) or (None if not operand or LOOP_REF.match(operand) else operand)
                return lost + self.pull_request("merge", folder, text, named_branches("merge", args), named, repo)
        if word == "api":
            blob = " ".join(after) + " " + " ".join(self.query_files(after, cwd))
            graph = is_graphql(after)
            if graph and self.guarded(folder) and self.unseen_query(after):
                return [f"{UNREADABLE} (a GraphQL call takes its query from stdin or a command substitution)."]
            if self.approves_by_api(after, blob, cwd):
                return [APPROVE_REFUSAL]
            if self.reviews_by_api(after, blob):
                return [REVIEW_REFUSAL]
            if graph and GRAPHQL_MERGE.search(blob):
                return self.graphql_merge(folder)
            if graph and GRAPHQL_REF_ANY.search(blob):
                return ["default-merge: GraphQL updateRef, updateRefs and deleteRef take an opaque ref id, so the gate "
                        "cannot tell which branch they move. Only a person moves branches that way."]
            if graph and GRAPHQL_REF.search(blob) and self.guarded(folder) and self.names_default(blob, folder):
                return ["default-merge: this GraphQL call writes a ref of the default branch. Only a person changes "
                        "or merges into it."]
            if graph and GRAPHQL_CHECKS.search(blob) and self.guarded(folder):
                return [CHECKS_REFUSAL]
            if graph and GRAPHQL_UPDATE.search(blob) and "baseRefName" in blob:
                return self.unreadable(folder, "a GraphQL update changes a pull request's base branch")
            method = api_method(after)
            fields = any(re.match(r"^(-f|-F|--field|--raw-field|--input)(=|$)", token) for token in after)
            written = (method or ("POST" if fields else "GET")) != "GET"
            if written and known(folder):
                found = self.default_api_write(after, folder, method, cwd)
                if found:
                    return found
            if written and known(folder) and any(CHECKS_ENDPOINT.search(api_path(token)) for token in after):
                return [CHECKS_REFUSAL]
            moved = self.remote_branch_write(after, folder, method or "POST", cwd) if written and known(folder) else ""
            if moved:
                return [f"default-merge: gh api {moved}, which rewrites branches on the remote. Only a person does "
                        "that."]
            endpoints = (MERGE_ENDPOINT, REF_ENDPOINT, MERGES_ENDPOINT, CONTENTS_ENDPOINT, PULL_CREATE, PULL_EDIT,
                         REVIEW_ENDPOINT)
            judged = graph or written and any(pattern.search(api_path(token)) for pattern in endpoints
                                              for token in after)
            if self.unseen_files and judged and self.guarded(folder):
                return [f"{UNREADABLE} (gh api reads {self.unseen_files[0]}, which the gate cannot read now: stdin, "
                        "a file that is missing, or one the same command may write first)."]
            if (method or ("POST" if fields else "GET")) == "POST" and any(
                    PULL_CREATE.search(api_path(t)) for t in after):
                files, heads = self.query_files(after, cwd), []
                for value in api_values(after, files, "head"):
                    heads += named_branches("create", ["--head", value.rpartition(":")[2]])
                heads = [name for name in heads if not name.startswith("project/") or known(folder)]
                return self.lost_folder(folder, "gh api") + self.pull_request(
                    "pr", folder, text, heads, None, repo, api_bases(after, files))
            if method == "PUT" and any(MERGE_ENDPOINT.search(api_path(token)) for token in after):
                found = next((PULL_ENDPOINT.search(api_path(t)) for t in after if PULL_ENDPOINT.search(api_path(t))),
                             None)
                reference, where = (found.group(2), found.group(1)) if found else ("?", repo)
                lost = self.lost_folder(folder, "gh api")
                return lost + self.pull_request("merge", folder, text, [], reference, where)
            edited = next((PULL_EDIT.search(api_path(t)) for t in after if PULL_EDIT.search(api_path(t))), None)
            bases = api_bases(after, self.query_files(after, cwd)) if edited and method != "GET" else []
            if bases:
                return self.lost_folder(folder, "gh api") + self.pull_request(
                    "base", folder, text, [], edited.group(2), edited.group(1), bases)
        return []

    def approves_by_api(self, args, blob, folder):
        """Say whether a gh api call writes a pull request review that approves, or whose body cannot be read."""
        if is_graphql(args):
            return bool(GRAPHQL_REVIEW.search(blob) and re.search(r"\bAPPROVE\b", blob))
        if not any(REVIEW_ENDPOINT.search(api_path(token)) for token in args):
            return False
        files = self.query_files(args, folder)
        if any(value.upper() == "APPROVE" for value in api_values(args, files, "event")):
            return True
        return any(token == "--input" and args[at + 1:at + 2] == ["-"] for at, token in enumerate(args))

    @staticmethod
    def reviews_by_api(args, blob):
        """Say whether a gh api call writes a pull request review (an endpoint write, or a GraphQL review mutation)."""
        if is_graphql(args):
            return bool(GRAPHQL_REVIEW.search(blob))
        if not any(REVIEW_ENDPOINT.search(api_path(token)) for token in args):
            return False
        method = api_method(args)
        fields = any(re.match(r"^(-f|-F|--field|--raw-field|--input)(=|$)", token) for token in args)
        body = any(re.match(r"^--input(=|$)", token) for token in args)
        return body or method not in (None, "GET") or method is None and fields

    @staticmethod
    def names_default(text, folder):
        """Say whether a text names the default branch as a whole word, with or without refs/heads/."""
        bare = text.replace("refs/heads/", "")
        return any(re.search(rf"(?<![\w./-]){re.escape(name)}(?![\w./-])", bare) for name in default_names(folder))

    def default_api_write(self, args, folder, method=None, cwd=None):
        """Return the refusal for a gh api write that moves a ref of, or merges into, the default branch."""
        files = self.query_files(args, cwd or folder)
        names = default_names(folder)
        for token in (api_path(token) for token in args):
            contents = CONTENTS_ENDPOINT.search(token) if method in ("PUT", "DELETE") else None
            if contents:
                queried = re.findall(r"(?:^|&)branch=([^&]*)", contents.group(1) or "")
                named = api_values(args, files, "branch") + queried
                if not named or any(name in names for name in named):
                    return ["default-merge: this gh api contents write commits to the default branch (or names no "
                            "branch, which GitHub reads as the default). Only a person changes it."]
                continue
            ref, merges = REF_ENDPOINT.search(token), MERGES_ENDPOINT.search(token)
            if ref and ref.group(1):
                targets = [ref.group(1)]
            elif ref:
                targets = [re.sub(r"^refs/heads/", "", value) for value in api_values(args, files, "ref")]
            elif merges:
                targets = api_values(args, files, "base")
            else:
                continue
            if any(name in names for name in targets):
                return ["default-merge: this gh api call writes the default branch. Only a person changes or merges "
                        "into it."]
        return []

    def remote_branch_write(self, args, folder, method, cwd):
        """Return what a gh api write does to the remote's branches when it rewrites them, else "": a forced ref
        update (any branch), a branch rename, a removed branch protection, a new default branch, or a merge-upstream
        into the default branch."""
        files = self.query_files(args, cwd)
        bodies = []
        for text in files:
            try:
                body = json.loads(text)
            except ValueError:
                continue
            bodies += [body] if isinstance(body, dict) else []
        for path in (api_path(token) for token in args):
            if REF_ENDPOINT.search(path) and method == "PATCH" and (
                    any(value.lower() == "true" for value in api_values(args, files, "force"))
                    or any(body.get("force") is True for body in bodies)):
                return "forces a ref update"
            if re.search(r"^repos/[^/]+/[^/]+/branches/[^/?]+/rename(?:\?|$)", path) and method == "POST":
                return "renames a branch"
            if re.search(r"^repos/[^/]+/[^/]+/branches/[^/?]+/protection(?:[/?]|$)", path) and method == "DELETE":
                return "removes a branch protection"
            if re.search(r"^repos/[^/]+/[^/?]+(?:\?|$)", path) and method == "PATCH" and (
                    api_values(args, files, "default_branch") or any("default_branch" in body for body in bodies)):
                return "sets the default branch"
            if re.search(r"^repos/[^/]+/[^/]+/merge-upstream(?:\?|$)", path) and method == "POST":
                named = api_values(args, files, "branch")
                if not named or any(name in default_names(folder) for name in named):
                    return "merges upstream into the default branch"
        return ""

    @staticmethod
    def unseen_query(args):
        """Say whether a gh api call takes its body from stdin (--input -, name=@-) or from $(...) or backticks."""
        stdin = any(token in ("--input=-", "--input") and (token.endswith("-") or args[at + 1:at + 2] == ["-"])
                    for at, token in enumerate(args)) or any(re.match(r"^\w+=@-$", token) for token in args)
        return stdin or any(re.search(r"\$\(|`", token) or token.endswith("$") for token in args)

    @staticmethod
    def query_files(args, folder):
        """Return the text of each file a gh api command reads its fields or body from (name=@file, --input file)."""
        names = [token.split("=@", 1)[1] for token in args if re.match(r"^\w+=@.", token)]
        names += [args[i + 1] for i, token in enumerate(args[:-1]) if token == "--input"]
        texts = [read(os.path.join(folder, os.path.expanduser(name))) or "" for name in names]
        decoded = []
        for text in texts:
            try:
                decoded.append(json.dumps(json.loads(text), ensure_ascii=False))
            except ValueError:
                pass
        return texts + decoded

    def graphql_merge(self, folder):
        """Return the refusal for a GraphQL merge where the loop judges: it names its pull request by an opaque id."""
        if self.guarded(folder):
            return [f"{UNREADABLE} (a GraphQL merge names its pull request by an id the gate cannot tie to a branch)."]
        return []
