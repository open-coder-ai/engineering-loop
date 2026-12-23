# A title that becomes a command in the pipeline
workflow-text-injection | CWE-94 | GitHub Actions script injections, read 2026-12-23
How they get in: they write shell text in an issue, comment, pull request title or branch name that a workflow pastes into a script with `${{ }}`.
Build so: put outside text in an `env:` variable and use it quoted (`"$TITLE"`), or pass it as an action's input. Never paste it into `run:` or `script:`.
Attack test: title `a"; echo INJECTED; "` is printed as text. `run: echo "${{ github.event.comment.body }}"`: refused. `script:` holding `${{ github.head_ref }}`: refused. `run: echo "${{ github.sha }}"` passes.
Reviewer asks: does outside text reach each script only as a variable or input, never as part of its source?
In plain words: anyone who can open an issue could run commands on your build server.
