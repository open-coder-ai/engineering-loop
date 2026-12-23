# Open Coder Engineering Loop

<picture><source media="(max-width: 600px)" srcset="docs/assets/small-task.png"><img src="docs/assets/small-task-wide.png" width="100%" alt="One small task, one pull request. Eight steps from top to bottom: your request (one command, one sentence), a short brief (what changes, how it is tested, which files), you approve it (nothing is built before you allow it), tests first (they must fail, then they are locked), code, review and check (fresh agents review and verify the change), one pull request on a new branch of your project, you merge. Your steps are the request, the approval and the merge."></picture>

**Give a coding agent one small task. Approve a short brief. Merge one pull request.**

Engineering Loop is a plugin for Claude Code. There are packages for ten other agents, but nobody has tried them yet. Agents write the brief, the tests and the code, fresh agents review and verify them, and scripts check the steps. Pre-release.

## Quick start

Type these in Claude Code, in your project's folder:

    /plugin marketplace add open-coder-ai/engineering-loop
    /plugin install engineering-loop@engineering-loop

    /engineering-loop:run make slugify join words with hyphens

You need Claude Code on Linux or Windows via WSL (native Windows: small tasks only; macOS is untested), `git` with your name and email, the GitHub CLI signed in (`gh auth login`), Python 3.9 or later, and a project with tests and an `origin` on GitHub. The first time, setup starts by itself and sends you one message with its questions.

## What happens

1. **A brief.** What will change, how it will be tested, which files. A second agent reads it critically.
2. **You approve it** at an Allow prompt. Nothing is built before that. If it is wrong, deny it and say what to change.
3. **Tests, then code.** The new tests must fail first. Then they are locked and the code is written.
4. **Review and check.** A reviewer reads the change. A verifier that did not build it checks each requirement.
5. **A pull request** on a `loop/<name>` branch. The loop watches CI. You merge.

## What it asks of you

- Once per project: one setup message (models, budget, test command, git hooks); "yes" takes every default.
- For each task: you confirm a short name it proposes.
- One approval: the brief. A question only when the answer changes what is built.
- The merge.

In auto mode Claude Code asked one or two permission prompts in our runs. In the default (Manual) mode it asks before nearly every step (62 prompts in one run). The approval needs a person: it does not work with `claude -p`, `dontAsk` or `bypassPermissions`, and without a person at the prompt (`claude -p`, `dontAsk`, a schedule) use `/engineering-loop:run --full ...`.

## What counts as small

One task: up to 3 requirements and 5 files, one module. No change to a public interface, stored data, configuration or CI, and nothing high-risk. A bigger task gets the reasons and an offer of the longer full path (to start there, add `--full`); you decide. It never switches on its own.

## What it costs

The last four live runs, of two small tasks, reached the pull request: 3.75 to 4.34 USD and 629 to 704 seconds each (measured 2026-12-22, one run each, not a rate; list prices). An earlier run stopped at the brief (0.618 USD). [The measurements](docs/measurements/quick-path-third.md).

## What it leaves behind

- A branch and a pull request in your project.
- The brief and records in a separate specs repository next to your project, not inside it.
- Git hooks in your clone, only if you said yes.

## Bigger work

For an idea that needs several items, `idea-to-pr` asks its questions at the start, you approve the plan once, and it builds the plan item by item. It ends in one pull request.

    /engineering-loop:idea-to-pr add CSV export to the reports page

<p><img src="docs/assets/hero.png" alt="Open Coder Engineering Loop: from idea to one governed pull request. Agents build, scripts check, you merge. You approve the plan once; a lead agent runs each item of the plan in its own fresh session, and a script checks every item before it merges; you open and merge one pull request. The path of a project, left to right: idea, intake, you approve, run each item, verify, final pull request, you merge; your steps are four: approve the plan, lift a park (let a stopped item go on), Allow a first push, open and merge the pull request. Beside it a dotted ring with five numbered nodes shows what one run does for one item of the plan, each in its own fresh session, until the plan is done: 1 checks, 2 item session, 3 merge check, 4 guard scan, 5 deliver." width="100%"></p>

<p><img src="docs/assets/answer-once.png" alt="Answer at the start, it runs, you merge one pull request. 1. You answer at the start: one setup message, then the intake's questions, then you read the plan and approve it at the prompt. 2. It runs: a lead agent runs each item in its own fresh session; a script checks every item before it joins the branch. 3. You merge one pull request: the way the work reaches your default branch; the gate refuses an agent's push, except the first push of commits you Allow, before any plan is approved. Your steps are four: approve the plan, let a stopped item go on, Allow a new project's first push, open and merge the one pull request." width="100%"></p>

<!-- video: how-it-works -->
<p><a href="docs/videos/how-it-works.mp4"><img src="docs/videos/how-it-works.gif" width="100%" alt="How it works, in 40 seconds"></a></p>

▶ Full video: click to open it.

More videos: [Install](docs/videos.md#install) · [Start a project](docs/videos.md#start-a-project) · [A run](docs/videos.md#a-run) · [Check and merge](docs/videos.md#check-and-merge)

<p><img src="docs/assets/skills-and-agents.png" width="100%" alt="The plugin's 14 skills in the order a person meets them, with its 17 agents under the skill that starts each. Each agent has a letter and a colour for its model group: E explore, W write, R review. The lead runs every skill."></p>

### What you get

After you approve the plan, it waits for you only at an Allow prompt, a merge, or one of these stops: a budget reached or unmeasurable, several failed or parked items in a row, a red project branch after a repair, a blocking security finding, a check or approval that no longer holds, a change made outside the driver, a network outage that lasts, or your own stop.

## Limits

A gate refuses the wrong actions it can read; it is not a sandbox ([Security](SECURITY.md)). Linux and Windows via WSL are supported; macOS is untested. Native Windows: the small path passes its test walk on GitHub's Windows machines, with stand-ins for `gh` and the agents (0.3.148, 2026-12-23: 8,434 of the 8,436 tests that run there pass; 903 more are skipped on Windows, most because they use POSIX shell scripts or signals); nobody has used the small path there yet. Projects (`idea-to-pr`) and `--full` are not supported on native Windows yet: 2 of their tests are still red there. Pre-release.

[Quick start in full](docs/quick-start.md) · [Overview](docs/overview.md) · [Getting started](docs/getting-started.md) · [Installation](docs/installation.md) · [Concepts](docs/concepts.md) · [Reference](docs/reference.md) · [Security](SECURITY.md) · [Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md) · [All docs](docs/README.md)
