# Build: after the last task, the non-blocking lines and the branch review

- Collect every `non-blocking:` line of the run's findings files, except a `non-blocking: [removed]` line of the plan
  stage (it stays in `findings-plan.md`; the branch reviewer is not given it, so it never becomes `fix before merge:`), into
  `[spec-folder]/.run/handoff/branch/non-blocking.md` and give it to the branch reviewer below; with one task there is no branch
  review and each task review has already read its own. The reviewer gives a verdict on each line (`findings-format.md`, Verdicts); you save the lines of its reply after `## Verdicts` unchanged to
  `[spec-folder]/.run/handoff/branch/triage.md` and run `triage` (`run-log-build.md`).
  Then route each `fix before merge:` one as a fix round (step 7).
- If there are two or more tasks, start `engineering-loop:reviewer-agent` once on the whole branch diff against the whole
  plan ("branch review"; its diff command: `python "[plugin scripts path]/loop_git.py" diff [repo top] [that branch point] HEAD`): pieces that pass alone but conflict together, anything built that the plan does not contain.
  Pick the packs for the whole branch first (`python "[plugin scripts path]/select_checks.py" diff --base [where the branch left the default
  branch] --section Review --out [spec-folder]/.run/handoff/branch/handed-review.md`; an item: `--base` is its project branch) and give it that file's path; when that selection says "security reviewer agent: yes", start
  `engineering-loop:security-reviewer-agent` on the whole branch diff at the same time.
  Each returns its findings as its reply, which you save to `[spec-folder]/.run/handoff/branch/findings-review.md` (the
  security reviewer's alongside it), through `save-findings --file` (script `collect_run_summary.py`) as in step 6, except for the branch
  reviewer's reply: it ends with its verdicts after a `## Verdicts` line (`findings-format.md`, Branch review), and the
  save refuses a file whose last line is not the count line. Write the whole reply with the Write tool to
  `reply-whole-findings-review.md` in `.run` (the record), write the lines before the `## Verdicts` line, ending with the
  count line, none changed, to `reply-findings-review.md` and save that file; the lines after the heading, not the heading,
  are the triage file above.
