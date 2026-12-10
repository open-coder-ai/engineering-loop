# Run the verify record as a required check

`verify_record.py ci` judges a pull request's verify record from two plain checkouts, off the agent's machine. This page
shows how to run it in your repo's GitHub Actions and make it a required check. The example is
[`examples/verify-record.yml`](examples/verify-record.yml); this repo does not run it.

## Add it

1. Copy `docs/examples/verify-record.yml` to `.github/workflows/verify-record.yml` in your production repo.
2. Set two repository variables (the job fails early, with a message, if either is empty): `SPECS_REPO` (`owner/name` of your specs repo) and `SPEC_FOLDER` (the spec folder in it,
   such as `my-project/003-login`). The example checks out a public specs repo with no token. A private specs repo
   needs a read credential that you add yourself, as a secret and a `token:` line on that checkout; the example adds none.
3. Replace `__ENGINEERING_LOOP_SHA__` with a full 40-character commit SHA of `open-coder-ai/engineering-loop`. The
   job runs the checker from that checkout (`checker/`), so a pull request cannot edit the script that judges it. Only
   where the repo carries the plugin itself (this plugin's own dogfood job) check out the pull request's base commit
   of that repo instead. Never run the pull request's own scripts.
4. Keep every `uses:` pinned to a full commit SHA, the trigger `pull_request` (not `pull_request_target`) and
   `permissions: contents: read`.

## Make it required

The workflow has two jobs. `verify-record` runs the check. `verify-record-result` has `needs: verify-record` and
`if: always()`, and fails unless that job succeeded, so a skipped or cancelled run is not a pass. Require the second
job's check (`verify-record-result`) in a branch protection rule or a ruleset on the default branch. Bind it to the
GitHub Actions app so a status posted by another app cannot satisfy it, and put `.github/` under CODEOWNERS.
These settings are from GitHub's documentation and untested here until an adopter measures them.

**The check is only as strong as the protection of the workflow file.** Under `pull_request`, GitHub runs the workflow
file from the pull request's merge ref, so a pull request can rewrite the result job to `run: true` and the required
check goes green. The pull request cannot edit the checker script (it comes from the pinned checkout), but it can edit
the workflow. So protect the file: CODEOWNERS on `.github/` with required code-owner review. A ruleset that runs the
workflow from a repo the pull request cannot edit would also close this; that option is untested here.

## What it does not prove

`ci` cannot tell a forged record from a genuine one. It checks the record's form, its staleness against the head
commit (commit, spec hash and tests-lock hash), that the table still matches the results seal the loop's `seal` step
bound into the stamp line (an edited, added or deleted row is a finding), that no locked test changed, that the
production repo holds no loop files or secret-named files, and, with `--merge`, that every requirement is a pass.
Someone who types a table and runs `seal` themselves passes. Re-running the named tests is a separate item, not done yet.

## Comparison with the specs default branch (`--merge`)

Under `--merge`, `ci` also compares two files of the spec folder with the same folder on the specs repo's default
branch, and refuses a difference, naming the file:

- `tests-lock.json`: its text, with CRLF read as LF;
- `verify.md`: its stamp line (commit, spec hash, lock hash and results seal), not the table.

The default branch is read from refs the specs checkout already holds, with no fetch: `origin/HEAD` (unless it only
names the branch that was cloned), then `origin/main`, `origin/master`, `main`, `master`. The example fetches the full
history of the specs repo, so those refs are there. The comparison means something only when the specs checkout is the
change under review (a specs branch or pull request): a checkout of the default branch itself has nothing to compare.
It prints one note line, and exits as before, in two cases:

- `not compared`: the default branch holds no entry for the spec (a new spec), or lacks one of the two files (the note
  names it), or the checkout is the default branch itself (set `SPECS_REF`). When a new spec has no entry but spec
  folders that the default branch has are missing from the checkout, the note lists them: a move cannot be told from a
  new spec;
- `unmeasured`: the checkout has no default branch ref (for example a shallow clone of one branch), so nothing was
  compared. Fetch the default branch to measure.

Set the repository variable `SPECS_REF` (a specs branch or pull request ref) when specs changes are reviewed in a pull
request paired with the code pull request; left empty, the example checks out the default branch and compares it with
itself. A shallow specs checkout is "unmeasured", not a failure: the workflow file, not the pull request, sets the depth.

The comparison also refuses a lock or record that a person legitimately changed on the specs branch; a person must look.
A reviewed lock or record change passes once the specs pull request is merged into the specs default branch and the code
pull request's check is run again.
