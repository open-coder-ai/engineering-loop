"""The gh rules of the loop gate's judge: gh commands and pull requests."""
import gate_judge_lean
import gate_folders
import gate_ghleaks
import gate_layout2
import gate_pr_text
import loop_paths
import os
import re
from gate_base import ALIAS_DEPTH, BRACES, BRANCH, EXPANSION, GH_VALUE_FLAGS, LOOP_REF, UNREADABLE, head_branch
from gate_ghwords import (
    APPROVE_REFUSAL, CHECKS_REFUSAL, REVIEW_REFUSAL, api_bases, api_method, api_path, api_values, approves,
    edit_target, gh_repo, gh_slug, is_graphql, merge_operand, merge_target, pr_base,
)
from gate_shell import subcommand, words
from gate_gitrepo import known, named_elsewhere, stuck_refusal, stuck_repo
from gate_gitrefs import named_branches
from gate_ghwrites import api_refusal, issue_refusal, pr_refusal
from gate_rules import rule_default_merge
from gate_judge_gh_names import (
    REVIEW_ENDPOINT, MERGE_ENDPOINT, PULL_ENDPOINT, PULL_CREATE, PULL_EDIT, GRAPHQL_UPDATE, GRAPHQL_MERGE,
    GRAPHQL_REF, GRAPHQL_REF_ANY, CONTENTS_ENDPOINT, REF_ENDPOINT, MERGES_ENDPOINT, CHECKS_ENDPOINT, GRAPHQL_CHECKS,
)


SPECS_CREATE_REFUSAL = ("specs repo: gh repo create --source adds a remote to a specs repo (and --push sends it), "
                        "which an agent may not do by hand either. Only a person adds the specs remote.")


class JudgeGhRules:
    """The gh rules of the loop gate's judge: gh commands and pull requests."""

    def gh(self, rest, folder, text, depth=0, hops=0):
        """Return the findings for a gh command: a dry run's containment, then the loop's rules.

        A gh api call's words are read once as gh reads them, and every rule reads that one form.
        """
        if stuck_repo(folder):
            return [stuck_refusal(stuck_repo(folder))]
        index, word = subcommand(rest, GH_VALUE_FLAGS)
        moved = self.project_gh(rest, folder, text)
        if word == "api":
            named = gate_ghleaks.api_files(rest[index + 1:]) if self.guarded(folder) else []  # before @files are read
            if named:
                return named
            after, self.unseen_files = self.api_words(rest[index + 1:], folder, text)
            rest = [*rest[:index + 1], *after]
        return moved + self.contain_gh(rest, folder) + self.gh_rules(rest, folder, text, depth, hops)

    def repo_create(self, args, folder):
        """Return the refusal for gh repo create --source naming a specs repo: gh adds the new repo as a remote there
        (--remote names it) and --push sends the specs repo's branch, which `git remote add` and `git push` do not
        allow an agent either. Without --source nothing local changes. A source built at run time is unreadable."""
        source = None
        for at, token in enumerate(args):
            flag, equals, value = token.partition("=")
            if flag in ("--source", "-s") and equals:
                source = value
            elif re.match(r"^-s.", token) and not token.startswith("--"):
                source = token[2:]
            elif token in ("--source", "-s") and at + 1 < len(args):
                source = args[at + 1]
        if source is None:
            return []
        if EXPANSION.search(source) or BRACES.search(source):
            return self.unreadable(folder, "gh repo create --source names a folder built at run time")
        place = os.path.realpath(os.path.join(folder, os.path.expanduser(source)))
        if gate_layout2.is_specs_repo(place, gate_folders.known_specs()):
            return [SPECS_CREATE_REFUSAL]
        return []

    def gh_leaks(self, word, after, folder):
        """Return the refusal for a gh command that sends something out, judged in the repo its -R or folder names."""
        slug = gh_slug([word, *after])
        folder = self.repo_home(slug, folder) or folder if slug else folder
        if not self.guarded(folder):
            return []
        read = after + (self.query_files(after, folder) if word == "api" else [])
        return gate_ghleaks.refusal(word, after, folder, " ".join(read))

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
        leaked = self.gh_leaks(word, after, folder)
        if leaked:
            return leaked
        if word == "repo" and subcommand(after, GH_VALUE_FLAGS)[1] == "create":
            return self.repo_create(after, folder)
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
        judged_here = self.guarded(folder)  # the writes no agent makes are refused only where the loop works
        if word == "pr":
            at, kind = subcommand(after, GH_VALUE_FLAGS)
            if kind is not None and (EXPANSION.search(kind) or BRACES.search(kind)):
                return self.unreadable(folder, "gh's subcommand is built at run time")
            if kind == "review" and approves(after[at + 1:]):
                return [APPROVE_REFUSAL]
            refused = pr_refusal(kind, after[at + 1:]) if judged_here else []
            if kind in ("create", "edit") and judged_here:
                refused = refused + gate_pr_text.findings(after[at + 1:], cwd, self.source or text) \
                    + gate_judge_lean.body_findings(folder, kind, after[at + 1:], cwd, self.source or text)
            if kind == "edit" and pr_base(after[at + 1:]):  # the base rules say more; both are said
                args = after[at + 1:]
                reference = edit_target(args)
                return self.lost_folder(folder, "gh pr edit") + self.pull_request(
                    "base", folder, text, named_branches("edit", args), reference, repo, pr_base(args)) + refused
            if refused:
                return refused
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
        if word == "issue":
            kind = subcommand(after, GH_VALUE_FLAGS)[1]
            if kind is not None and (EXPANSION.search(kind) or BRACES.search(kind)):
                return self.unreadable(folder, "gh's subcommand is built at run time")
            return issue_refusal(kind) if judged_here else []
        if word == "api":
            blob = " ".join(after) + " " + " ".join(self.query_files(after, cwd))
            graph = is_graphql(after)
            if graph and self.guarded(folder) and self.unseen_query(after):
                return [f"{UNREADABLE} (a GraphQL call takes its query from stdin or a command substitution)."]
            if self.guarded(folder) and self.unread_words(after, folder):
                return self.unread_words(after, folder)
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
            if written and gate_judge_lean.api_findings(folder, after, blob):
                return gate_judge_lean.api_findings(folder, after, blob)
            refused = (api_refusal(after, graph, blob) if judged_here else []) or (
                self.graphql_writes(after, folder, text, cwd, repo) if graph and judged_here else [])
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
                    "base", folder, text, [], edited.group(2), edited.group(1), bases) + refused
            return refused
        return []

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
