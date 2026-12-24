<picture><source media="(max-width: 600px)" srcset="docs/assets/hero-narrow.svg"><img src="docs/assets/hero.svg" width="100%" alt="Open Coder Engineering Loop, a plugin for coding agents. Agents build it. You merge it. On a small task you approve a short brief first. Then tests, code, review and one pull request. Four labels: You approve, Tests first, Fresh review, You merge. An example card. One small task: Join words with hyphens. YOU APPROVE: A short brief: what changes, how it is tested. YOU GET: One pull request, tested and reviewed. Start with /engineering-loop:run"></picture>

# Open Coder Engineering Loop

**Give a coding agent one small task. Approve a short brief. Merge one pull request.**

A plugin for coding agents. Agents write the brief, the tests and the code. Fresh agents review and verify them, and scripts check the steps. Pre-release.

## Quick start

Today it runs in Claude Code. Packages for ten other agents are included, but nobody has tried them yet. In Claude Code, type these in your project's folder:

    /plugin marketplace add open-coder-ai/engineering-loop
    /plugin install engineering-loop@engineering-loop

    /engineering-loop:run make slugify join words with hyphens

You need Claude Code on Linux or Windows via WSL (native Windows: small tasks only; macOS is untested), `git` with your name and email, the GitHub CLI signed in (`gh auth login`), Python 3.9 or later, and a project with tests and an `origin` on GitHub. The first time, setup starts by itself and sends you one message with its questions.

> **Is it a stranger's code?** Take care before you use this plugin on it. Code you don't know can hold text and files made to trick tools and AI agents, not only people. The loop works in the project: it runs the project's tests and commands with your rights. Its guard stops many dangerous commands, not all of them.
> - Know where the code comes from and what it is, before you start.
> - Open it in a throwaway place, such as a container or a cloud session, not beside your own files and keys.
> - Keep this plugin up to date.

## What happens

<picture><source media="(max-width: 600px)" srcset="docs/assets/small-task.svg"><img src="docs/assets/small-task-wide.svg" width="100%" alt="What happens. One small task. Three steps. 1, You: You approve a brief. What changes, how it is tested. Nothing is built before that. 2, Agents: Agents build it. Tests first, then the code. Fresh agents review it. 3, You: You merge. One pull request. The merge is yours."></picture>

1. **You approve a brief.** What will change, how it will be tested, which files. A second agent reads it critically. You approve it at an Allow prompt; nothing is built before that. If it is wrong, deny it and say what to change.
2. **Agents build it.** The new tests must fail first. Then they are locked and the code is written. A reviewer reads the change. A verifier that did not build it checks each requirement.
3. **You merge.** The pull request is on a `loop/<name>` branch, and the loop watches CI.

## What it asks of you

- Once per project: one setup message (models, budget, test command, git hooks); "yes" takes every default.
- For each task: you confirm a short name it proposes.
- One approval: the brief. A question only when the answer changes what is built.
- The merge.

In auto mode Claude Code asked one or two permission prompts in our runs. In the default (Manual) mode it asks before nearly every step (62 prompts in one run). The approval needs a person: it does not work with `claude -p`, `dontAsk` or `bypassPermissions`, and without a person at the prompt (`claude -p`, `dontAsk`, a schedule) use `/engineering-loop:run --full ...`.

## Your repository's rules

In Claude Code the plugin reads simple rules from your README, CONTRIBUTING, AGENTS.md and CLAUDE.md (sign-off, a file not to edit, no push, no new package). A commit without the sign-off is refused; for the others you are asked first, and the answer ends by saying what happened. It says nothing when unsure.

## What counts as small

One task: up to 3 requirements and 5 files, one module. Nothing that would break a user outside your repository (a route, command, export, format or published package), no stored data, configuration or CI change, and nothing high-risk. A bigger task gets the reasons and an offer of the longer full path (to start there, add `--full`); you decide. It never switches on its own.

## What it costs

The last four live runs, of two small tasks, reached the pull request: 3.75 to 4.34 USD and 629 to 704 seconds each (measured 2026-12-22, one run each, not a rate; list prices). An earlier run stopped at the brief (0.618 USD). [The measurements](docs/measurements/quick-path-third.md).

## What it leaves behind

- A branch and a pull request in your project.
- The brief and records in a separate specs repository next to your project, not inside it.
- Git hooks in your clone, only if you said yes.

## Bigger work

For an idea that needs several items, `idea-to-pr` asks its questions at the start (one setup message, then the intake's), you approve the plan once, and it builds the plan item by item. It ends in one pull request. The gate refuses an agent's push to your default branch, except the first push of commits you Allow, before any plan is approved.

    /engineering-loop:idea-to-pr add CSV export to the reports page

<picture><source media="(max-width: 600px)" srcset="docs/assets/bigger-work.svg"><img src="docs/assets/bigger-work-wide.svg" width="100%" alt="Bigger work. One idea. One plan. One pull request. 1, You: You answer. Setup, then questions about your idea. 2, Agents: Agents plan it. Every item, in order. Then a second check. 3, You: You approve. The whole plan, before the building starts. 4, Agents: Agents build it. Item by item. Scripts check each one. 5, You: You merge. One pull request for the whole idea. You also open it. It also waits for you when the run stops, and before a new project's first push. Your steps are four: approve the plan, lift a park (let a stopped item go on), Allow a new project's first push, open and merge the pull request."></picture>

<!-- video: how-it-works -->
<picture><source media="(max-width: 600px)" srcset="docs/videos/how-it-works-narrow.svg"><img src="docs/videos/how-it-works.svg" width="100%" alt="How it works. One idea. One plan. One pull request. You merge it. 1, You type one idea. 2, You answer its questions. 3, You approve the plan once. 4, Agents write tests first, then code. The gate stops a wrong action. 5, The work is verified. 6, One pull request comes back. You merge it."></picture>

More videos: [Install](docs/videos.md#install) · [Start a project](docs/videos.md#start-a-project) · [A run](docs/videos.md#a-run) · [Check and merge](docs/videos.md#check-and-merge)

[Every skill and agent, in one picture](docs/overview.md#skills-and-agents).

### What you get

After you approve the plan, it waits for you only at an Allow prompt, a merge, or one of these stops: a budget reached or unmeasurable, several failed or parked items in a row, a red project branch after a repair, a blocking security finding, a check or approval that no longer holds, a change made outside the driver, a network outage that lasts, or your own stop.

## Limits

A gate refuses the wrong actions it can read; it is not a sandbox ([Security](SECURITY.md)). Linux and Windows via WSL are supported; macOS is untested. Native Windows is supported for small tasks (the small path): its test walk passes on GitHub's Windows machines. On 2026-12-23 one real run on native Windows reached its pull request, on the full path. The small path has not finished a real run there yet. [Details](docs/quick-start.md). Pre-release.

[Quick start in full](docs/quick-start.md) · [Overview](docs/overview.md) · [Getting started](docs/getting-started.md) · [Installation](docs/installation.md) · [Concepts](docs/concepts.md) · [Reference](docs/reference.md) · [Security](SECURITY.md) · [Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md) · [All docs](docs/README.md)
