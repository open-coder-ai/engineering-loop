# Quick start

You need `git` with your name and email set, the GitHub CLI signed in (`gh auth login`) and Python 3.9 or later. Which agents get the gate's
pre-action hook, and what checks the others: [Getting started](getting-started.md#which-agents-get-a-hook).

<picture><source media="(max-width: 600px)" srcset="videos/install-narrow.svg"><img src="videos/install.svg" width="100%" alt="Install and set up. Install: two lines. Check this machine. One command makes both repos. Ready. Start with one idea."></picture>

**1. Install, in Claude Code (two lines):**

    /plugin marketplace add open-coder-ai/engineering-loop
    /plugin install engineering-loop@engineering-loop

**Your first task, in your project's folder** (it needs tests and an `origin` on GitHub):

    /engineering-loop:run make slugify join words with hyphens

The first time, setup starts by itself: one message with four questions (the models, the budget, your test command, the git hooks), and "yes" takes
every default. Specs, plans and records go to a new local git repository beside your
project; nothing of it is published. Then:

1. **You approve a brief.** What will change, how it will be tested, which files. A second agent reads it
   critically. You approve it at an Allow prompt; nothing is built before that. The approval needs a person: without one
   at the prompt (`claude -p`, `dontAsk`, a schedule) use `/engineering-loop:run --full ...`.
2. **Agents build it.** The new tests must fail first. Then they are locked and the code is written. A reviewer reads the
   change. A verifier that did not build it checks each requirement.
3. **You merge.** The pull request is on a `loop/<name>` branch, and the loop watches CI.

Small means one task: up to 3 requirements and 5 files, one module, nothing that would break a user outside your
repository (a route, command, export, format or published package), no change to stored data, configuration or CI,
and nothing high-risk. A bigger task gets the reasons and an offer of the full path, and
you decide. It never switches on its own. `--full` takes the full path from the start. `/engineering-loop:quick` and `run --quick` mean the same as the
small path.

The last four live runs, of two small tasks, reached the pull request: 3.75 to 4.34 USD and 629 to 704 seconds
each (measured 2026-12-22, one run each, not a rate; list prices). An earlier run stopped at the brief (0.618 USD). [The measurements](measurements/quick-path-third.md). How often you are asked depends on the permission mode:
[fewer prompts](reference.md#fewer-permission-prompts-on-a-quick-run).

To try the loop first without touching any repo of yours, run `/engineering-loop:dry-run`.

## Bigger work: a project

The rest of this page is for an idea that needs several items. Windows (6) applies to a small task too.

<picture><source media="(max-width: 600px)" srcset="videos/start-a-project-narrow.svg"><img src="videos/start-a-project.svg" width="100%" alt="Start a project. You type one idea. You answer its questions. It writes the plan as a folder. One Allow approves it."></picture>

**2. Start, in the folder of your project (or an empty one):**

    /engineering-loop:idea-to-pr add CSV export to the reports page

**3. Answer the setup message.** A project's first start sets itself up. Before it makes anything it checks the machine
and asks, in one message: which split this work belongs to (`release-1` is the recommended answer), where the specs go (a private GitHub repo `<project>-specs` made with `gh` is the recommended
answer), whether to make the project's own private GitHub repo from the folder (recommended when `gh` is signed in; a
folder that already has an `origin` keeps it), the model of each of the four groups (explore, write, review, lead:
mandatory, never assumed), the budget (default 80 agent runs), Chock guardrails, the git hooks (recommended) and,
for a folder that is not a git repository, `git init` (the `--git-init` flag below; leave it out for a repository). Your session then runs one command, all or nothing: if a step
fails it removes what it made and says what to do.

    python3 <plugin-folder>/scripts/onboard.py run --model-explore <model> --model-write <model> --model-review <model> --model-lead <model> --remote github --project-remote github --git-init --git-hooks yes

It makes the project's private GitHub repo (first commit, push), the specs repo and its clone beside the project, the
settings file and the hooks. Then your session, not you, fills the 7 commands of the settings file that it finds by
reading the repo (install, tests, lint, run locally, CI): you edit nothing. With no GitHub at all, the labelled offline
choice is `--remote local` in place of `--remote github --project-remote github`: the specs repo then has no remote,
which is enough for one direct run, and a project run later needs a remote. The remote is in the form the loop's own git can read (https, else ssh); the last line says
which. To see what a machine needs before anything is made, run its checks (each line is a pass or the one fix):

    python3 <plugin-folder>/scripts/onboard.py doctor

`gh auth status` and `doctor` can disagree about whether gh is signed in. `gh auth status` reports only the login gh has saved itself, so it can say there is none where the credential comes another way (a token in the environment, a proxy); `doctor` makes a real call, `gh api user`, the same one setup makes. When they disagree, go by `doctor`: if its call works, setup can use gh.

When a line fails because python, git or gh is missing, `doctor --fix` installs just those with your system's package
manager and, when gh is signed in, git lacks its credential helper and the fetch line does not pass, runs `gh auth setup-git`, after you Allow it at the prompt (it names each package and that command); a sign-in or a network fix stays yours to do.

`<plugin-folder>` is where Claude Code installed the plugin; the session fills it in for you.

**4. What you are asked, and when.** You are asked at the start only: the setup message above, then the intake's
questions about the requirements, the design (when there are screens) and the stack, and then your approval of the
folder. After that nothing waits for you except an Allow prompt, a merge, or a stop the run names: a budget reached or unmeasurable, several failed or parked items in a row, a red project branch after a repair, a blocking security finding, a check or approval that no longer holds, a change made outside the driver, a network outage that lasts, or your own stop. A question with a recommendation
is not asked after the spec: the run takes the recommendation and lists it in the pull request body under "Assumed while
you were away", for you to read at merge. A decision the spec already states is never asked again. When the fix rounds of
a stage end with blocking findings left, the run does one more round, then goes on and lists each as open in the pull
request body; a blocking security finding stays a stop.

**5. What each Allow prompt means.** Seven steps are yours alone. The app shows each as an Allow or Deny prompt in the
same session, naming exactly what it does; no agent can do one without your Allow, and in a session with no person
(`claude -p`) they are refused. You never type a command in a terminal for them: what you type is listed in 7 below.

| The prompt names | Allow means | Deny means |
| --- | --- | --- |
| `check_backlog.py approve` | You approved the split folder and the features you read; the hash of every file is recorded, and an edit needs a new approval | Nothing is approved |
| `git push origin <default branch>` (the first push, before any split is approved) | The commits the intake drafted (the CI workflow, the test folders, one passing test) go to the project's default branch; the prompt lists the commits and files | Nothing is pushed |
| `loop_gate.py accept-config` | The repo's protected git settings (`core.hooksPath`, `core.fsmonitor` and the like) are recorded as they are now | The change stays refused |
| `preflight_accept.py accept-check` | One named failed preflight check is accepted for this approval, with your name and reason; every other fail still stops the start | The start stops at the fail |
| `project_run.py unpark` | A feature parked on a change to its locked tests is released with the tests lock as committed | It stays parked |
| `close_review.py accept-finding` | One open blocking finding of the close-time security review is accepted at this head | The close stays refused |
| `loop_features.py ship` | You record that the final pull request merged, so the split takes no more runs | The split stays open |

The last step is not a prompt: you open and merge the one pull request (`gh pr create` as printed). Only a person merges.
A few more exist only for a fault or an amendment (`accept`, `amend`, `amend --cancel`, `clear-session`,
`resume --lift-stop`, `resume --approval`, `reopen`): they are Allow prompts too, shown the same way in the same
session, so changing an approved split is not a command you type either; [Reference](reference.md) lists each.

**6. Windows.** WSL is the supported way for everything: in PowerShell run `wsl --install` once, then `wsl`, and do the
steps above inside it (install Claude Code, `git` and `gh` there as on any Linux and sign `gh` in). Native Windows,
with Git for Windows, is for small tasks only. On 2026-12-23 the whole test suite ran twice on GitHub's Windows
machines, about 8,440 tests each time (903 more are skipped there, most because they use POSIX shell scripts or
signals): no test of the small path failed; 2 and 6 others did, different ones each time. The walks use stand-ins for
`gh` and the agents. On 2026-12-23 one real run on native Windows reached its pull request, on the full path. The
small path has not finished a real run there yet. Projects (`idea-to-pr`) and `--full` are not supported on native
Windows yet: some of their tests still fail there now and then, and nothing stops you from starting them.
Strict mode needs Linux (see [Compatibility](compatibility.md)).

**7. What you type, and why.** In a first run, only these, each one yours because no prompt of the app can carry it:

- `gh auth login`, once, before the start: GitHub's own sign-in (the line at the top of this page).
- Not `gh auth setup-git`: the loop's own git uses gh's sign-in for github.com by itself. Only when setup still cannot
  fetch, `onboard.py doctor --fix` runs it for you at one Allow prompt (it changes your git's credential helper, so you
  read it first); setup then checks that the loop's own git reads the remote it makes, over https or, if only ssh works,
  over ssh.
- The block of Chock guardrails at the repo level, only if you choose that answer (the recommended one is none to
  start): only a person changes what is enforced.
- The two `/plugin` lines of step 1, which you type in Claude Code, not in a terminal.
