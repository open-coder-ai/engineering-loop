# The guard scan

A person can scan a commit range with the guardrail packs at any time, in their own terminal:
`python "${CLAUDE_SKILL_DIR}/../../scripts/guard_scan.py" scan --repo [production repo] --base [sha] --head [sha]
--packs [packs]`; the index of packs is `guardrails/packs.json`. Every pack ships report-only, and no feature session runs it.

At merge the run step itself runs the guard scan on every commit of each feature, from the plugin's own directory with the
plugin's own pack index, outside any session. The preflight's `Guard scan: report | enforce | off` line (report when
absent) sets what that does: report records the findings and refuses nothing, enforce parks the feature on a blocking
finding, on a file or submodule the scan did not read, and whenever the scan did not run, off runs no scan.
`Guard scan required: yes` makes report park a feature whose scan did not run too; otherwise report merges it and the
status, the run summary and the project record say `guard scan: not run`.
