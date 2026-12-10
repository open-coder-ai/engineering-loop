# Run the verify record as a required check

`verify_record.py ci` judges a pull request's verify record from two plain checkouts, off the agent's machine. This page
shows how to run it in your repo's GitHub Actions and make it a required check. The example is
[`examples/verify-record.yml`](examples/verify-record.yml); this repo does not run it.

## Add it

1. Copy `docs/examples/verify-record.yml` to `.github/workflows/verify-record.yml` in your production repo.
2. Set two repository variables: `SPECS_REPO` (`owner/name` of your specs repo) and `SPEC_FOLDER` (the spec folder in it,
   such as `my-project/003-login`). The example checks out a public specs repo with no token. A private specs repo
   needs a read credential that you add yourself, as a secret and a `token:` line on that checkout; the example adds none.
3. The example takes the checker from the pull request's base commit (`checker/`), so a pull request cannot edit the
   script that judges it. It assumes your repo carries the plugin's `scripts/`. If the plugin lives elsewhere, point that
   first checkout's `repository:` at it and pin a full commit SHA there. Never use the pull request's own scripts.
4. Keep every `uses:` pinned to a full commit SHA, the trigger `pull_request` (not `pull_request_target`) and
   `permissions: contents: read`.

## Make it required

The workflow has two jobs. `verify-record` runs the check. `verify-record-result` has `needs: verify-record` and
`if: always()`, and fails unless that job succeeded, so a skipped or cancelled run is not a pass. Require the second
job's check (`verify-record-result`) in a branch protection rule or a ruleset on the default branch. Bind it to the
GitHub Actions app so a status posted by another app cannot satisfy it, and put `.github/` under CODEOWNERS.
These settings are from GitHub's documentation and untested here until an adopter measures them.

## What it does not prove

`ci` cannot tell a forged record from a genuine one. It checks the record's form, staleness and lock digests at the
head commit. Re-running the named tests and comparing with the specs default branch are separate items, not done yet.
