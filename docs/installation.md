# Installation

## What you need

| Need | Detail |
| --- | --- |
| An agent | Claude Code is the one the loop is built for and has been run in. Ten more are packaged and not yet tried; see [Compatibility](compatibility.md) |
| `git` | Any recent version |
| GitHub CLI (`gh`) | Signed in. Setup tests it with a real call to your repo |
| Python | 3.9 or later, as the plugin README states. The scripts use the standard library only; nothing is installed with `pip`. The live runs used Python 3.14.3 |
| An operating system | Linux. macOS is untested. Native Windows has not had a real run of this version yet; projects and `--full` are not supported there, because the whole test suite is not reliably green and strict mode needs Linux |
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
has been installed. For Codex there is a page of steps: [Try the loop in Codex](try-in-codex.md). The project's run step starts its item sessions with a headless command that is known for Claude Code
only (`plugins/engineering-loop/scripts/headless.json` holds one entry, `claude`); for another agent you would pass
your own `--agent-command` to the older driver, `project_run.py`, and that has not been tried.

Antigravity and Goose need a folder built first:

```
python tools/build_packaging.py --build goose --out <folder>
```

## Check that it worked

1. Run `/engineering-loop:dry-run`. It builds a sandbox, runs the whole loop on a small built-in case, and ends
   with `dry run: pass` or `dry run: fail`. It touches none of your repos.
2. Run `python3 -m unittest discover -s tests` in a clone of this repo to run the unit tests of the scripts. The
   whole suite takes 47 to 53 minutes as one job on a hosted runner (`AGENTS.md`); run the modules you care about
   with `python3 -m unittest tests.<module>`.

## Update

An installed copy does not pick up new commits by itself. Claude Code's plugin cache
is keyed by version (`~/.claude/plugins/cache/<marketplace>/<plugin>/<version>/`), and every change to the plugin
raises its version (`tools/release_phase.json` is open), so a new version installs into a new folder. To pick up changes, in a
terminal (these subcommands are in `claude plugin --help` and `claude plugin marketplace --help` of the Claude Code
that CI pins):

```
claude plugin marketplace update engineering-loop
claude plugin uninstall engineering-loop@engineering-loop
claude plugin install engineering-loop@engineering-loop
```

The first command refreshes the marketplace's copy of this repository, the second removes the installed plugin, the
third installs the refreshed one. If a run still behaves like old code, delete the old version's folder in the cache path
above and install again. That the cache is keyed by version is what this repository's checks and notes assume; it was
not verified on a real install for this page.

## Where the loop keeps its files

| Where | What |
| --- | --- |
| Your production repo | code and tests, on `loop/` branches, through a pull request; the gate refuses loop files in it |
| `.engineering-loop/` in the project | the loop's notes, a git repository of its own that your project's git leaves out (one line in `.git/info/exclude`; no file of the project changes): points, specs, plans, verify records, run summaries, the project's settings file |
| `<project>-specs` beside the project | the notes of a project of several features, or of one set up before; also where the folder inside can't be (below) |
| `~/.engineering-loop/` | the saved link from a repo to its specs repo, the copy of the full path's notes in the project (`witness/`), the gate's hook marker, the project's lock and stop files, the record of which folders are in folder mode and their snapshots, the verify checkouts' registry, and the close-review findings a person accepted |

Before the first run a card says all this for your project and asks once. The notes go elsewhere when:

- you name a folder (`--specs <folder>`, or say it when the card asks);
- the project has a `.engineering-loop` that the loop can't recognise as its own (nothing in it is read), its `.gitignore` would
  put the folder into your commits, or it is your home folder: then `<project>-specs` beside it;
- you work on a larger project with several features (`idea-to-pr`): it needs a specs repo with a remote, outside the
  project. If the notes lie in the project already, it stops before anything is made and names the one command that
  gives it a folder beside, for when no run is open. The notes in the project stay there; from then on every run uses
  the new folder;
- the project was set up with a folder beside it: it keeps the folder it has. Nothing is moved.

A command that goes over the whole project can reach the notes in it too. So the loop keeps a copy of the full path's
notes in `~/.engineering-loop/` and looks at it before it goes by them. The tests lock, approvals and the run log are
the loop's own: one that was changed or deleted is put back. Specs, plans and other texts are yours to edit; one comes
back only when it is gone and its removal was not committed in the notes' own git. The run says in one line what was put
back and names the folder that holds the version it found, as plain files. If the copy is missing, damaged or older than the notes, the run stops and
says what to do. Notes and `~/.engineering-loop/` restored together from one backup are taken as they were then.

Each clone and each copy of a project has its own notes; a linked worktree uses its main checkout's. A project you move
or rename finds its notes again; where the loop can't tell a moved project from a copy, it asks you. **Archives, plain copies and Docker builds of the project folder take the notes along**:
leave `.engineering-loop` out of them (`.dockerignore`, `--exclude`). `git clean -fdx` and `git stash` leave the
folder alone. **`git clean -ffdx` deletes it, with the history of the notes**; a run that is open then goes on: for a
small run the loop puts back its settings and points, and builds again what it kept no copy of; for the full path it puts
back the notes with their history, their git settings and the run's working files, as they were after its last step. While a small run is open, another
folder for the notes is not taken: finish or drop the run first. Tools that walk the project without asking
git may see it: Prettier does, so add `.engineering-loop` to `.prettierignore` if it reports the notes.

## Repository rulesets for the default and project branches

The gate refuses an agent's push to the default branch, but it reads command text and cannot see every way a program
can push (`SECURITY.md`). What GitHub itself refuses is the backstop, and only you can set it up. This section gives
the settings and the commands. Nothing here was run by this repository: no test applies a ruleset to a real repo, so
every statement about GitHub's behaviour carries its basis. **vendor docs, untested here** means the GitHub REST or
settings documentation says so and no test or recorded run in this repo exercises it; it stays that way until an
adopter measures it and reports back. **unmeasured** means nobody has looked. Applying these rulesets does not make
the loop safe: the only thing that checks them is preflight's report of what GitHub says is in force, and that report is
not a verdict.

You need a token that is an admin of the repo to create a ruleset ("Administration" repository permission, write;
vendor docs, untested here). Use it for this setup only, never as the loop's token (see "A separate identity for the
loop" below).

### The settings

| Setting | Default branch | `project/*` branches | Basis |
| --- | --- | --- | --- |
| Deletion blocked (`deletion` rule) | yes | yes | vendor docs, untested here |
| Force pushes blocked (`non_fast_forward` rule) | yes | yes | vendor docs, untested here |
| Pull request required (`pull_request` rule) | yes, at least one approving review | no: see the note below | vendor docs, untested here |
| Required status checks, pinned to an `integration_id` | yes | no: see the note below | vendor docs, untested here |
| Bypass actors | none (`"bypass_actors": []`) | none | vendor docs, untested here |
| A pushed ref's rule applies to the loop's token | not measured | not measured | unmeasured |

Why the project branches get no pull request and no required checks: the run step delivers each item to its project
branch by fast-forward push, not through a pull request (`docs/reference.md`). A rule that requires a pull request or
a check on that branch is expected to refuse the run step's own push (vendor docs, untested here), so the project
ruleset blocks deletion and rewriting only. The default branch is where a person merges the one pull request the
project ends with. Preflight reads the rulesets and, separately, classic branch protection, and it prints `absent` only when every source it reads says so. A `gh api` call that exits non-zero reads as not read, so on a setup with rulesets only, where GitHub is expected to answer 404 for the classic protection of a branch that has none (vendor behaviour, not measured here), the line is expected to be `rule project/<name> pull request required: unmeasured (classic answer not read)`, before and after the branch exists, and the same for the default branch; `absent` appears only when the classic answer is read (`docs/reference.md`). The same holds for `required status checks` on the project branch. Both are the expected lines for this setup, not findings.

The required check's `integration_id` is the id of the GitHub App that reports the check. A required check without it
accepts a check of that name from any source (vendor docs, untested here). Preflight prints the id GitHub holds for
each required check (`integration_id <n>`, or `no integration_id`); put the number it prints, or the id of your CI's
app, in the JSON below in place of `123456`, and the name of your CI job in place of `ci`. Whether a workflow runs on
pull requests at all is not read by these rules; see step 7 of `idea-to-pr`.

### The default branch

Save this as `default-branch-ruleset.json`:

```json
{
  "name": "engineering-loop: default branch",
  "target": "branch",
  "enforcement": "active",
  "bypass_actors": [],
  "conditions": {
    "ref_name": {
      "include": ["~DEFAULT_BRANCH"],
      "exclude": []
    }
  },
  "rules": [
    {"type": "deletion"},
    {"type": "non_fast_forward"},
    {
      "type": "pull_request",
      "parameters": {
        "required_approving_review_count": 1,
        "dismiss_stale_reviews_on_push": true,
        "require_code_owner_review": false,
        "require_last_push_approval": true,
        "required_review_thread_resolution": false
      }
    },
    {
      "type": "required_status_checks",
      "parameters": {
        "strict_required_status_checks_policy": false,
        "required_status_checks": [
          {"context": "ci", "integration_id": 123456}
        ]
      }
    }
  ]
}
```

Create it (replace `OWNER/REPO`; this is the call GitHub's "Create a repository ruleset" page documents):

```
gh api --method POST repos/OWNER/REPO/rulesets --input default-branch-ruleset.json
```

### The project branches

Save this as `project-branches-ruleset.json`:

```json
{
  "name": "engineering-loop: project branches",
  "target": "branch",
  "enforcement": "active",
  "bypass_actors": [],
  "conditions": {
    "ref_name": {
      "include": ["refs/heads/project/*"],
      "exclude": []
    }
  },
  "rules": [
    {"type": "deletion"},
    {"type": "non_fast_forward"}
  ]
}
```

```
gh api --method POST repos/OWNER/REPO/rulesets --input project-branches-ruleset.json
```

The `refs/heads/project/*` pattern is an fnmatch-style ref pattern (vendor docs, untested here). Whether it matches the
branch your `preflight.md` names is what preflight's `rule project/<name> ...` lines tell you.

### A separate identity for the loop

Run the loop with a token that is not an admin and that no ruleset lists as a bypass actor. Use a GitHub App
installation token or a fine-grained personal access token limited to the one repo, with:

| Permission | Level | Why | Basis |
| --- | --- | --- | --- |
| Contents | write | push `loop/` and `project/` branches | vendor docs, untested here |
| Pull requests | write | open the pull request | vendor docs, untested here |
| Administration | none | creating or editing a ruleset needs Administration write | vendor docs, untested here |
| Commit statuses | none | creating a commit status needs Commit statuses write; without it the token cannot write a status that a required check of that name could accept | vendor docs, untested here |

Keep the identity's own id out of every ruleset's `bypass_actors`. Whether a given token can push to a branch your
rulesets guard is unmeasured here.

### Confirm with preflight

Run `python3 plugins/engineering-loop/scripts/preflight.py check <project>` with the loop's own token and read the
lines after the checks:

- `rule <branch> deletion blocked`, `non-fast-forward blocked`, `pull request required` and `required status checks`
  are each `present`, `absent` or `unmeasured`, for the default branch and for the project branch. `unmeasured` means
  GitHub was not asked or the answer was denied; it is not `absent`.
- The required-checks line names each check with `integration_id <n>`; it should match the id in your JSON.
- `token:` says whether the token is an admin of the repo and whether a ruleset's bypass actors cover it. A line
  starting `WARN token: admin` means this token can merge past the rules, so the rules alone do not stop it; use the
  separate identity above. `token: unmeasured (...)` means GitHub did not say.
- `state` and `separation:` (from `check`) say whether the loop home, the project folder and the plugin directory can be written by the identity preflight runs as. `separation: separated` means a create-and-delete probe was refused in all three; it does not mean an item session cannot write them. The plugin directory reads `unmeasured` while a run is live. `state probe from session launch` lines then repeat the create-and-delete probe for the loop home and the plugin directory from one small child process started with the environment, folder and uid an item session gets (never an agent; its environment is listed by name only); they are report-only and do not change `separation:`. Detection, not enforcement.

These lines report what GitHub answered to preflight's reads. They do not show that a push would be refused; no test or
recorded run here makes that push.

GitHub pages checked for this section: REST "Rules" (create a repository ruleset; fields `name`, `target`,
`enforcement`, `bypass_actors`, `conditions.ref_name`, rule types `deletion`, `non_fast_forward`, `pull_request` and
`required_status_checks`, and the Administration permission), and REST "Commit statuses" (the Commit statuses write
permission).
