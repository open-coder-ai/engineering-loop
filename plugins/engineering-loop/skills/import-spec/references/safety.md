# import-spec: what the scripts refuse, and why `source` or `publish` stopped

In code (`${CLAUDE_SKILL_DIR}/../../scripts/import_spec_publish.py`):

1. **The source exists.** `source` stops: `[source] does not exist`.
2. **Reads stay inside the source.** `python "${CLAUDE_SKILL_DIR}/../../scripts/import_spec_publish.py" source
   [source]` (BMAD: add `--architecture [file]` when the person names one outside the source) prints the `.md` files you
   may read, one per line, and refuses the whole source on any fault below. It does not list a hidden file or folder or
   enter a linked folder. Read no file it does not list.
3. **No links.** A file that is a symbolic link is refused (`[file] is a symbolic link; import the real file`), and so
   is one outside the source folder (`[file] is outside the source folder (a linked folder); import the real files`).
4. **Size and encoding.** A file over 2,000,000 bytes (`[file] is over 2000000 bytes; it is not a spec this importer
   reads`) or not strictly UTF-8 (`[file] is not valid UTF-8; save it as UTF-8 and import again`, one line naming it)
   is refused, in the source and in what you stage.
5. **Never write over an approval.** `publish` stops when `[out]` or `[out]/project` holds `approval.json`.
6. **Never overwrite.** `publish` stops when `[out]` already holds any file it would write (`[out] already holds
   [names]: import into an empty folder, or review and merge by hand`), checks again under its lock, and never replaces
   a file another writer put there meanwhile.
7. **All or none.** A new folder is published by one rename; an existing one under a lock (`.import-spec.lock`), each
   file created only if absent, and a failure removes what this import wrote. A lock left by a stopped import is
   refused with the files it may have written; a person checks them and deletes them and the lock. Never delete it
   yourself.
8. **The destination.** `publish` refuses an `[out]` that is a file, is or lies under a symbolic link, or is not strictly
   inside a git work tree that the loop knows as the specs repo (`loop_paths.py set`; `/` is refused), or that lies under
   `.claude` or `.agents`. It refuses a work tree that is the repo you started it from or one the loop records as a
   production repo, and a split whose project folder has no layout 2 marker. Every folder and file below `[out]` is opened relative to the one before without following a
   link, so a folder swapped for a link meanwhile is refused; a file that is already there is never removed by a rollback.
9. **Exactly the right files.** `publish` takes the staged folder and refuses it unless it holds exactly the six
   project files (layout 1), or exactly the five documents, `split.md` (unless `[out]` has one; it must say
   `kind: project`) and one `[feature]/feature.md` per feature (layout 2).
10. **Layout 2 names.** `publish` refuses a split name or feature name that fails the layout's grammar or is reserved,
    a feature name already used elsewhere in the project, and a single split.

13. **Cleaned text.** In code: `publish` refuses a staged file with a control character (bidi, zero-width, soft hyphen, variation, tag and byte order mark characters too), a
    comment line that is not, whole, a line of the file's own template (a feature file: its one item comment, whose title is plain text of 200 characters at most, no `<` or `>`), a template token left in, or a table row whose cell count differs from its header, and it runs
    `check_backlog.py check` on the staged files and refuses any finding it makes (the safety checks only; it passes a draft with
    `[to fill in]` marks, and the format, the 6-Must limit among it, is the backlog challenger's to read at intake).
