# Verify step 5b: guard scan

Run
`python "[plugin scripts path]/guard_scan.py" scan --repo [checkout folder] --base [where the branch left
the default branch] --head HEAD --packs [ids, comma-separated]`. A row that starts `blocking:` is a blocker finding
(`blocking: [other] [row]`) and counts as a fail in step 6. A row that starts `non-blocking:` (the default `report`
mode lists what would block in enforce mode and exits 0) is information only: list it in the report and the PR body;
it is never a fail. `none:` adds nothing. A scan error (exit 2, `guardrails: not run`, an unknown or data-only pack
id such as `prevent`, or unreadable output) is reported with its text and is never counted as a clean result. Report
the scan in the run summary on one line, exactly "layer-2 guard scan: [report|enforce] mode, [N] findings", or, for
an error, "layer-2 guard scan not run ([exit code]): [its text]", never a line starting "Guard scan:": the driver's
own block is the only `Guard scan:` text there, and the driver refuses any other line with those words and a colon.
The driver's scan at merge stays the enforcement; this step is advisory.
