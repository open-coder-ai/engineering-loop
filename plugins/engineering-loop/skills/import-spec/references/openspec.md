# import-spec, step 2: reading an OpenSpec change folder

### OpenSpec (`proposal.md`, `design.md`, `tasks.md`, `specs/`)

- **Name:** the text of the first `# ` heading with a leading `Proposal:` removed; the folder name only when there is no
  `# ` heading. Source: `OpenSpec change folder [folder name]` (the folder's own name, not the heading).
- **Goal:** the first paragraph of the `## Intent` or `## Why` section; none: ask `proposal.md has no Intent or Why
  paragraph: write the brief's Goal`.
- **Not doing:** bullets after an `Out of scope` line in `## Scope` (until an `In scope` line), and the bullets of an
  `## Out of scope` section.
- **Reference lines:** each bullet of `## What Changes` as `What changes: [text]`; the `## Approach` paragraph as
  `Approach: [text]`.
- **Decisions:** each `###` heading `Decision: x` in `design.md`: decision `x`, why the first sentence (at most 240
  characters) of its first paragraph, else `to fill in`. No `design.md`: ask `design.md is missing: record the
  technical choices in decisions.md`.
- **Requirements:** in each `[domain]/spec.md` of the `specs` folder inside the change (do not enter a linked one), under `## ADDED Requirements`,
  `## MODIFIED Requirements` or `## Requirements`, each `###` heading `Requirement: [name]` with its first paragraph and
  its `####` scenarios (`[Scenario title]: [steps joined by ", "]`, steps being the scenario's bullets). A requirement
  under `## REMOVED Requirements` gets no item: ask `specs/[domain]: requirement '[name]' is removed; no item is
  written for a removal, add one`.
- **Goals:** one per requirement, `[domain]: [name]` and ` - [first sentence of its text]` when it has one.
- **Items, from `tasks.md`:** each `## ` group with checkbox tasks (leading numbers like `1.2` removed) is an item
  titled by the group (number removed; the change name when the tasks have no group), goal `[title]: every task of this
  group is done.`, `Must` the task texts, size the task count. It proves each requirement whose name shares a word of
  four letters or more with the group's title and tasks. Over 6 tasks: rule 14 and ask `W[nnn] has [n] tasks, over the
  limit of 6: split it`. No `tasks.md` or no tasks: ask `tasks.md is missing or lists no task: one item per
  requirement, sized by its number of Must lines`, and make one item per requirement: title its name, goal its text,
  `Must` its scenarios (the name when none), proving that requirement.
