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
Someone who types a table and runs `seal` themselves passes. Re-running the named tests and comparing with the specs
default branch are separate items, not done yet.
