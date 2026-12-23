# import-spec, step 2: reading a BMAD PRD

### BMAD (a PRD, and its architecture file)

- **Name:** the text of the PRD's first `# ` heading with a leading `PRD:` or `Product Requirements Document:` removed (also
  with `-` or an en or em dash after it); the file name without `.md` only when there is no `# ` heading. Source: `BMAD PRD [file name]`, then ` and architecture file
  [name]` when there is one.
- **Goal:** the first paragraph of the first `##` section whose title starts with Problem, Goals and Background,
  Background, Summary or Overview (`## Problem and users` starts with Problem); none: ask `prd: no problem statement was found; write the brief's Goal`.
- **Users:** the rows of the first table in that section, else in a section whose title starts with Users, header row skipped: (first cell, second
  cell). None: ask `brief.md: Users is empty; the PRD names no user table`.
- **Goals:** each `OKR-n` named in the `##` section whose title holds `OKR`, as `OKR-n: [text after it]` with the text
  exactly as written (an `[ASSUMPTION...]` bracket in it stays); none: each
  `FR-n` (or `E1-FR-n`) line, as `[id]: [text]`.
- **Not doing:** the bullets of `## Scope` that follow a line saying non-goals, out of scope or not doing.
- **Rules:** each `INV-n` named in the `## Invariants` section, as `INV-n: [text after it]`.
- **Questions**, in this order: for each line of the PRD in file order, one holding `[ASSUMPTION...]` gives `prd: assumption
  to confirm: [line]` and one holding `OQ-n` gives `prd: open question: [line]`, where `[line]` has the whole
  `[ASSUMPTION...]` bracket removed (its text too), leading `-`, `*`, `#` and spaces and trailing spaces removed (one line
  can give both); then each bullet of `## Deferred` gives `prd: deferred: [text]`, even when the same text was asked
  already as an open question.
- **Items:** each epic of `## Epic map` or `## Epic list` (table row, bullet or heading starting `E1` or `Epic 1`; in
  `E01 Plant list: a person adds plants (OKR-1)` the name is `Plant list` and the description is `a person adds plants
  (OKR-1)`): title the epic's name; goal `[title]: [sentence]` and the `Must` line `[sentence]`, where `[sentence]` is the description
  as written up to its first full stop followed by a space (at most 240 characters), nothing added (no full stop) and
  nothing removed (keep `(OKR-1)`); size 1, proving each `OKR-n` it names. None: ask `prd: no epic map was found; write the backlog items`; otherwise
  ask `backlog.md: each item's size is its number of Must lines, not an estimate; set it`.
- **Architecture file:** each `###` heading naming `AD-n` is a decision (the heading's text after the id; why the
  first sentence of its first paragraph, else `to fill in`); an `AD-n` named elsewhere only, a decision with why `to
  fill in`. No architecture file: ask `decisions.md: no architecture file was given (--architecture FILE); record the
  architectural choices`.
