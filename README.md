# Open Coder Engineering Loop

<p><img src="docs/assets/hero.png" alt="Open Coder Engineering Loop: from idea to one governed pull request. Agents build, scripts check, you merge. You approve the plan once; a lead agent runs each item of the plan in its own fresh session, and a script checks every item before it merges; you open and merge one pull request. The path of a project, left to right: idea, intake, you approve, run each item, verify, final pull request, you merge; your steps are four: approve the plan, lift a park (let a stopped item go on), Allow a first push, open and merge the pull request. Beside it a dotted ring with five numbered nodes shows what one run does for one item of the plan, each in its own fresh session, until the plan is done: 1 checks, 2 item session, 3 merge check, 4 guard scan, 5 deliver." width="100%"></p>

**From one idea to one pull request. Agents do the work, scripts check it, you merge it.**

Engineering Loop is a plugin for a coding agent. You tell it your idea and answer its questions at the start. You approve the plan once. Then it builds and checks the work, and you merge one pull request.

## Quick start

    /plugin marketplace add open-coder-ai/engineering-loop
    /plugin install engineering-loop@engineering-loop

    /engineering-loop:idea-to-pr add CSV export to the reports page

**A small change?** Use the small path, for one small, low-risk task. You still approve a short plan, and you still merge.

    /engineering-loop:run --quick add a --json flag to the report command

<p><img src="docs/assets/answer-once.png" alt="Answer at the start, it runs, you merge one pull request. 1. You answer at the start: one setup message, then the intake's questions, then you read the plan and approve it at the prompt. 2. It runs: a lead agent runs each item in its own fresh session; a script checks every item before it joins the branch. 3. You merge one pull request: the way the work reaches your default branch; the gate refuses an agent's push, except the first push of commits you Allow, before any plan is approved. Your steps are four: approve the plan, let a stopped item go on, Allow a new project's first push, open and merge the one pull request." width="100%"></p>

<!-- video: how-it-works -->
<p><a href="docs/videos/how-it-works.mp4"><img src="docs/videos/how-it-works.gif" width="100%" alt="How it works, in 40 seconds"></a></p>

▶ Full video: click to open it.

More videos: [Install](docs/videos.md#install) · [Start a project](docs/videos.md#start-a-project) · [A run](docs/videos.md#a-run) · [Check and merge](docs/videos.md#check-and-merge)

<p><img src="docs/assets/skills-and-agents.png" width="100%" alt="The plugin's 14 skills in the order a person meets them, with its 17 agents under the skill that starts each. Each agent has a letter and a colour for its model group: E explore, W write, R review. The lead runs every skill."></p>

## What you get

- Questions come at the start: one setup message, then the intake's questions.
- Scripts check every item. A gate refuses the wrong actions it can read. You merge one pull request.
- Specs, plans and records stay out of your project, in a separate specs repo.

After you approve the plan, it waits for you only at an Allow prompt, a merge, or one of these stops:

- a budget reached or unmeasurable
- several failed or parked items in a row
- a red project branch after a repair
- a blocking security finding
- a check or approval that no longer holds
- a change made outside the driver
- a network outage that lasts
- your own stop

Linux and Windows via WSL are supported; macOS is untested; native Windows is not supported yet. Pre-release.

[Quick start in full](docs/quick-start.md) · [Overview](docs/overview.md) · [Getting started](docs/getting-started.md) · [Installation](docs/installation.md) · [Concepts](docs/concepts.md) · [Reference](docs/reference.md) · [Security](SECURITY.md) · [Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md) · [All docs](docs/README.md)
