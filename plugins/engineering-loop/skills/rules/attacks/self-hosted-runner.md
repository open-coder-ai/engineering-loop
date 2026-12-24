# An outsider's job on your own build machine
self-hosted-runner | CWE-829 | GitHub Actions secure use, read 2026-12-23
How they get in: they open a pull request whose job runs on your runner, then leave something behind that later jobs run.
Build so: run pull request jobs on GitHub-hosted runners. Where your own machine is needed, use a single-use (just-in-time) runner on a clean, isolated host.
Attack test: a public repository with `on: pull_request` and `runs-on: self-hosted`: refused. `[self-hosted, linux]` under `pull_request_target`: refused. A runner reused after an outside job: refused. A private repository's self-hosted deploy on `push` to `main` passes.
Reviewer asks: does every job a pull request can start run on a hosted or single-use runner?
In plain words: a stranger could move into your machine and stay there.
