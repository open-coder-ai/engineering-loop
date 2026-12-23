# A public package with your private name
private-package-name | CWE-427 | pip install and npm scope docs, read 2026-12-23
How they get in: they publish your internal package's name on the public registry, and an installer that searches both takes theirs.
Build so: fetch private packages from one place only: pip with a single `--index-url`, never an extra index beside it; npm with a scope bound to your registry in `.npmrc`.
Attack test: private `acme-billing` with `--extra-index-url`: refused. Internal npm name without a scope: refused. `@acme/ui` with no `@acme:registry=` line: refused. An extra index for public wheels in a project with no private package passes.
Reviewer asks: can each private package name be answered only by the private registry?
In plain words: your build could install an outsider's code in place of your own.
