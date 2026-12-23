# A stranger's pull request run with your secrets
foreign-code-with-secrets | CWE-829 | GitHub securely using pull_request_target, read 2026-12-23
How they get in: a workflow holding secrets checks out their fork and builds or tests it, so their scripts run with your token.
Build so: build fork code under `pull_request`. A `pull_request_target`, `workflow_run` or comment workflow never runs code from the pull request and treats its artifacts as data.
Attack test: `pull_request_target` with `ref: ${{ github.event.pull_request.head.sha }}` then `npm install`: refused. `gh pr checkout` then `make` on a comment: refused. Running a downloaded fork artifact: refused. `pull_request_target` that only adds a label passes.
Reviewer asks: does every job that holds secrets or a write token run only the base repository's code?
In plain words: an outsider could steal your passwords or change your project.
