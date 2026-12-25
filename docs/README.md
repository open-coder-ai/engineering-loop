# Engineering loop documentation

The engineering loop takes an idea to one governed pull request: you approve a plan once, agents build on one
branch under enforced guardrails, and you review one pull request. These pages describe what the code on `main`
does. A claim carries its evidence, and a number appears only where a run measured it.

New here? Read the [Quick start](quick-start.md), then [Getting started](getting-started.md) and [Concepts](concepts.md).

| Page | Read it to |
| --- | --- |
| [Who builds](who-builds.md) | Which model builds a run, and the runs behind the rule |
| [Limits](limits.md) | What a run does not do and does not protect you against |
| [Quick start](quick-start.md) | The two install lines, the start command, what you are asked and when, what each Allow prompt means, and Windows |
| [Videos](videos.md) | Five short videos: how it works, install, start a project, a run, check and merge |
| [Overview](overview.md) | The stages in one table, the figures, folder mode, the guardrails and the files (the README's long form) |
| [Getting started](getting-started.md) | Try a dry run, then run one feature or a whole project |
| [Installation](installation.md) | What you need, how to install, and how to check it worked |
| [Try the loop in Codex](try-in-codex.md) | Be the first to run it there: ten minutes in a project you can throw away |
| [Concepts](concepts.md) | The vocabulary: stages, agents, the gate, the specs repo, project mode |
| [Architecture](architecture.md) | How the pieces fit: skills, agents, scripts, the gate and the project steps |
| [Reference](reference.md) | The scripts a person runs, with their commands |
| [Coming from another framework](mapping.md) | Spec Kit, OpenSpec and BMAD commands, and the closest equivalent here |
| [Compatibility](compatibility.md) | Which agents and systems work, and the evidence for each |
| [Live project dry runs](dry-runs.md) | The six live runs of the built-in project case, as recorded |
| [Roadmap](roadmap.md) | What is in review, approved and proposed |
| [Decisions](decisions.md) | The public decisions behind the design |
| [Standards](STANDARDS.md) | Which standards and patterns the loop uses, plans to use and does not use |
| [Skill evals](SKILL_EVALS.md) | See how `tools/skill_eval.py` tests what an agent does with a skill: `skill_eval.py check` runs with no model, and the rule arms (gate only, gate and prose, gate and JSON) print with `run --dry`, and the paid arms (`--confirm-paid`) are the owner's command |
| [Verify record as a required check](verify-record-check.md) | An example GitHub Actions workflow you add to your own production repo to run `verify_record.py ci` as a required check; this repo does not run it |
| [Chock integration](chock-integration.md) | How the loop and the Chock guardrail tool fit together |

The plugin's own README, [`plugins/engineering-loop/README.md`](../plugins/engineering-loop/README.md), is the
long form of how each script, rule and setting works.

Project files: [Contributing](../CONTRIBUTING.md), [Security](../SECURITY.md), [Support](../SUPPORT.md),
[Governance](../GOVERNANCE.md), [Changelog](../CHANGELOG.md).

## Reading rules for these pages

- "Tested" means an automated check exercises it. "Witnessed" means it was seen in a live run. They are not the
  same, and [Compatibility](compatibility.md) says which holds for each agent and system.
- "Not documented in its README" is used for other projects, never "does not do".
- Dates are when a page or a figure was read or measured.
