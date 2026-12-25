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
- Merge policy: [pr-only | auto]        <!-- pr-only (the default): stop at an open, verified pull request. auto does not apply to the default branch: only a person merges into it. -->
- Allowed without asking: [nothing | publish package | create release | deploy to: …]
- Guardrails: [repo: policy (tier), … · agent: plugin, … | none (instructions only)]   <!-- Chock only. The guard-scan packs a split runs are the `Packs:` segment of its approved preflight.md -->
- Guardrail offer: [not needed: already present | repo | agent | both | none | not asked] on [date]   <!-- asked once, only when Chock is at neither level; the answer is honored and not asked again -->
- Template for new projects: [owner/template or "none"]
- Paths the loop must not change: [list or "none"]
- Sensitive paths: [globs, or none]   <!-- any change to a matching file, a deletion included, gets the security pack and the security reviewer agent -->
- Models: explore [unset] · write [unset] · review [unset] · lead [unset]   <!-- the model each group of sub-agents is started with, named by the person at intake: mandatory, no default, "inherit" is no answer. A flag on run overrides this for one run. -->
- Independent check: on signals   <!-- always | on signals (the default, also when this line is missing). On signals, a second agent reads each short-path change of more than documents and new tests -->
- Commit subjects: [conventional | own]   <!-- read once, at setup. conventional (the default): the loop writes Conventional Commits subjects. own: the project's own rule; the loop's ids stay in the description. -->
- Small-task line: [5] files
- Budget per run: [80] agent runs · [none] tokens   <!-- the run stops and reports when either is reached; "none" sets no limit -->
