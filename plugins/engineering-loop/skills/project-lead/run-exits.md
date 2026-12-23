# Step 2: what each exit of a run or a step means

When a run ends, read its
output and `status.json`:
- exit 0: delivered. Run `python "${CLAUDE_SKILL_DIR}/../../scripts/project_step.py" tip`, then start every newly ready feature the cap allows, without asking. When `tip` names a repair item for a red project branch, run it the same way
  before any other (layout 1 only: `run --item [R00N]`; a split: run --feature repair-N); a second red is its stop.
- exit 1 with the item failed and no stop named ("stopped:" is not in the output): the split goes on. Report the
  feature and its reason (quote the last 20 lines of the `.err` file its failure line names), run `tip`, and take the next ready item; the items after the failed one stay blocked. In a
  split, start every other ready feature first, then put a failed feature back with
  `python "${CLAUDE_SKILL_DIR}/../../scripts/project_step.py" retry --feature [feature]` and run it again; a parked one (its output says "is parked: to run it again from the start") records a stop, so first run `python "${CLAUDE_SKILL_DIR}/../../scripts/project_step.py" resume`, then the same `retry`, then run it again; never edit `status.json` or a feature's state by hand. retry refuses once the feature has been retried twice: report it and stop that feature. A feature counts once toward "Stop after" however often it fails, and a retried feature counts for nothing.
- exit 1 with the feature parked because the project branch moved (a split; a conflict or a merge failing the checks): this stops nothing, and `tip` names it
  under "parked for a catch-up" (no `resume` first): run the same run --feature again yourself, without asking; the driver then starts a catch-up session that only merges `origin/project/[split]` into
  `loop/[feature]`, resolves and runs verify again. It counts in the split budget and the feature's attempts. Never do
  the merge yourself.
- exit 1, a stop it names. An item parked for its tests lock needs the person's `unpark`: say which feature and that
  its committed lock is what they accept, then run
  `python [plugin scripts path]/project_run.py unpark --item [W00N] --repo [production repo]` (layout 1 only; for a
  split `--feature [feature]` in place of `--item [W00N]`) yourself, every word written out as idea-to-pr step 10 says for
  `approve`, so the person allows it at the prompt; then `resume` (step 3) and `run` that feature again. A grant is for
  that exact command line only: never reuse it for another feature or split, and never change its words. The "Stop after" stop ("the run stopped after N failed or parked features") is the person's brake: report it and
  end; `tip`, `run` and `retry` print `stopped: …` and exit 1 while it stands, and only the person's `project_step.py resume --lift-stop`, allowed at the app's prompt, lifts it: never resume around it. A park whose needs say "the lead: project_step.py resume, then project_step.py retry" (its change needs no approval) is not the person's to settle: run `python "${CLAUDE_SKILL_DIR}/../../scripts/project_step.py" resume` yourself, then `retry` as above, unless the output also names the "Stop after" stop; a park whose needs say "a person ... unpark" (its change needs approval) is the person's: report it and stop, and `resume` only after their `unpark`. Any other stop
  (budget, a stop request, a red branch after a repair) is the person's to settle: let each
  `run` still going end, start no new one, report it, and go to step 4 only when they say so. A stop the person made
  themselves (`project_run.py stop`) is lifted only by the person: every step, `resume` and `finish` too, refuses
  until they have allowed `python [plugin scripts path]/project_run.py resume --lift-stop --repo [production repo]` at the
  app's permission prompt, which you run written out the same way once they say to carry on.
  It runs no item; then `resume` as in step 3.
- exit 2: refused. Report the refusal as it stands, change nothing, start no new feature.
- exit 130: interrupted. The step ended its feature session; treat it as a cut-off command (step 3).
- When project_run.py or project_step.py exits 1 or 2 and its refusal names a person's command (the placeholders
  `--repo PATH [--split SPLIT]`), and only then, dispatch one sub-agent with a fresh context:
  - Give it the printed refusal, the production repo path and the split name; it reads only status.json.
  - It writes next-command.json in your scratch folder: who (person), the exact command line with --repo quoted for a
    shell and --split when the project is laid out in splits, and one sentence why.
  - `project_run.py` `accept`, `amend` (also `amend --cancel`), `unpark`, `clear-session`, `resume --lift-stop` and `resume --approval HASH` are
    a person's steps: run each only at the app's permission prompt (the person's Allow is the step). So are `check_backlog.py approve`, `quick_record.py full`,
    `loop_features.py ship`, `project_step.py reopen`, `loop_gate.py accept-config`, `close_review.py accept-finding`,
    `preflight_accept.py accept-check`, `dry_run.py clean --failed-too`, `onboard.py doctor --fix`, `folder_backend.py snapshot` and `specs_remote.py add`, run the same way.
  Pass the command to the person unchanged. Run, a refusal or a no-op is all a wrong command can cause. When the output names a step you take yourself (`project_step.py` `tip`, `resume`, `retry` or `run`, as a failed item, a branch-moved park or a red tip do) or names none ("N features are running", "tip not green"), take that step yourself: no sub-agent, and nothing handed to the person.
