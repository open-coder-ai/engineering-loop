# import-spec, step 2: reading a Spec Kit folder

### Spec Kit (`spec.md`, `plan.md`, `tasks.md`)

- **Name:** the text of the first `# ` heading with a leading `Feature Specification:` removed (the heading `# Feature
  Specification: Shared list` gives `Shared list`); the folder name only when there is no `# ` heading. Source: `Spec Kit feature
  folder [folder name]`.
- **Stories:** each `###` heading `User Story N - [title] (Priority: Pn)`. Story goal text: its first paragraph.
  `Must`: `Independent test: [text]` from its `**Independent Test**` line, then each numbered `Given ...` scenario,
  the number removed. A story with no scenario: ask `spec.md: user story N has no acceptance scenario; write what a
  test can prove`.
- **Goal:** the `**Input**:` line, without `User description:` and its quotes. If absent or `$ARGUMENTS`, use the
  first story's text and ask `brief.md: Goal is the first user story's text; write three or four sentences on what
  exists when done`.
- **Goals:** one per story, `[title]: [story text]` and ` (Pn)` when it has a priority.
- **Not doing:** bullets of the `## Assumptions` section that say out of scope, not in scope or not supported.
- **Questions:** each `[NEEDS CLARIFICATION: x]` in `spec.md` or `plan.md`, as `spec.md: x` or `plan.md: x`.
- **Reference lines:** the `- **FR-...` and `- **SC-...` bullets under `## Requirements` and `## Success Criteria`;
  each bullet of `### Edge Cases` as `Edge case: [text]`.
- **plan.md `## Technical Context`:** each `**Part**: value`. A value that is empty, `N/A`, `none`,
  `NEEDS CLARIFICATION` or in `[brackets]` is a question `plan.md: [Part] is not set; decide it and record it in
  decisions.md`. Any other is a decision `[Part]: [value]` (why: `imported from plan.md Technical Context`) and a
  stack row (Part, value); `Primary Dependencies` also gives the allowed dependencies, split on commas. No `plan.md`:
  ask `plan.md is missing: record the stack in decisions.md`.
- **Items, from `tasks.md`:** each `## Phase N: title` section holds tasks `- [ ] T001 [P] [US1] text`. A phase whose
  tasks are tagged `[USn]` for exactly one story is that story's item: its title, goal text and `Must` lines (the
  phase's task texts when the story has none), size the task count, proves that story. Any other phase is an item
  titled by the phase (`Setup` when it has none), goal `[title]: the tasks of this phase are done.`, `Must` the task
  texts, size the task count, proving the stories its tasks are tagged with. A story no phase covered gets an item
  after them (size: its `Must` count) and the question `W[nnn] comes from a user story that tasks.md does not cover;
  its size is the number of Must lines, not an estimate`. No `tasks.md` or no tasks: ask `tasks.md is missing or lists
  no task: each item's size is its number of Must lines, not an estimate`, and make one item per story.
