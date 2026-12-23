# Ship step 4: the default branch moved while the pull request is open

The default branch moved: merge it into the loop branch (never rebase)
and verify again as verify step 1 does. If the merge conflicts, run `git merge --abort`, stop and report to the
person; never resolve a conflict yourself. (This is the rule once the pull request is open; before it, verify
step 1 routes a conflict to an implementer agent.)
