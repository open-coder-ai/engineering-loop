# Intake from a Spec Kit, OpenSpec or BMAD source

A Spec Kit feature folder, an OpenSpec change folder or a BMAD PRD can start intake with the `import-spec` skill
(`/engineering-loop:import-spec [source] --out [project]/[split]`; BMAD: `--architecture [file]` when the architecture
file is not beside the PRD). It is experimental: its output is a draft a person must review and approve. It only
drafts the split documents and feature files: every gap is an open question at the end of `brief.md`, and what it
cannot know is marked `[to fill in]` in `preflight.md`, `rules.md` and `human-checks.md`. It never writes
`approval.json` and refuses a folder that holds one or any of the documents. The draft is the person's input: go
through the intake's steps with them, answer each open question, delete it, and fill in what is marked, so that `check`
and the challenger judge the finished folder.
