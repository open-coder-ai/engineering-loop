# Step 7, a new repository: the bootstrap

For a new repository, draft the bootstrap in the production repo: a CI workflow on pull requests into
the default branch, the test folders and one passing test, named in `preflight.md`'s commands. Commit it on the
default branch yourself, then run `git push origin <default>` alone, as its own Bash call (no `-C`, no other
refspec, no second command): the app shows the person the commits and files and the push runs only on their Allow.
If the person denies it or the call is refused, stop and say what was not pushed; never ask the person to type it.
With the bootstrap in place no feature builds the tests, so there is no skeleton feature (only a repo with
no working test command needs one).
