# Governance

The Open Coder Engineering Loop is a solo-maintainer project. This document says plainly how it is run, who
decides what, and what happens if the maintainer disappears, because a loop that tells agents who may merge
should say who merges here.

## Decision making

The maintainer ([@jothimani-rajendran](https://github.com/jothimani-rajendran)) has final say on scope, releases
and merges: the common single-maintainer model. In practice, decisions follow the project's published rules
rather than taste:

- Only a person merges into the default branch. No agent approves, reviews or merges a pull request.
- Before release the plugin's version is frozen (`tools/release_phase.json`); once the maintainer opens the phase,
  a change under `plugins/engineering-loop/` raises it. Both are checked by `tools/build_packaging.py --check`.
- What the README and the gate's known limits claim is what was tested. A claim does not outrun its evidence.
- Every change lands as a pull request, the maintainer's own included.

Disagree with a decision? Open an issue. Decisions are explained, and reversals happen when the argument is
better than the rule it challenges.

## Roles and responsibilities

- **Maintainer**: reviews and merges pull requests, triages issues, decides when a version is tagged or released,
  and receives the private security advisories.
- **Contributors**: anyone via pull request. Requirements are in [CONTRIBUTING.md](CONTRIBUTING.md) (DCO sign-off,
  a test that fails before a fix, and the plugin version left at its frozen value while the release phase is
  frozen). Sustained, high-quality contributors may be offered triage or commit rights; that decision is the maintainer's and will be recorded here when it first
  happens.
- **Security reporters**: see [SECURITY.md](SECURITY.md): private advisories, which the maintainer aims to acknowledge within 7 days,
  credited unless they prefer otherwise.

## Access continuity

A single-maintainer project owes its users an answer to "what if you vanish":

- The repository lives under the **open-coder-ai GitHub organization**, not a personal account, so ownership can
  be extended or transferred without rewriting history or URLs.
- The plugin is installed from this repository; there is no package registry account and no long-lived publishing
  token that leaves with a person.
- Everything needed to maintain the project is in the repository itself: the skills, the check scripts, the
  tests, the packaging tool and the CI workflow. There is no private infrastructure.
- **Commitment**: if the project is visibly unmaintained (no maintainer activity for six months) and someone
  credible wants to continue it, the maintainer may add maintainers or transfer stewardship rather than
  let it rot. Forks are also a legitimate continuity path: the Apache-2.0 license permits it.

## Changing this document

Like everything else: by pull request. Governance changes are made by pull request.
