# Code that runs while a package installs
install-script | CWE-829 | npm ci and pip secure installs docs, read 2026-12-23
How they get in: a harmful or taken-over package runs its install script on the developer's machine or the build server, before anyone calls it.
Build so: npm: name each package whose script may run in `allowScripts` with `strict-allow-scripts=true`, or set `ignore-scripts=true`. pip in builds and deploys: `--only-binary :all:`.
Attack test: a new dependency with `postinstall`, not listed: install fails. `dangerously-allow-all-scripts=true`: refused. A source-only package in a deploy: refused. One reviewed native package listed in `allowScripts` passes.
Reviewer asks: can a dependency run code at install only if the project names it?
In plain words: just installing a package could hand your keys to a stranger.
