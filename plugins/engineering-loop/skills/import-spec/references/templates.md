# import-spec, step 6: filling the templates

The templates are `${CLAUDE_SKILL_DIR}/../../scripts/import_spec_templates/*.md`: `brief`, `rules`, `decisions`,
`backlog` (layout 1 only), `preflight`, `human-checks`, `item` (one per item), `reference`. Layout 1 writes exactly
`brief.md`, `rules.md`, `decisions.md`, `backlog.md`, `preflight.md` and `human-checks.md`. Read each, and replace
every `__TOKEN__` by its value. A token left in a file is a fault. Values:

- `NAME` and `MILESTONE` the draft name; `SOURCE` the source; `DATE` today as `YYYY-MM-DD`; `BRANCH` step 5's.
- Text values: one line, with control characters (including U+0085, U+2028, U+2029) turned into spaces, `**` and `__`
  removed, `<!--` written `< !--`, ` · ` written ` - `, runs of spaces folded. Table cells also `|` as `\|`, and an
  empty cell is `to fill in`.
- `GOAL` the goal or `to fill in`. `USERS` rows `| who | what |` (one `| to fill in | to fill in |` row when none).
  `GOALS` rows `| G[n] | [goal] | M1 |`. `NOT_DOING` a bullet each, or `- to fill in`. `QUESTIONS` a bullet each.
- `REFERENCE` is `reference.md` with `LINES` the reference bullets, or one blank line when there are none.
- `RULES`, `DECISIONS` and `STACK` have no row at all when the draft has none (the token's line stays empty, never a
  `to fill in` row). `RULES` rows `| P[n] | [rule] | to fill in | to fill in | to fill in |`. `DECISIONS` rows `| D[n] | [text] | to fill
  in | [why] | imported |`. `STACK` rows `| [part] | [choice] | to fill in |`. `DEPENDENCIES` the names comma separated,
  or `none   <!-- to fill in -->`.
- `ITEMS` (layout 1): one `item.md` per item, IDs `W001`, `W002`, ...: `TITLE` (the ID when empty), `GOAL` or `to
  fill in`, `AFTER` the previous ID (`none` for the first), `SIZE` at least 1, `MUST` one `  - [line]` each (`  - to fill
  in` when none), `NOT_DOING` `the scope of the other items`, `GOALS` `G1, G2` of the goals it proves (`none`),
  `RULES` `P1, P2, ...` (all, or `none`), `DECISIONS` `D1, D2, ...` (all, or `none`).
- Layout 2: `backlog.md` is not written. Each item is `[feature]/feature.md`: the line `# Feature: [feature]`, the line
  `<!-- Imported item: [title, with --> written -- >]. Confirm the name: the loop runs by it. -->`, then the `item.md`
  block without its first (`### ...`) line; `ID` and `AFTER` are feature names, `NOT_DOING` is `the scope of the
  other features`. Also `split.md` holding `kind: project` (unless it exists).

Write the files into a staging folder (step 7), never straight into `[out]`, with a file-writing tool, not `sed`.

**`BRANCH` (step 5):**

- Project branch: `project/[split name]`. Layout 1: `project/[slug]`, the slug being the project name lowercased, each
  run of characters other than letters and digits one hyphen, trimmed, `imported` if nothing is left.
