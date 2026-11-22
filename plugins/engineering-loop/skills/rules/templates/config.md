# engineering-loop.md: settings for [project]

<!-- Created by the loop on first run from what it finds in the production repo. Kept in the specs repo, in this
     project's folder; never in the production repo. Edit freely. -->

- Production repo: [the "production key" loop_paths.py show prints]
- Default branch: [main]
- Install: `[command]`
- Unit tests: `[command]`
- Integration tests: `[command or "none"]`
- End-to-end tests: `[command or "none"]`
- Lint / format / type check: `[commands]`
- Run locally (for smoke checks): `[command or "none"]`
- CI: [GitHub Actions workflow names, or "none"]
- Merge policy: [pr-only | auto]        <!-- pr-only (the default): stop at an open, verified pull request. auto: the loop merges, but only where GitHub enforces required status checks on the default branch and the loop's gate has recently run as a hook on this machine; otherwise it still stops at the pull request and says why. -->
- Item merges: [pr-only | auto]        <!-- project mode only. auto: the loop merges an item into its project branch, but only where GitHub requires status checks on that branch, the loop's git hooks are installed and its gate has recently run as a hook. Never into the default branch. A person sets it; an agent never writes this line. -->
- Allowed without asking: [nothing | publish package | create release | deploy to: …]
- Guardrails: [repo: policy (tier), … · agent: plugin, … | none (instructions only)]
- Guardrail offer: [not needed: already present | repo | agent | both | none | not asked] on [date]   <!-- asked once, only when Chock is at neither level; the answer is honored and not asked again -->
- Template for new projects: [owner/template or "none"]
- Paths the loop must not change: [list or "none"]
- Sensitive paths: [globs, or none]   <!-- any change to a matching file, a deletion included, gets the security pack and the security reviewer agent -->
- Models: explore [inherit] · write [inherit] · review [inherit]   <!-- the model each group of sub-agents is started with; "inherit" means the session's model. A flag on run overrides this for one run. -->
- Small-task line: [5] files
- Budget per run: [80] agent runs · [none] tokens   <!-- the run stops and reports when either is reached; "none" sets no limit -->
