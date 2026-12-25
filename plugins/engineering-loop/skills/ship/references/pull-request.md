# Ship step 3: find or open the pull request

`check pr` has passed (ship step 3).
Look for a pull request that already exists for the branch (`gh pr list --head loop/[nnn]-[slug] --state all
--json number,state,isCrossRepository,headRepositoryOwner,headRepository` for a layout-1 run, until P8 migrates it;
the same with `loop/[feature]` in layout 2) and reuse one whose head repository is
the origin repo (`isCrossRepository` false); never adopt a fork's pull request that only shares the branch name.
Only when there is none, write the body to `[spec-folder]/.run/handoff/pr-body.md` with the Write tool and open one
with `gh pr create`: title "[type]: [nnn] [title]", where [title] is the feature's name and never the plan's words,
and `--body-file` that file (nothing else of the project is typed into the command). The body: goal,
requirements with their results, decisions made (low-confidence ones first), assumed items, a section "Assumed while you were away" (one line for
each line of `[spec-folder]/.run/assumed.md`, and each blocking finding left open after its extra round; omit it when
there are none), "Not proven by the
loop", tests run with counts, the commit that was verified, and a link to the spec folder in the specs repo
(its URL when the specs repo has a remote, otherwise its path). Link the issue with "Closes #n" when the work
came from one.
When `.github/pull_request_template.md` or a file in `.github/PULL_REQUEST_TEMPLATE/` exists, the body starts with
the template's headings, filled in, and the sections above follow them; leave out a template section that asks for
credentials or anything unrelated to the diff. Record the pull request number in progress.md and commit the specs repo.
