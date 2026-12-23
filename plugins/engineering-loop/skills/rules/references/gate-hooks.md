# The three layers, and installing git hooks

Why three: each has a limit, so none is relied on alone.

1. **The app's pre-tool hook** judges a command's text before it runs. It is a guard against mistakes, not a boundary.
2. **Git hooks**, which a person may install (`loop_gate.py git-hooks install`), judge what is committed, merged and
   pushed. With no python they refuse on a loop or project branch only. If a hook says the gate script is missing, or
   `git-hooks status` says it is stale, run `git-hooks install` again. A hook the loop did not write is not replaced:
   chain it by hand. Never use `--no-verify`, delete a hook or set another hooks path; a person changes a hook file.
3. **The check calls**, `loop_gate.py check commit`, `check pr` and `check merge`, run every time, as the rules say.
   With `--branch loop/[name]`, `check pr` and `check merge` judge the branch as origin has it; a failed fetch is exit
   2 (could not check), not a pass. `check pr` does not notice a close review that was never begun: run the review.

After the three, a person merges: nothing on GitHub enforces the verification record.
