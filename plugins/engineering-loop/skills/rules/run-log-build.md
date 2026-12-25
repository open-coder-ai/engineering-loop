# Run log: the records only the build stage makes

Read in the build stage, beside `run-log.md`.

- **Red record.** `record [spec-folder] red --task T[nn] --test [file and name] --output [line]`: `--output` is the
  runner's own one failing line for that test (`FAILED file::test - ...`, `FAIL: test (dotted.id)`, `✕ name`,
  `× name`, `1) name`, `--- FAIL: Test`, `Class.method:line expected ...`, `Failed Name`, `rspec ./file:line # name`,
  `test name ... FAILED`). Type the line you read, in single quotes: a line built by command substitution, a variable or a pipe
  is refused. `--test` is the file, then the test: a unittest or Java dotted id works too, a bare Go,
  Rust or C# name does not lock. It is refused unless the line names the test (the part of `--test`
  after its last `::`, `:`, `.` or space, a trailing `[parameters]` dropped; a bare `FAIL file` header names none),
  and refused when the first error it names is a setup failure (ImportError, ModuleNotFoundError, SyntaxError,
  NameError, a compile or collection error, "collected 0 items", "no tests ran", "Ran 0 tests"); an assertion that
  only mentions one of those words is a failure like any other. A line that is a NotImplementedError failure is accepted as missing behaviour only
  with `--stub [file]` (repeat; `--repo` as for a task) naming each skeleton file the test imports, and only when every
  function in each is exactly `raise NotImplementedError`, with no other statement; a body with any logic, a missing or
  non-Python file, or a failure with no `--stub` is refused (test-author-agent, step 3). A red line proves that test went red; it skips the verifier agent's mutation only
  for a test in the task's tests lock (verify, step 5).
- **Branch triage.** The verdicts are saved in `.run/handoff/branch/triage.md` (format: `findings-format.md`,
  Verdicts). Before you run `collect_run_summary.py triage [spec-folder]`, check them against `non-blocking.md`: one line
  for each roll-up line, in order, each `fix before merge:` or `leave:` and then the roll-up line unchanged (a reason may
  follow as ` || reason: [text]`, nothing else); anything else goes back to the branch reviewer agent. `triage` only
  counts the `fix` and `leave` lines and records the counts, and the run summary shows them. `collect_run_summary.py
  red-runs [spec-folder]` prints the `red` records.
- **Testing a blocking finding.** Try to reproduce each blocking finding: run the test or command it cites, or read
  the cited line. Record the batch once: `record [spec-folder] finding-check --task T[nn] --reproduced [n]
  --security-routed [n] --sent-back [n]` (security-routed: security findings routed without being reproduced;
  sent-back: findings you did not reproduce). For the branch review's findings (the reviewer run on the whole branch, with no task) use `--task branch`, or no `--task`. The command refuses a negative count and a batch whose three counts
  do not add up to the task's blocking findings in its recorded reviewer returns. A finding you did not reproduce and
  that is not a security finding goes back, once, to the reviewer that raised it. Record the send before the run:
  `collect_run_summary.py send-back [spec-folder] --task T[nn] --findings [the original file] --row [n]` (repeat
  `--row`; a security finding or a row already sent back is refused). Then a run of the reviewer agent with its own
  RUN-LOG line (the hook's `begin` and `end`) that names a new file `findings-review-recheck.md` (`-round2` for a later task round), told the
  finding line and what you tried. It is read-only as always and returns its reply, which you save as above; the run is not a
  fix round and records no `fix-round`. The reply follows `findings-format.md`, Withdrawing. Then run
  `collect_run_summary.py recheck [spec-folder] --task T[nn] --findings [the original file] --reply [the reply file]`.
  It refuses unless both files are `findings-review*.md`, the run log holds a `begin` and an `end` of the reviewer
  agent for that task that `begin` named the reply as its findings file, and the `end` came after the `send-back` of each answered line;
  it checks each reply line against the original exactly, refuses a finding answered before, a security finding and a
  reply that answers none, and records how many were withdrawn or stood. A finding the reply withdraws is removed from
  the fix round; every other blocking finding, answered or not, is routed. The summary counts reproduced, sent back
  (from the send-back records, so a send-back with no reply shows as sent back above withdrawn plus stood),
  withdrawn and stood. This is a procedural check at the same trust level as findings files today (T20): it ties a
  withdrawal to a logged reviewer run, it is not a cryptographic proof that the reviewer wrote the reply.
- **Behaviour findings.** A `blocking: [behaviour]` row of a reviewer or security reviewer return
  (`findings-format.md`) is open until a `red` record of the same task follows the return that first carried it. No
  command tracks it: before you record the task, list the `[behaviour]` rows of each return of that task and check each
  has a later `red` record of the task. A row is also closed by a withdrawal (`recheck`) or because its return was
  amended as a wrong report. `[other]` and unmarked rows are never held to it. If a general reviewer's `[behaviour]`
  finding needs no test, write the reason in the fix-round note and close it; a row a security reviewer's return carried
  is never closed that way. Known limit: a `red` record is a line in the log. It does not show the test is new or uses
  the input the finding names (the reviewer's re-review checks that).
