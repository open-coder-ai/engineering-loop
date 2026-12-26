<picture><source media="(max-width: 600px)" srcset="docs/assets/hero-narrow.svg"><img src="docs/assets/hero.svg" width="100%" alt="Open Coder Engineering Loop, a plugin for coding agents. Agents build it. You merge it. Ask for a change. It is built without stopping. A program checks it, then one pull request. Four labels: You ask, Old tests run, Proof shown, You merge. An example card. One small task: Join words with hyphens. YOU ASK: For the change, in your own words. YOU GET: One pull request that says what is proven. Start with /engineering-loop:run"></picture>

# Open Coder Engineering Loop

**Ask a coding agent for a change. A program checks what was built. You merge one pull request.**

A plugin for coding agents. A model builds; a program runs the tests and writes down what is proven. Pre-release.

## Quick start

Today it runs in Claude Code. Packages for twelve other agents are included, but nobody has tried them yet. In a terminal:

    claude plugin marketplace add open-coder-ai/engineering-loop
    claude plugin install engineering-loop@engineering-loop

In Claude Code's message box, not in the terminal:

    /plugin marketplace add open-coder-ai/engineering-loop
    /plugin install engineering-loop@engineering-loop

Then, in Claude Code, in your project's folder:

    /engineering-loop:run make slugify join words with hyphens

To update, in a terminal, then restart Claude Code:

    claude plugin marketplace update engineering-loop
    claude plugin update engineering-loop@engineering-loop

**Remove.** First take the git hooks away, in your project: `python3 <plugin-folder>/scripts/loop_gate.py git-hooks remove` (the plugin's folder is under `~/.claude/plugins/cache/`; it takes the loop's unchanged hooks only). Then uninstall the plugin, in a terminal. What stays, to delete by hand if you want:<br>1. The notes: the `.engineering-loop/` folder in your project, and a `<project>-specs` folder beside it if there is one.<br>2. The line `/.engineering-loop/` in `.git/info/exclude`: delete it only after the notes folder.<br>3. The loop's own folder `~/.engineering-loop/`, which holds the saved links of all your projects.<br>4. A git hook you changed or wrote, in `.git/hooks/`; your commits, branches and pull requests stay too.<br>Plugin gone already? Delete the files among `pre-commit`, `commit-msg`, `pre-merge-commit` and `pre-push` in `.git/hooks/` that say `engineering-loop`; until then they refuse on a `loop/` branch.

    claude plugin uninstall engineering-loop@engineering-loop

You need Claude Code on Linux or Windows via WSL, `git` with your name and email, the GitHub CLI signed in (`gh auth login`), Python 3.9 or later, and, for a pull request and proof, a project with an `origin` on GitHub and tests. The first time, it asks you once to set up.

> **Is it a stranger's code?** Take care before you use this plugin on it. Code you don't know can hold text and files made to trick tools and AI agents, not only people. The loop works in the project: it runs the project's tests and commands with your rights. Its guard stops many dangerous commands, not all of them.
> - Know where the code comes from and what it is, before you start.
> - Open it in a throwaway place, such as a container or a cloud session, not beside your own files and keys.
> - Keep this plugin up to date.

## What happens

<picture><source media="(max-width: 600px)" srcset="docs/assets/small-task.svg"><img src="docs/assets/small-task-wide.svg" width="100%" alt="What happens. One small task. Three steps. 1, You: You ask. In your own words. No brief to approve. 2, Agents: It builds and checks. Old tests, new tests, files and secrets. 3, You: You merge. One pull request. The merge is yours."></picture>

1. **You ask.** In your own words. It says who will build: in Claude Code a small model for a small, clear task and a middle one for the rest, or your session itself when it already runs that model. No brief to approve. [Who builds, and why](docs/who-builds.md).
2. **It builds and checks.** A program runs your old tests as they stood before the change, and checks that a new test would fail without the change and pass with it. A second model reads the change against your request, unless it only adds documents or new tests; its open finding stops the pull request until it is fixed or you accept it.
3. **You merge.** The end says of each sentence of your request: *done, shown by* a test, *not shown* or *not done*. The pull request is on a `loop/<name>` branch, and the loop watches CI.

## While it runs

- Say "not this, but that" to change your wish, or "forget it" to drop the run; dropping saves its uncommitted files as a patch. Say "no commit", "no push" or "no pull request" in plain English and it keeps to that.
- Files you had begun stay out of the commit unless your request names them.
- It runs your test and lint commands without asking. You see them the first time, and a change to the settings file waits for your Allow.
- A project with no tests gets no proof: every point says *not shown*.

## Your repository's rules

In Claude Code the plugin reads simple rules from your README, CONTRIBUTING, AGENTS.md and CLAUDE.md (sign-off, a file not to edit, no push, no new package). A commit without the sign-off is refused; for the others you are asked first. It says nothing when unsure.

## What it does not do

It does not know what you meant, a passing test shows that case only, and it is a guard against mistakes, not a sandbox. Its guard begins after setup: in a project you have not set up, it lets a push or a merge through. Once one project is set up, the guard also refuses publishing and code-host commands (a pull request comment, a release, `npm publish`) in other projects on that computer; a person runs those, or takes the plugin out where it isn't wanted. [What it does not protect you against](docs/limits.md).

## What it leaves behind

- A branch and a pull request in your project. The pull request quotes your request.
- Its notes in `.engineering-loop/` in your project, which git leaves out of every commit (the full path's: `<project>-specs` beside it), and git hooks in your clone only if you said yes.

## Bigger work

For an idea that needs several items, `idea-to-pr` (experimental: no real project has gone through it yet) asks its questions at the start (one setup message, then the intake's), you approve the plan once, and it builds the plan item by item. It ends in one pull request. The gate refuses an agent's push to your default branch, except the first push of commits you Allow, before any plan is approved.

    /engineering-loop:idea-to-pr add CSV export to the reports page

<picture><source media="(max-width: 600px)" srcset="docs/assets/bigger-work.svg"><img src="docs/assets/bigger-work-wide.svg" width="100%" alt="Bigger work. One idea. One plan. One pull request. 1, You: You answer. Setup, then questions about your idea. 2, Agents: Agents plan it. Every item, in order. Then a second check. 3, You: You approve. The whole plan, before the building starts. 4, Agents: Agents build it. Item by item. Scripts check each one. 5, You: You merge. One pull request for the whole idea. You also open it. It also waits for you when the run stops, and before a new project's first push. Your steps are four: approve the plan, lift a park (let a stopped item go on), Allow a new project's first push, open and merge the pull request."></picture>

<!-- video: how-it-works -->
<picture><source media="(max-width: 600px)" srcset="docs/videos/how-it-works-narrow.svg"><img src="docs/videos/how-it-works.svg" width="100%" alt="How it works. One idea. One plan. One pull request. You merge it. 1, You type one idea. 2, You answer its questions. 3, You approve the plan once. 4, Agents write tests first, then code. The gate stops a wrong action. 5, The work is verified. 6, One pull request comes back. You merge it."></picture>

More videos: [Install](docs/videos.md#install) · [Start a project](docs/videos.md#start-a-project) · [A run](docs/videos.md#a-run) · [Check and merge](docs/videos.md#check-and-merge) · [Every skill and agent, in one picture](docs/overview.md#skills-and-agents).

### What you get

After you approve the plan, it waits for you only at an Allow prompt, a merge, or one of these stops: a budget reached or unmeasurable, several failed or parked items in a row, a red project branch after a repair, a blocking security finding, a check or approval that no longer holds, a change made outside the driver, a network outage that lasts, or your own stop.

## Limits

A gate refuses the wrong actions it can read; it is not a sandbox ([Security](SECURITY.md)). Linux and Windows via WSL are supported; macOS is untested. The loop's tests pass on native Windows; a person's real run there is still missing. For now use WSL for real work. In a measured comparison of an earlier version, in December 2026, ten tasks each way, the loop and a plain agent were each fully right on 7 of 10; the loop cost a mean of 1.29 USD against 0.79, and 4 of its runs were stopped at the 60-minute limit against none. The full path and larger projects are unproven. 0.4.6 is the last version with changes: after it, only security mends. [Details](docs/quick-start.md). Pre-release.

[Quick start in full](docs/quick-start.md) · [Overview](docs/overview.md) · [Getting started](docs/getting-started.md) · [Installation](docs/installation.md) · [Concepts](docs/concepts.md) · [Reference](docs/reference.md) · [Security](SECURITY.md) · [Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md) · [All docs](docs/README.md)
