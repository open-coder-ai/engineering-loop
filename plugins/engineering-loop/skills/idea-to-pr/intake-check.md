# Intake, step 9: check

9. **Check.** First copy rules.md's Sensitive paths into the settings file with
   `python "${CLAUDE_SKILL_DIR}/../../scripts/sync_settings.py" [specs repo]/[project]/[split]` (the person never edits that line; if it
   stops because the settings file lists a path rules.md does not, add that path to rules.md and run it again). Then
   run `python "${CLAUDE_SKILL_DIR}/../../scripts/check_backlog.py" check [specs repo]/[project]/[split]` and fix what it
   refuses, and `python "${CLAUDE_SKILL_DIR}/../../scripts/preflight.py" draft [specs repo]/[project]/[split]` from the production repo:
   every check but the approval, the agent probe and the settings lines. Fix each `fail` that comes from a file you wrote
   (`preflight.md`, `rules.md`, the settings file) before the reviewers start, so the person never edits a line you
   wrote. A `fail` of the machine (a program, a key, the agent tool) is the person's: put it in the summary with the
   one fix, or with `accept-check` (step 11) when the person may accept it. It keeps only what the approval rests on: the mocks in `design/` (script, frame, event handler, outside
   address), links and files that are not regular, files in `design/` no screen names, and a near-miss `Guard scan`
   line. The format of the documents is read by agents, not by `check`. Start
   `engineering-loop:backlog-challenger-agent` with the split folder, the repo and the path of
   `findings-format.md`. It cannot write: save its whole reply unchanged to `[project]/.intake/[split]/findings-backlog.md`
   (outside `[split]/`, so it is not hashed) and check its count line with
   `python "${CLAUDE_SKILL_DIR}/../../scripts/collect_run_summary.py" findings [project]/.intake/[split]/findings-backlog.md`.
   Intake findings files are saved with the Write tool and checked with that `findings` command, never with
   `collect_run_summary.py save-findings`: that is for the run's files in `[spec-folder]/.run` (`run-log.md`, Saving a reply).
   Two more reviewers read parts of the folder with nothing else in their context; start each, save its whole reply
   unchanged and check its count line with the `findings` command above (`collect_run_summary.py findings [file]`):
   - `engineering-loop:design-reviewer-agent`, when `[split]/design.md` exists or a feature's `Screens:` names a
     screen: give it design.md, `design.tokens.json` when there is one, the names in `design/`, each feature's
     `Areas:` and `Screens:` lines, the brief's Goals table, `skills/rules/templates/project-design.md` and the path of
     `findings-format.md`. Save to `[project]/.intake/[split]/findings-design.md`.
   - `engineering-loop:runs-on-reviewer-agent`, when `decisions.md` has a `## Runs on` section: give it that section,
     the ID column of `human-checks.md`, the section's template comment and the path of `findings-format.md`. Save to
     `[project]/.intake/[split]/findings-runs-on.md`.

   Fix each blocking finding of the three agents at the folder, rerun `check`, and start the agents again once more at
   most (`findings-backlog-round2.md`, `findings-design-round2.md`, `findings-runs-on-round2.md`): two fix rounds. A
   blocking finding left after round two goes to the person with the file, not around it. After the last round,
   make only the fixes that round's findings asked for; any other change to the folder goes through one more round of
   the three agents (`-round3`, counted), and is never shown as reviewed when it was not. Say in the summary how many
   rounds ran. The approval hashes what is
   in the folder; it does not hold a format the agents found, so the person reads the findings with the documents.

Next: step 10, read `intake-approve.md` now.
