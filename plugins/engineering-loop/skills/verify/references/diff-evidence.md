# Verify step 5a: diff evidence

`[plugin scripts path]` is as SKILL.md gives it, written out in full.

Start `engineering-loop:reviewer-agent` for the evidence listing (a RUN-LOG line,
`stage=verify`, no `findings=`; Run log, `run-log.md`) with the commit where the branch left the default branch,
the head commit and the checkout folder. Write its reply with the Write tool to `[spec-folder]/.run/reply-evidence.md`, then give it with `--file` (no heredoc) to
`python "[plugin scripts path]/collect_run_summary.py" save-evidence [spec-folder] --file [that path]`, which renumbers and
escapes it and writes `[spec-folder]/.run/handoff/branch/yagni-evidence.md`; the list is advice, so a reply that is
missing or unreadable is refused with nothing written: write an empty file at that path with the Write tool, run the
command on it (it saves `0 items listed`) and note the missing reply in the run summary; an item the lister left out
is not refused. With `0 items listed` go on to step 6. Otherwise start a
second `engineering-loop:reviewer-agent` (a RUN-LOG line,
`stage=verify findings=.run/handoff/branch/findings-evidence.md`; Run log, `run-log.md`) with that
file and the branch diff command. Every numbered item needs one answer, `fix` or `keep: <reason>`; the count of
answers must equal the count of items. An item with no answer, or `keep:` with no reason, goes back to the same
reviewer agent as a fix round. An item answered `fix` is a scope finding (step 6).
