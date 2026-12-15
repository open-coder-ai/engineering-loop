"""The gh api rules of the loop gate's judge: how a gh api call is read and judged."""
import gate_graphql_read
import gate_options
import json
import os
import re
from gate_base import EXPANSION, UNREADABLE, git, head_branch, read
from gate_ghwords import api_method, api_path, api_values, is_graphql
from gate_gitrefs import named_branches
from gate_gitrepo import default_names, known
from gate_project_names import Unread
from gate_judge_gh_names import (
    REVIEW_ENDPOINT, GRAPHQL_REVIEW, CONTENTS_ENDPOINT, REF_ENDPOINT, MERGES_ENDPOINT, MERGE_ENDPOINT)

GRAPHQL_ANY = ("A gh api graphql mutation ({name}) is refused: no skill or script of the loop makes one, and the gate "
               "cannot tell what most of them write. A person does that; say what is needed in your report. Reading "
               "(a query) is fine.")


class JudgeGhApi:
    """The gh api rules of the loop gate's judge: how a gh api call is read and judged."""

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

    def graphql_writes(self, args, folder, text, cwd, repo):
        """Return the refusals for a GraphQL call's mutations: any root field but createPullRequest is refused, and
        a createPullRequest is judged as a POST to pulls is, by the head and base it writes out."""
        queries = api_values(args, self.query_files(args, cwd), "query")
        try:
            fields = [root for query in queries for root in gate_graphql_read.roots(query)]
        except Unread as error:
            return [f"{UNREADABLE} ({error})."]
        other = [name for name, _ in fields if name != "createPullRequest"]
        if other:
            return [GRAPHQL_ANY.format(name=other[0])]
        heads, bases = [], []
        for _, given in fields:
            head, base = (gate_graphql_read.literals(given, name) for name in ("headRefName", "baseRefName"))
            if len(head) != 1 or len(base) != 1 or None in head + base:
                return [f"{UNREADABLE} (a GraphQL createPullRequest whose head or base branch is not written out)."]
            heads, bases = heads + head, bases + base
        named = [name for value in heads for name in named_branches("create", ["--head", value.rpartition(":")[2]])]
        named = [name for name in named if not name.startswith("project/") or known(folder)]
        return (self.lost_folder(folder, "gh api") + self.pull_request("pr", folder, text, named, None, repo, bases)
                ) if fields else []

    def unread_words(self, args, folder):
        """Return the refusal for a gh api call, where the loop judges, whose method, GraphQL text or (when it is not
        a GET) endpoint is a variable or a substitution: the three words that decide which rule applies."""
        if not self.guarded(folder):
            return []
        operands = gate_options.gh_api(args)[1]
        method = api_method(args)
        fields = any(re.match(r"^(-f|-F|--field|--raw-field|--input)(=|$)", token) for token in args)
        written = (method or ("POST" if fields else "GET")) != "GET"
        if method and EXPANSION.search(method):
            word = "its method"
        elif is_graphql(args) and any(gate_graphql_read.shell_expansion(query) for query in api_values(
                args, [], "query")):
            word = "its GraphQL text"
        elif written and operands and EXPANSION.search(operands[0]) and not MERGE_ENDPOINT.search(operands[0]):
            word = "its endpoint"
        else:
            return []
        return [f"{UNREADABLE} (gh api takes {word} from a variable or a substitution)."]
