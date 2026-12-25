"""Ignored build output a test needs and a clean copy lacks: read from the failure's own text, built there, or said."""
import os
import re

import lean_facts_origin as origin
import lean_facts_red as red
from gate_base import secret_paths
from lean_facts_new import label
from lean_facts_points import matches
from loop_md import clean_text
from onboard_detect import build_command
from onboard_rules import settings_commands

BUILD = ("Build",)
UNBUILT = "the tests that did not build"  # go's root folder and cargo's build have no name of their own
MISSING = (*red.MODULES, *red.FILES, r"pattern ([^\s:]+): no matching files found",
           r"couldn't read [`'\"]?([^`'\":\n]+)")
MEMBER = re.compile(r"cannot import name '(\w+)' from '([\w.]+)'")
ENDINGS = ("", ".py", ".js", ".ts", ".json", ".mjs", ".cjs", ".jsx", ".tsx", "/index.js", "/index.ts", "/__init__.py")
# only a folder or generated code is named; an ignored data file may be private and is only counted, as before
CODE = re.compile(r"\.(py|pyi|[cm]?[jt]sx?|go|rs|java|kt|rb|php|cs|swift|css|html|wasm)$")


def wanted(text):
    """Return, each as its path's parts, what a failure's text says is not there."""
    text, found = text[-red.READ:], []
    for name, module in MEMBER.findall(text):
        found.append([*module.split("."), name])
    for pattern in MISSING:
        for path in re.findall(pattern, text):
            parts = [part for part in re.split(r"[\\/]", path) if part not in ("", ".", "..")]
            found += [parts, path.split(".")] if len(parts) == 1 else [parts]
    return [parts for parts in found if parts and all(parts)]


def there(root, parts):
    """Say whether a path is there, with one of the endings an import leaves out."""
    return any(os.path.lexists(os.path.join(root, *parts) + ending) for ending in ENDINGS)


def lacking(text, repo, tree, names):
    """Return the ignored folder or file of the repository a failure needed and the copy does not have, or "".

    `names`: what git ignores there; it counts only when the person's folder really holds what was looked for."""
    for parts in wanted(text):
        parts = parts[:next((at for at, part in enumerate(parts) if set("*?[") & set(part)), len(parts))]
        for name in names:
            own = name.rstrip("/").split("/")
            for at, part in enumerate(parts):
                last = at == len(parts) - 1 and os.path.splitext(own[-1])[0] == part and not name.endswith("/")
                inside = own if last else [*own, *parts[at + 1:]]
                if (part == own[-1] or last) and there(repo, inside) and not there(tree, inside):
                    return "/".join(inside) if os.path.lexists(os.path.join(tree, *own)) else name
    return ""


def named(repo):
    """Return the ignored folders and code files of the repository that may be named, no secret-named one."""
    found = [name for name in origin.ignored(repo, built=True) if name.endswith("/") or CODE.search(name)]
    secret = set(secret_paths(found))
    return [name for name in found if name not in secret]


def file_of(key, tree):
    """Return the test file a load error is about: a runner may name it as a module."""
    path = key.replace(".", "/") + ".py"
    return path if os.path.isfile(os.path.join(tree, path)) else key


class Build:
    """The settings file's build command: run in a copy once a test there needed what git ignores."""

    def __init__(self, repo, settings):
        self.repo, self.commands = repo, settings_commands(settings, BUILD)
        self.names, self.needed, self.failed, self.done = None, False, "", set()

    def lacks(self, run, tree):
        """Return {test or file: the ignored thing it needed} for what one run in a copy could not do."""
        if run["end"] != "fail":
            return {}
        texts = {label(one): one["err"] for one in run["tests"] if one["status"] == "fail"}
        texts.update({file_of(key, tree): err for key, err in run["loads"].items()})
        if not run["read"]:
            texts = {f"`{run['line']}`": run["out"]}
        if self.names is None:
            self.names = named(self.repo) if any(map(wanted, texts.values())) else None
        found = {name: lacking(text, self.repo, tree, self.names or ()) for name, text in texts.items()}
        return {name: need for name, need in found.items() if need}

    def make(self, copies, tree):
        """Build in a copy, once; say whether that was done now and went well."""
        if not self.commands or tree in self.done:
            return False
        self.needed = True
        self.done.add(tree)
        for command in self.commands:
            result = copies.once(tree, command, "the build", tests=False)
            if result["end"] != "pass":
                self.failed = f"`{command}`: {result['why']}"
                return False
        return True


def needs_of(suite):
    """Return what the runs of one suite lacked: {test or file: the ignored thing}."""
    return {name: need for run in suite.runs for name, need in run.get("lacks", {}).items()}


def about(key, name):
    """Say whether what lacked something is the test a point names, its file, or go's folder or cargo's whole build."""
    file, _, chain = name.partition("::")
    built = file.endswith(".go") and key == os.path.dirname(file) or file.endswith(".rs") and not key
    return built or key in (file, name) or key.endswith("/" + file) or (
        "::" in key and matches(key, {"file": file, "path": [], "name": chain}))


def points_said(rows, needs):
    """Say of a point whose named test could not run what the clean copy lacks, not that there is no such test."""
    for row in rows:
        for name in row["tests"] if row["state"] == "not-shown" else ():
            if need := next((need for key, need in needs.items() if about(key, name)), ""):
                row["why"] = f"{name}: it can't run on a clean copy, which lacks {need}"
                break


def leave_out(old, before):
    """Take the old tests that lacked something out of those failing already, and say it where none could run."""
    needs = needs_of(before)

    def lacked(name):
        """A file that did not load may be named as its module: it is the same file."""
        return name in needs or name.replace(".", "/") + ".py" in needs
    old["red_before"] = [name for name in old["red_before"] if not lacked(name)]
    old["reasons"] = {name: why for name, why in old["reasons"].items() if not lacked(name)}
    if needs and old["state"] == "not-run" and not any(run["end"] == "time" for run in before.runs):
        old["why"] = f"they need {', '.join(sorted(set(needs.values())))}, which git ignores"


def said(copies, rows, broken, *trees):
    """Return the facts' {"lacks": ...}, or {}: the tests that could not run on the change or before it, what the
    copy lacked and what became of the build. The points' reasons are put right. A broken old test stays broken."""
    suites = [suite for tree in trees for key, suite in copies.ran.items() if key[0] == tree]
    broke = {*broken, *(name.partition("::")[0] for name in broken)}
    needs = {name: need for suite in reversed(suites) for name, need in needs_of(suite).items() if name not in broke}
    if not needs:
        return {}
    points_said(rows, needs)
    offer = "" if copies.build.commands else build_command(copies.ctx.repo)
    return {"lacks": {"tests": [clean_text(name or UNBUILT)[:300] for name in sorted(needs)],
                      "needs": [clean_text(name)[:300] for name in sorted(set(needs.values()))],
                      "failed": clean_text(copies.build.failed)[:300], "offer": offer}}
