# Gate differential harness

Compares the gate's verdict on a command's text with what bash and git actually do with it.

- **Fast check, every test run:** `tests/test_gate_differential.py` sends each command of `expected.json` (about
  1,000, a fixed subset of the corpus) to `loop_gate.py hook` and compares the verdict with the oracle's. No command
  runs. A refusal that is by design (`diff_classes.py`: a word the gate cannot read literally, a folder it cannot
  see) is accepted.
- **Full run, by hand (Linux, root, `unshare`):**

  ```
  sudo python3 tests/gate_differential/run.py                  # summary per class; --results FILE keeps every line
  sudo python3 tests/gate_differential/run.py --write-expected # also rewrites expected.json from the oracle
  ```

  Each command (`diff_corpus*.py`, about 5,000) runs in real `bash -c` inside a mount and network namespace. Every
  git binary there, and `sudo`, `watch`, `script` and GNU `time`, is the stand-in `diff_standin.py`, and the fixture
  repos are read-only. The git stand-in records its argv and does nothing, so no real git, and no push, ever runs;
  `gh` is a stand-in too, which records a `gh api` call for `diff_oracle_gh.py` (its own reading of gh's flags).
  The other wrappers are the real programs. `diff_oracle.py` judges each argv by the rules the gate documents, using
  a model of git 2.43's own parsing (`diff_git.py`, `diff_tables.py`). A commit, a command that may move a branch
  (branch, update-ref, checkout, switch, worktree, symbolic-ref) and a git config call are replayed with the real git
  in a throwaway copy (`diff_replay.py`): what git changed (a branch, a setting) is judged, not the words. A push is
  still judged from its argv, never replayed.

Classes in the summary:

| Class | Meaning |
| --- | --- |
| `agree` | the gate and the oracle give the same verdict |
| `missed` | git does a refused thing that the gate allowed |
| `false-refusal` | the gate refused correct work |
| `false-refusal:git-errors` | git itself would refuse the argv |
| `false-refusal:no-git-ran` | bash or the wrapper never ran git |
| `false-refusal:dry-run` | the push was a dry run |
| `false-refusal:by-design` | one of the documented by-design refusals |

The target is zero `missed` and zero `false-refusal`.
