"""One start that answers the first questions of a judged command about its folder, for that judgement only."""
import os
import subprocess

import gate_confread
import gate_confread_read
import gate_once
import gate_trust
import loop_paths
from loop_paths_kept import PLACE_VARIABLES

QUESTIONS = ("rev-parse", "--git-dir", "--absolute-git-dir", "--git-path", "MERGE_HEAD",
             "--path-format=absolute", "--git-common-dir", "--show-toplevel", "--symbolic-full-name", "HEAD")
# a variable that moves git's places: the two environments could then answer differently. Settings cannot: rev-parse's
# answers here are changed by none, and safe.directory only lets more through than the stricter environment did
MOVES = (*PLACE_VARIABLES, "GIT_DISCOVERY")
COMMON = ("rev-parse", "--path-format=absolute", "--git-common-dir")
TOP = ("rev-parse", "--show-toplevel")


def look(folder):
    """Ask git once for what the judgement's first questions ask one at a time, and keep each answer under the
    question it answers. Anything but a clean answer keeps nothing, so each question is then asked on its own and
    fails or passes as it did: no repository, a bare one, no commit yet, an old git, a specs repo or a checkout."""
    if gate_once.JUDGED is None or loop_paths.GIT_CACHE is None or any(name.startswith(MOVES) for name in os.environ) \
            or not os.path.isdir(folder) or loop_paths.outside_a_repo(folder, list(TOP)) \
            or loop_paths.driver_checkout(folder) is not None or loop_paths.specs_top(folder) is not None:
        return
    try:  # in the settings reader's environment, the stricter of the two: no system or account config
        code, out, _ = gate_confread.ask(folder, *QUESTIONS)
    except gate_confread_read.Unreadable:
        return
    lines = out.split("\n")
    if code != 0 or len(lines) != 7 or lines[6] or not all(lines[:6]) or any(x.startswith("--") for x in lines):
        return
    gitdir, absolute, merge, common, top, head = lines[:6]
    answers = {("rev-parse", "--git-dir"): gitdir, ("rev-parse", "--git-path", "MERGE_HEAD"): merge, TOP: top}
    if head.startswith("refs/heads/"):  # a detached HEAD is asked as before: symbolic-ref then exits 1
        answers[("symbolic-ref", "--quiet", "HEAD")] = head
    for args, value in answers.items():
        loop_paths.GIT_CACHE.setdefault((folder, args), subprocess.CompletedProcess(list(args), 0, value + "\n", ""))
    if gate_trust.CACHE is not None:
        gate_trust.CACHE.setdefault(("places", folder), gate_once.placed(folder, [absolute, common, top]))
    gate_once.JUDGED[(folder, COMMON, os.getcwd())] = (0, common + "\n", "")
    gate_once.JUDGED[(folder, TOP, os.getcwd())] = (0, top + "\n", "")
