"""The watched-key rules of the config read-back: the constants, which keys are kept, and git's boolean."""
import re

import gate_commands
import gate_gitconfig
import gate_records
import gate_trust

BASELINE = gate_records.BASELINE  # in the loop's home, keyed by the repo's resolved git folder
SCOPES = ("local", "worktree")
GIT_SECONDS = 20
TRUE_WORDS, FALSE_WORDS = ("true", "yes", "on"), ("false", "no", "off", "")
INT = re.compile(r"^[+-]?\d+[kKmMgG]?$")
BARE = "core.bare"
# Keys the judge refuses to write that a correct ordinary tool writes, found by running the tools
# (tests/test_gate_confread): extensions.* (git sparse-checkout init, git worktree), remote.*.push/mirror (git remote
# add --mirror), push.default, branch.*.remote/pushRemote (git push -u, git branch --set-upstream-to) and
# safe.directory (git ignores it in a repo's own config); each is a documented limit of the read-back, and is still
# refused as command text.
DROPPED = re.compile(r"^(?:extensions\..+|remote\..+\.(?:push|mirror)|push\.default|branch\..+\.(?:pushremote|remote)|"
                     r"safe\.directory)$", re.IGNORECASE)
# filter.<driver>.clean/smudge/process runs code on git add and checkout, so it is kept, except the exact values that
# `git lfs install --local` writes (read from git-lfs 3.4.1, with and without --skip-smudge).
LFS_FILTER = {"filter.lfs.clean": ("git-lfs clean -- %f",),
              "filter.lfs.smudge": ("git-lfs smudge -- %f", "git-lfs smudge --skip -- %f"),
              "filter.lfs.process": ("git-lfs filter-process", "git-lfs filter-process --skip")}
# W3-51b adds code_setting (a submodule update command); it is picked up when it is there.
CODE_SETTING = getattr(gate_gitconfig, "code_setting", None)
INCLUDE_KEY = gate_gitconfig.INCLUDE_KEY
JUDGE_KEYS = (gate_gitconfig.BARE_KEY, gate_gitconfig.GUARDED_KEY, gate_gitconfig.INCLUDE_KEY, gate_trust.IDENTITY_KEY,
              gate_trust.RUNS_KEY)


def watched(key, value=None):
    """Say whether a lowercased config key (with its value) is one the read-back keeps: one the text judge refuses to
    write, from the judge's own patterns, less DROPPED."""
    if DROPPED.match(key) or value is not None and value.strip() in LFS_FILTER.get(key, ()):
        return False
    return (any(pattern.match(key) for pattern in JUDGE_KEYS) or bool(gate_commands.runs(key, value))
            or bool(CODE_SETTING and CODE_SETTING(key, value)))


def is_true(value):
    """Return git's reading of a boolean setting: true, yes, on, or any number but zero (core.bare=2 is true)."""
    text = (value or "").strip().lower()
    if text in TRUE_WORDS:
        return True
    if text in FALSE_WORDS or not INT.match(text):
        return False
    return int(text.rstrip("kKmMgG").lstrip("+") or 0) != 0
