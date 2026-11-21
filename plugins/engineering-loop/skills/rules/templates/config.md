# engineering-loop.md: settings for [project]

<!-- Created by the loop on first run from what it finds in the production repo. Kept in the specs repo, in this
     project's folder; never in the production repo. Edit freely. -->

- Production repo: [owner/name, or its folder]
- Default branch: [main]
- Install: `[command]`
- Unit tests: `[command]`
- Integration tests: `[command or "none"]`
- End-to-end tests: `[command or "none"]`
- Lint / format / type check: `[commands]`
- Run locally (for smoke checks): `[command or "none"]`
- CI: [GitHub Actions workflow names, or "none"]
- Merge policy: [auto | pr-only]        <!-- auto: squash-merge when CI is green and verify passed. pr-only: stop at an open PR. -->
- Allowed without asking: [nothing | publish package | create release | deploy to: …]
- Guardrails: [repo: policy (tier), … · agent: plugin, … | none (instructions only)]
- Guardrail offer: [not needed: already present | repo | agent | both | none | not asked] on [date]   <!-- asked once, only when Chock is at neither level; the answer is honored and not asked again -->
- Template for new projects: [owner/template or "none"]
- Paths the loop must not change: [list or "none"]
- Models: mechanical agents [haiku]; judgement agents [inherit]
- Small-task line: [5] files
- Budget per run: [80] agent runs · [none] tokens   <!-- the run stops and reports when either is reached; "none" sets no limit -->
