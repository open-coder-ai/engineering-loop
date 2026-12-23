# Ship step 4: the CI watch

A foreground command is ended near 10 minutes (print mode) or at the shell tool's own ceiling, and CI can run longer.
In Claude Code start the Monitor tool, with a 30-minute timeout, on
`while gh pr checks [N] --json bucket --jq '.[].bucket' | grep -qx pending; do sleep 60; done; gh pr checks [N]`
(`[N]` the pull request number; it prints once, when no check is pending); elsewhere run that command as a
background command and read its output every few minutes, or with no background command make one short
`gh pr checks [N]` call every few minutes (exit 0: all passed, 1: one failed, 8: still pending).
