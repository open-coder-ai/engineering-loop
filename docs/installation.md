# Installation

## What you need

| Need | Detail |
| --- | --- |
| An agent | Claude Code is the one the loop is built for and has been run in. Ten more are packaged and not yet tried; see [Compatibility](compatibility.md) |
| `git` | Any recent version |
| GitHub CLI (`gh`) | Signed in. Setup tests it with a real call to your repo |
| Python | 3.9 or later, as the plugin README states. The scripts use the standard library only; nothing is installed with `pip`. The live runs used Python 3.14.3 |
| An operating system | Linux. macOS is untested. Windows is not supported yet, because its test suite and strict mode are not green there |
| Your project's own toolchain | Whatever runs its tests |

Chock is optional. See [Chock integration](chock-integration.md).

## Claude Code

```
/plugin marketplace add open-coder-ai/engineering-loop
/plugin install engineering-loop@engineering-loop
```

The commands then appear as `/engineering-loop:setup`, `:run`, `:idea-to-pr`, `:dry-run` and the stage names.

## Another agent

Each of the other ten agents installs from its own command, or from a folder built on your machine. The table is in
[`plugins/engineering-loop/README.md`](../plugins/engineering-loop/README.md) under "Supported agents". None of them
has been installed. The project's run step starts its item sessions with a headless command that is known for Claude Code
only (`plugins/engineering-loop/scripts/headless.json` holds one entry, `claude`); for another agent you would pass
your own `--agent-command` to the older driver, `project_run.py`, and that has not been tried.

Antigravity and Goose need a folder built first:

```
python tools/build_packaging.py --build goose --out <folder>
```

## Check that it worked

1. Run `/engineering-loop:dry-run`. It builds a sandbox, runs the whole loop on a small built-in case, and ends
   with `dry run: PASS` or `FAIL`. It touches none of your repos.
2. Run `python3 -m unittest discover -s tests` in a clone of this repo to run the unit tests of the scripts. The
   whole suite takes 47 to 53 minutes as one job on a hosted runner (`AGENTS.md`); run the modules you care about
   with `python3 -m unittest tests.<module>`.

## Update

While the version is frozen, an installed copy does not pick up new commits by itself. Claude Code's plugin cache
is keyed by version (`~/.claude/plugins/cache/<marketplace>/<plugin>/<version>/`), and the plugin's version stays
`0.1.0` until the maintainer starts release preparation (`tools/release_phase.json`). To pick up changes, in a
terminal (these subcommands are in `claude plugin --help` and `claude plugin marketplace --help` of the Claude Code
that CI pins):

```
claude plugin marketplace update engineering-loop
claude plugin uninstall engineering-loop@engineering-loop
claude plugin install engineering-loop@engineering-loop
```

The first command refreshes the marketplace's copy of this repository, the second removes the installed plugin, the
third installs the refreshed one. If a run still behaves like old code, delete the `0.1.0` folder in the cache path
above and install again. That the cache is keyed by version is what this repository's checks and notes assume; it was
not verified on a real install for this page.

## Where the loop keeps its files

| Where | What |
| --- | --- |
| Your production repo | code and tests, on `loop/` branches, through a pull request; the gate refuses loop files in it |
| A specs repo you choose | specs, plans, verify records, run summaries, the project's settings file, project folders |
| `~/.engineering-loop/` | the saved link from a repo to its specs repo, the gate's hook marker, the project's lock and stop files, the record of which folders are in folder mode and their snapshots, the verify checkouts' registry, and the close-review findings a person accepted |

If you name no specs repo, the loop uses a local one at `~/.engineering-loop/specs`, which has no remote.
