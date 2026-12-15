# Migrating a layout-1 project

Read only when `loop_migrate.py` is to run on a layout-1 project (`SKILL.md`, Files).

- Naming a layout-1 project's items for the migration: when the dry run of `loop_migrate.py` says "not chosen"
  for an item, dispatch one sub-agent with only `[project]/project/backlog.md`. It writes
  `~/.engineering-loop/migrate/[project]-names.json`: {"names": {"W001": "name"}, "from": {"W001": "the line"}}
  with one name per item from its Goal or title: 3 to 48 lowercase letters, digits and single hyphens, no
  reserved word, none twice, never the split's name. Show the person the names and the line each came from;
  they change any they want. Then run the dry run again with one `--name W001=name` per item. The script
  refuses a bad or taken name; take another from the person, never add a suffix yourself.
- Showing the migration plan: run `loop_migrate.py --repo [production repo] --json` (with the `--name` options),
  save its output to `~/.engineering-loop/migrate/[project]-plan.json`, and dispatch one sub-agent with only that
  file. It writes `[project]-plan.md` beside it, one line per move: `- project/ -> [split]/ ([kind] project)`,
  `- W001 (title) -> [split]/[name]/feature.md` for each item, `- ids in [document] become feature names` for each
  document listed, `- [old] -> [split]/[old]/` for each legacy folder, `- [old] -> single/[old]/` for each single
  folder, and, when there are items, `- approval: not carried over; approve the split and its features again`.
  Show the person that text and the JSON path. Run `--apply` only when the person says so.
