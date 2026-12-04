## What

<!-- One paragraph: what changes and why. Say which issue or plan item it answers. -->

## Definition of done

- [ ] A test that fails before this change and passes after it is in this PR (name it below)
- [ ] `python3 -m unittest discover -s tests` is green
- [ ] `python3 tools/build_packaging.py --check --base origin/main` is clean
- [ ] If anything under `plugins/` changed: the generated manifests are rebuilt with
      `python3 tools/build_packaging.py`, and the plugin version in
      `plugins/engineering-loop/.claude-plugin/plugin.json` is the frozen one (or bumped, once the phase is open)
- [ ] Every commit is signed off (`git commit -s`)
- [ ] A control that fires on correct work is treated as a bug: this change does not add one, or the PR says
      which existing one it fixes
- [ ] No session links, home paths, secrets or links into private repositories in the diff or this description

## The test that fails before

<!-- File and test name, and the failure it shows on `main`. -->

## Claims

- [ ] Nothing in the README, the docs or a skill says the loop enforces more than the code does. A best-effort
      check is labelled best-effort.

## Review

<!-- A person merges. List what you want a reviewer to look at hardest. -->
