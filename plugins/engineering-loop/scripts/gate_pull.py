"""The one git pull a layout-2 feature session may run in the specs repo, for gate_judge_l2."""
import re

PULL_FLAGS = ("--no-rebase", "--no-edit", "-q", "--quiet", "-v", "--verbose")
PULL_WORD = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./-]*$")  # a remote or a branch name: no refspec (:, +) and no option


def merges_the_remote(args):
    """Say whether git pull arguments are the merge the rules name: --no-rebase, then the flags of PULL_FLAGS and at
    most a remote and a branch. A rebase, a fast-forward-only, a strategy, an autostash or a refspec is not."""
    flags = [token for token in args if token.startswith("-")]
    names = [token for token in args if not token.startswith("-")]
    return "--no-rebase" in flags and all(flag in PULL_FLAGS for flag in flags) and len(names) <= 2 \
        and all(PULL_WORD.match(name) for name in names)
