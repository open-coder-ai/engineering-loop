# The quick path: one small, low-risk task

Read this only for a run a person opted in: the `--quick` flag, or the word "quick" in the person's first message
asking for it. Never opt a run in yourself. `--quick` does not go with `--feature` or `--item`. Run steps 0, 0b and 1
of the `engineering-loop:run` skill first, then this file in place of its steps 2 to 6; step 7 still reports, and says
that the run took the quick path. The rules, the Run log, models and fix rounds are the full path's. `[base]` is the
commit where the loop branch left the default branch.

1. **Start the record**, right after the branch is made and before any agent:
   `python "${CLAUDE_SKILL_DIR}/../../scripts/quick_record.py" start [spec-folder] --repo . --base [base]`. From here
   the gate holds the run to the quick path's rules at every commit, push and pull request. On a resume it keeps the
   first record.
2. **Trust the request.** For an issue, spec step 1 as written: `check_author.py`, then `scrub_content.py` on the body
   and each comment; the writer agent is given the scrubbed text only.
3. **Writer.** Start `engineering-loop:writer-agent` with the request and the repo. It writes `spec.md` and `plan.md`,
   or replies `not quick: [reason]` (then step 4's "not small").
4. **Size, enforced.** `python "${CLAUDE_SKILL_DIR}/../../scripts/check_size.py" [spec-folder] --stage plan --quick`.
   **Not small** (exit 1, or the writer said so): tell the person the reasons in plain words, offer the full path, and
   wait. Never switch silently and never trim the request to fit. On their "full path", run on its own
   `python [plugin scripts path]/quick_record.py full [spec-folder] --by [name]` (a person's step at the
   permission prompt; it sets the critic's review aside and removes the records), then take the run skill's steps 2 to
   6. Otherwise stop.
5. **Critic.** Start `engineering-loop:critic-agent` on the two files alone, save its JSON reply as
   `[spec-folder]/.run/critic-review.json`, then
   `python "${CLAUDE_SKILL_DIR}/../../scripts/check_coverage.py" [spec-folder] --seal-critic` and
   `python "${CLAUDE_SKILL_DIR}/../../scripts/check_coverage.py" [spec-folder] --quick`. A finding goes back to the
   writer agent as a fix round, at most once, then the critic again; what is left goes to the person with the brief.
   Commit the specs repo.
6. **The person approves.** (`[plugin scripts path]` is the plugin's `scripts` folder, written out in full: the
   permission prompt refuses a `$` word.) Show the brief (goal, requirements, the files declared, assumed items), then run on its
   own `python [plugin scripts path]/check_backlog.py approve [spec-folder] --by [name]`. Nothing is
   built before it. Any later edit of `spec.md` or `plan.md` voids it: critic, seal and approval again.
7. **Build** with the build skill's small path for T01 (baseline, builder agent: tests only, then code): record each
   red run with `collect_run_summary.py record [spec-folder] red` before the first code commit, commit the tests, lock
   them, then the code. `render_task_extract.py` accepts the sealed, approved brief in place of a plan review. Before
   the reviewer agent, run all of these on the task's diff (the gate runs the first one too, at every commit and
   push):
   - `python "${CLAUDE_SKILL_DIR}/../../scripts/quick_build.py" check [spec-folder] --repo . --base [base]`: a red run
     before code, no changed file the plan does not declare, no secret (the secret checks enforced, whatever
     `preflight.md` says);
   - `python "${CLAUDE_SKILL_DIR}/../../scripts/check_sizing.py" [spec-folder]/plan.md T01 --quick --base [base]`;
   - `python "${CLAUDE_SKILL_DIR}/../../scripts/check_new_dependencies.py" [spec-folder]/plan.md --task T01 --base [base] --repo .`;
   - `python "${CLAUDE_SKILL_DIR}/../../scripts/select_checks.py" diff --base [base] --plan [spec-folder]/plan.md --task T01`.
8. **Review.** The reviewer agent, as build step 6; the security reviewer agent too when `select_checks.py` picks the
   security or dependencies area. The reviewer also judges whether each test would fail on a wrong implementation: no
   script can, so a test that proves nothing is the reviewer's blocking finding, not a script's.
9. **Verify** with the verify skill: a fresh verifier agent, your own re-run of the suite (step 5) and the
   evidence-list scope review (step 5a). A fail takes one builder fix round inside the brief and a fresh verifier; a
   second fail, or a fix the brief does not cover, stops and asks the person. It never goes back to the plan stage on
   its own.
10. **Ship** with the ship skill, with these differences. Before the pull request, on the final commit:
    `python "${CLAUDE_SKILL_DIR}/../../scripts/quick_record.py" trigger [spec-folder] --repo . --base [base]`, then
    `loop_gate.py check pr`. Ship step 5's close security review runs when the trigger record says triggered, and only
    then. After a CI fix, run `select_checks.py diff` and `quick_build.py check` on the new diff, verify again with a
    fresh verifier agent, and record the trigger again for the new head before you push; then watch CI for it. Hand
    over as ship step 6 says.

## Stop and ask the person
Stop, say what happened in plain words, and ask, when any of these holds. Never widen the brief yourself.
- the diff is more than the brief, or touches a file or area the plan did not declare (`quick_build.py`,
  `check_sizing.py --quick`, `UNDECLARED by the plan`);
- the same blocking finding comes back twice;
- a security trigger appears that the brief did not name;
- a new dependency is added that the plan does not name (`check_new_dependencies.py`).

The person may change the brief (the writer agent edits it; critic, seal and approval again), take the full path (step
4's command), or stop.
