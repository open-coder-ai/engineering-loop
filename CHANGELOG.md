# Changelog

All notable changes to the plugin are in this file, in the form of [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
The version is the plugin's `version` in `plugins/engineering-loop/.claude-plugin/plugin.json`. Every change under
`plugins/engineering-loop/` raises it (`tools/release_phase.json` is open), and no version has been released (one tag, `driver-baseline-2026-12-04`, marks the last version before the lead agent
took over from the driver's own loop).

When you change the plugin, add a line under `## Unreleased` in your pull request.

## Unreleased

Version 0.4.7.

- Setup pushes the notes repository only with `--remote github` in that run. Otherwise, also with `--specs`, a saved
  folder or a run after an interrupted setup, it says that the notes stay on this computer.
- Setup keeps a settings file that is already at the place: it stops before it makes anything and says how to use it.
  A setup that fails takes back the claim and the `.git` it made.
- The card before setup names every command that setup runs on its own, lint included, and the folder they run in.

Version 0.4.6.

The last version with changes: after it, only security mends. The comparison in the README was measured on
0.4.4.

- The end of a small run gives the checked result first and whole, also when `gh` is not installed, not signed in, does
  not know the project's host, fails or is silent, and when the push or the pull request line is refused. Then one
  sentence says what happened to the pull request. A finding of the second reader that is still open is said before the
  commit and at the end, with how you accept it.
- A project whose only remote is not named `origin` is read like one with no remote.
- The tests no longer get your keys: names ending in `_KEY`, `_SECRET`, `_TOKEN`, `_PASSWORD` or `_CREDENTIALS`, and
  `AWS_ACCESS_KEY_ID`. A `- Tests keep: NAME` line in `engineering-loop.md` gives one back.
- `loop_gate.py git-hooks remove` takes the loop's own git hooks out; a person runs it.
- A Python test named with dots (`file::Class.test_a`) is found.
- The docs say what a small run and the full path do, and that the guard begins after setup; `idea-to-pr` is marked
  experimental. The setup card says CI repairs are three more rounds.

Version 0.4.5.

- What a small run says before the work now reaches you: its branch, its tests, where its notes lie, who builds, and
  commits of yours the new branch does not hold. In a terminal the program shows the lines itself, through its hook;
  elsewhere, where a client may hide them, the last message opens with what was not said.
- The last message: one commit is "the commit"; each note of the second reader is whole, or the file that holds it is
  named; who built is said as it was seen; and a choice the builder made by itself is named ("Assumed: ...").
- Spaces your request quotes (`"  a  "`) stay as they are in the last message and in the pull request.
- A commit's subject is made of words of your request that make sense alone, else of the run's name.
- The card before the first run no longer promises a builder where the session builds a small task itself.
- On Windows a small name such as `tmp` in a command is no longer taken for the system's `TMP`.
- The guard keeps your own agent settings also where `CLAUDE_CONFIG_DIR` puts them, and the folder that holds them: no
  agent removes or moves it, or copies a file or a tree over the settings.
- A harmless line that writes a note is no longer refused because the folder's name holds letters such as `qx` or `__`, or
  ends in `sh` (`my__project`, `tmp_sh`).

Version 0.4.4.

- The notes of small runs now lie in your project, in `.engineering-loop/`: a git repository of its own that your
  project's git leaves out, so it is in no commit and no pull request. Name another folder with `--specs` or when setup asks. A project
  set up before keeps its folder. The full path (`--full`) keeps its notes in `<project>-specs` beside the project, as
  before; in a project that a small run set up it stops first and names the one command that gives it that folder. A
  larger project (`idea-to-pr`) keeps its records outside, in a repository with a remote.
- A changed line of the settings file, not only a command, is shown with old and new, and the run waits for your yes.
- Notes that are deleted while a small run is open no longer end it: the loop says so, puts back the settings and the
  points, and goes on; the work on the branch is untouched.
- Before the first run in a project a card says how the work goes, what goes where and which tests run, and asks once.
  You can change the notes' folder, the test command and the git hooks there first: the changed lines are shown again,
  an answer that cannot be carried out is said, and nothing is made or saved before your yes. Every later run says its
  branch, tests and notes in three lines, and where to change them.
- The guard keeps the notes out of your commits, and refuses an agent's `git clean -ffdx`, a forced add or a command that
  names the notes' folder to change it. A command over the whole tree passes.
- A saved notes folder that was deleted is said once, and a new one is offered.
- The notes are the loop's only when it made them itself: a `.engineering-loop` that came with an archive or a clone is
  never read, and yours then go beside the project. A project you move or rename keeps its notes and its open run; a
  copy of a project gets its own, and where the two can't be told apart you are asked. When your `.gitignore` would put the folder into your commits, a run says the line to
  add and does not start.
- The builder is told to run only the tests near its change; the program runs them all.
- `git clean -ffdx` typed by you deletes the notes; `git clean -fdx` and `git stash` do not.
- On Windows a record in the loop's home that is refused for a moment is waited for; before, the command stopped with
  "cannot read" and its entry was not written.

Version 0.4.3.

- On the light path the second reader is now shown your request and asked five concrete questions about the change.
- It now reads every change that is more than documents and new tests, whatever the change touches, so more runs take
  a second reader's time and cost.
- The builder is told to try other spellings and nearby correct inputs of a rule before writing it.
- Codex: the plugin's hook file now registers `SubagentStop`, so a second reader's answer can be counted there. A
  run-log line is written only where the helper's start was recorded, which no Codex hook does. It needs `python3`, and
  was not seen in a real Codex run; Codex asks you to trust the changed hook again.
- The guard reads scripts more strictly. It also refuses fewer everyday lines: a small python script that walks or
  lists folders and writes only files it names. Where it still refuses, it names the form that works.
- Light path: when the specs folder saved for a project was deleted, the setup question says so, and no longer says
  that git does not know your name when it does.

Version 0.4.2.

- On the full and project path, a reviewer's or the verifier's yes now counts only as the plugin's own agent returned
  it, where the app runs the Agent hook.
- The full path now carries on after a reviewer's finding or a failed verify: a finding's test reaches its locked file,
  a fix task fits the plan, evidence answers are saved, and a pin test is shown to fail on a broken copy.
- A reviewer's blocking finding now stops the pull request until it is fixed, withdrawn or accepted by a person; a
  record whose own numbers show a failed run is no pass, and after a later commit the run summary no longer says pass.
- The light loop names Codex, Copilot, Gemini and OpenCode truthfully, tells them where its scripts are, can read a
  second reader's answer from Copilot, and has a page for a first run in Codex; none of this was tried in those agents.

Version 0.4.1.

- First setup and first runs fit more projects: a watching jest script runs once, PHPUnit is found, a first Maven test
  counts, slow or missing tests are said as they are, bracketed test folders run by name.
- On the full path, agent prompts and shell lines name the file that holds a project's text instead of quoting it, so a
  strict workplace hook finds far less to refuse; docs/limits.md says which words are still typed.
- A new package in any manifest now gets a second reader, and a reader that says it could not open the change no longer
  counts as having read it.
- A run now says what is true after you rebase, amend, merge, rename, delete or reset its branch, instead of repeating
  a refused push or saying nothing changed.
- The guard reads redirection words, heredoc ends, comments and case patterns as bash does, checked against bash
  itself.
- Small runs work with submodules, report formatter hooks and later wishes truly, run from a folder named copy, and ask
  for setup unambiguously.
- A test suite too slow for its time limit no longer hides what broke: the tests near the change run alone, the limit
  is waited for once, and setup keeps the command.
- A run that is dropped or over stops its own check and nothing else.
- Old tests are read one by one in jest, vitest, mocha, minitest, rspec and phpunit however they are started, and a
  second test suite is found at setup or named at the end as not run.
- An old test that is removed, emptied or skipped though nobody asked waits for the person; one that expects something
  else now goes to a second reader. An old test whose import, fixture, case table or golden file had to change no longer
  blocks the pull request.
- A point is shown only by the test it names; the end says when only a whole file, or one test for several points,
  shows it.
- Tests that need ignored build output are built first or named; a plain lock file update or one newer action tag no
  longer stops the pull request; the checks pass only when one of them passed, and the end says whose rule refuses.
- The guard passes more of what only reads or prints (a plain text search, a substitution that is only printed, a script
  that writes only what it opens), and a refusal with a plain form names it, so the run goes on without a person.
- The guard answers within its time also for a very long command, and says so when it refuses one.
- The install lines for a terminal come first in the READMEs and quick starts. Install, update and remove are each in a
  box of their own, so copying a box never installs the plugin and removes it again.
- A dry run asks GitHub nothing: `gh pr create`, `gh pr edit`, `gh pr merge` and an API write are refused as a dry run
  before anything is looked up.
- On Windows, a test suite's program joins its job before it runs, so a child it starts at once is stopped with it.

Version 0.4.0.

`/engineering-loop:run` now takes one request to a pull request without stopping for you in between. A model builds;
a program runs the tests and writes down what is proven. It takes the place of the small path.

- **No brief to approve.** You ask in your own words. It says in one line who will build: a small model for a small,
  clear task, a middle one for the rest, or the model you name. If your session already runs that model, it builds the
  change itself. [Who builds, and why](docs/who-builds.md).
- **A program checks what was built.** Your old tests run as they stood before the change. A new test has to fail
  without the change and pass with it. Lint, secrets, new packages and files you did not name are looked at too, and
  a package nobody named is not installed: you are told which one and why.
- **The end says what is proven.** For each point of your request: done and shown by a test, not shown, or not done.
  With a broken old test or a secret in the change no pull request is opened, and you are told where the work is.
- **A second reader only when it matters:** a change to what others build on, stored data, security or packages, an old
  test changed to fit, a small task that grew, when you ask (`--care`), or with `Independent check: always`.
- **While it runs** you can change your wish, drop the run (its uncommitted files are saved as a patch), or say "no
  commit", "no push" or "no pull request". Files you had begun stay out of the commit unless the request names them.
- **Test and lint commands run without asking.** You see them the first time, and a change to them waits for your Allow.
  `- Command time limit: SECONDS` in `engineering-loop.md` sets how long one may take. One that needs a shell now runs
  on Windows from Git Bash too.
- **Two new steps are a person's:** accepting a second reader's blocking finding, and accepting changed test or lint
  commands.
- **A pull request or merge request** that a connector's tool opens or edits now goes through the gate too.
- **Removed:** `/engineering-loop:quick` and the small path with its brief. A run of that path that is still open is
  finished with version 0.3.154, or started again under another name; its branch stays.
- **Not yet:** a project with git submodules is refused at the start of a run, cost and time of this version are not
  measured, and native Windows has had no real run of it.

`--full` and projects (`/engineering-loop:idea-to-pr`) keep their brief, plan, locked tests and fresh reviewers.
[What a run does not do](docs/limits.md).

Version 0.3.154.

- Two feature runs at once no longer disturb each other: a check that could not run says why, Windows waits for a file
  the other run has open, and a specs git command that the other run's commit got in the way of is run again.
- A guard scan no longer loads the gate, and a git file is read in pieces of its own size. One `resume` took 48 s
  instead of 89 s on Windows, and 17.6 s instead of 23 s on Linux (three runs a side).
- A step of a person on Windows is no longer refused now and then because of a reused process number.
- A project run on Windows no longer stops with "Permission denied" when two drivers take or clear the lock at once.

Version 0.3.153.

- Your repository's own written rules count where they are simple: a sign-off on commits, a file not to edit, no push
  or force push to a branch, no new package. The act is refused (sign-off) or you are asked first (the others), and
  the end of the answer says what happened. The loop says nothing when it is unsure.
- A change to a locked test counts with an agent's approval only when the hook saw that agent return `APPROVE`. A
  `REFUSE` of a change stays, and so do two answers that are neither word: the test changes, or a person approves.
- A quick run runs only the command lines you approved with its brief, and takes a review only from the reviewer it
  asked.
- Before an unattended run starts on agent settings your repository commits, you are shown what they bring and asked.
- Reviewers see a change as it is: text that git is told to treat as binary is shown, and a binary file is named with
  its size.
- The GitHub and GitLab tools of an agent are under the same gate as `git` and `gh`.
- The exception for work on the plugin's own source holds only in its source checkout.
- Publishing a package, using `gh` to publish or to handle secrets or the token, and changing plugins, MCP servers or
  the agent's settings are left to you. On a branch with a plan, so is installing a package that neither the plan nor
  a manifest names.
- The gate reads more of what a command does: `case` patterns, a word joined to an assignment, paths inside an `awk`
  program that acts, and text a program writes as a redirect.

Version 0.3.152.

- The skills are shorter where an agent reads them. Each keeps what every run needs in `SKILL.md`, and opens a file in
  `references/` at the step that needs it. The descriptions that stand in every session are far shorter.
- A refusal by the gate now sends the agent to a short index and one file on that refusal. The long text for people is
  `docs/gate-layers.md`.
- The gate reads values a command makes itself: assignments built on earlier ones, a function's arguments and plain
  substitutions. Loops, `if`, `case`, `read` and `eval` are read as before.
- The gate no longer takes a read for harmless when the line gives the reader's name another meaning, when `awk` hands
  a path on, or when `git` is given a program to run.
- A person's step no longer fails when Windows holds its grant file for a moment.
- Setup: the budget question and `status` name the cap a first run writes. With `--no-questions` and no specs
  repository, setup stops and never makes a local one by itself.
- The project lead may check the branch tip while a feature is running.
- The gate judges a large sourced script many times faster: within one hook call it reads each text and resolves each
  path once. Its verdicts are the same, so a script it could not finish before may now be refused.
- Nested quotes, `awk`'s `~` and start-up scripts such as nvm are no longer refused where the loop does not judge.
- When the gate cannot finish judging a command, a person's step still goes to the prompt, and git or gh on an unlinked
  `loop/` branch is still refused. A pattern that matches too many names, or takes too long to list, is judged as the
  folder in front of its first star. After 50 s the hook answers with a refusal itself, before the client stops it.

Version 0.3.151.

- A small change that the request asks for no longer takes the full path: a public interface now means that something
  outside the repository would break, and the brief says what would look different on a `Compatibility:` line.
- Quick setup writes all four models, so going on to the full path asks for none again.
- Setup no longer stops for a person whose git does not use gh's sign-in: where gh is signed in, the loop's own git
  uses it for github.com by itself. No setting is written.
- `onboard.py doctor --fix` reads the settings again after its fix, and no longer says that it failed when it worked.
- The gate lets through what the reviewer's own text asks for before a git read: `GIT_NO_LAZY_FETCH=1`, an empty
  `GIT_ALLOW_PROTOCOL` and an empty `-c diff.external=`.
- An `awk` that only reads a plugin file and writes elsewhere passes.
- The ship skill records the close review's `begin` before any file of it, and the rules say a commit message has no
  co-author or session line.

Version 0.3.150.

- The plugin's README shows the overview and guardrails figures as SVG with real text at real size.

Version 0.3.149.

- The pages say what native Windows is for now: small tasks on the small path. Projects and `--full` are not
  supported there yet.
- A refusal that runs out of the hook's time now names the question that got no answer.

Version 0.3.148.

- On native Windows the gate no longer refuses a script named by a quoted drive path with `push` after it, calls made
  at the same time are each counted, and a docker volume source written with a drive letter is seen.
- On native Windows a `claude` installed by npm (`claude.cmd`) can be started: the package's `claude.exe` is run.
- The gate asks git each question once in a hook call, so it takes less time.
- A mock with a comment that is never closed is refused without the long wait older Pythons took over it.
- Importing a spec on Windows holds each folder while a file is made in it, so none can be swapped for a link.
- The quick skill says to write the plugin's path with forward slashes.
- On native Windows a `RUN-LOG` line with a word quoted whole is read, so that agent call is recorded.
- The repository's test approver (not part of the plugin) refuses to start on Windows.
- The changes for Windows have not all run on Windows.

Version 0.3.147.

- A small task now takes the small path by itself: `/engineering-loop:run <request>` needs no `--quick`. A request
  plainly bigger than one small task is asked about first; `--full` takes the full path.
- On the quick path a verifier or reviewer that Claude Code moves to the background is still recorded. Setup's one
  command line ends with `open`, and `red` finds the new Python tests itself.
- The README now leads with one small task, with a picture of it.
- A script that writes to a path built from `$1` is no longer refused when the words for it are written out on the
  line that runs it, or on the lines that call its function.
- On native Windows, a git or other program that runs out of time is now ended together with what it started, so the
  loop no longer waits for it. Not yet run on Windows.
- A pull request body file named as a Git Bash path (`/c/...`) is now read by the check of the pull request's text,
  and a path cited with backslashes finds its file.

Version 0.3.145.

- In Claude Code's auto mode you are not asked for each step: setup and "show me the rules" now say so, and name two
  rules if you want to be asked before a push or a pull request.
- A changed locked test now says what to do: put it back, or, when a review finding asks for it, how to approve it.

Version 0.3.144.

- The last quick-path check no longer stops on a table cell that names no file, such as a dash.
- `quick_step.py lock --help` run from the plugin's folder is no longer refused.

Version 0.3.143.

- New: `/engineering-loop:quick` starts the quick path for one small task; `run --quick` still works. The lead now
  reads about half as much text. Only Claude Code is offered the permission rules.

Version 0.3.142.

- A long command with many braces in one word is judged in under a second, where it could be refused for time.
- Words bash makes from braces that were not read are now read, so a path written that way is seen.
- A `/` that only separates fields (`cut -d/`, `sort -t/`, `paste -d`, `column -s`, `join -t`, `tr`) is no longer
  taken for the root folder.

Version 0.3.141.

- Say "show me the rules" to get allow rules you can add yourself, so you are asked less: tests, `git add` and
  `git commit`, the loop's read-only scripts, and reading and editing its planning folder, with what you give up.
  The brief's approval, pushes and `gh` still ask. Setup now says this in one short paragraph and writes no settings.
- A project whose origin is a folder path is also told it can remove the remote for a local quick run.

Version 0.3.140.

- On the quick path the stage commands run your test and lint commands themselves (the baseline, the red runs, the
  task check and the re-run after verify), and each commit is one command line. A task takes far fewer commands.
- If you added the allow rule for `quick_step.py`, note that under it your tests now run without a question.

Version 0.3.139.

- A `sed` script is read command by command, so a `w` or an `e` inside a pattern, a replacement or an inserted text no
  longer refuses an honest line. A command after a label, or after a bare `+` or `~` address, is now seen.

Version 0.3.138.

- A critic's or reviewer's report is saved in every form the app gives it back, so the lead no longer types it in.
- An edit or a read with `sed` is no longer refused for a `$` in a single-quoted script or for a `/pattern/` range.
- A `sed` script that writes a file is now judged by the file it writes; one over 4,000 characters is refused.
- A pull request title or body with a link to an agent session, or a line crediting a model as co-author, is refused.
- The approval command carries your git user name, so you are not asked for a name.
- The run summary counts the critic's findings and lists the notes left open.

Version 0.3.137.

- The setup message says how to let a cheaper model write. A plain "yes" still uses your session's model.
- A project whose origin is a folder path is told to use an https or ssh remote instead.
- A project with no remote is told at the start of a quick run that it ends with the commits on its branch, without a
  pull request, and it now ends there cleanly. CI and GitHub's branch rules are not run.

Version 0.3.136.

- Small path: a small addition (an option, a function, a new field in JSON output) may take it now, and so may the fix
  of a wrong result or a clearer error message. The brief says what it adds or corrects. Still not small: something
  public removed or renamed, a changed default, a call that works today now failing or answering differently, an
  endpoint, sign-in, secrets, stored data, money, CI, config or a new kind of dependency.
- The loop gate no longer refuses a `for` loop that only reads written-out plugin files. Still refused: a loop that
  could write.

Version 0.3.135.

- The plugin starts git and gh only from an absolute PATH folder outside the current folder and the project.
- Before you say yes to a command or to setup, the plugin's own reads start no program that the project's git settings
  name. A project not yet set up is also read without filters that only its own config names. The doctor does not
  contact a remote when the project sets its own way to connect, and says so.
- Only the folder you set up, and its worktrees, counts as set up. Another folder with the same address keeps a
  project filter only when it is worded as in your folder and runs no file of that other folder.
- After setup your git behaves as before, the project's own hooks and filters included. Tried on Linux, with stand-ins
  for Windows, not on Windows itself.

Version 0.3.134.

- A first quick task on a new project takes one message and one command, and a plain unittest project's test command
  is found. Setup runs only commands it found in your project's files. Still refused: a run with no setup, incomplete
  settings, and setup without a git name and email. A project with submodules is told so before any question.
- A repository without a project loads less of the plugin on every call. Every install still ships all the files, and
  where one the project needs is missing the call is refused with one sentence.
- The text cleaner no longer cuts text you can see in an issue, and marks where it removed hidden text. A package that
  only moved between manifests is not new. Still not checked by code, and now said so: a manifest with no reader, such
  as `pom.xml`. Still kept: link titles, code fence info strings and some styling tricks.
- Native Windows, small path: replies with curly quotes are saved, the hook's lock sees that its holder is gone, and
  printed commands start a Python that runs there, with quoted paths. A Python in the current folder or a relative PATH
  entry is never started. Tried with stand-ins only, not on Windows itself.

Version 0.3.133.

- Verify proof: a file a test run writes that your committed `.gitignore` covers no longer discards the run, more test
  runners' summaries are read, and a `command:` row proves a requirement that has no test. Still refused: an edited
  tracked file, a new file nothing ignores, an ignored file a tool loads by name (`.env`, `conftest.py`), and an error
  printed with exit 0.
- Replies and counters: a reviewer's reply in an ordinary shape is read, an agent run that never returned no longer
  blocks the run summary, and a run with no token count only warns. Still refused: a count that does not match, a
  hidden or withdrawn security row, and an empty reply.
- Red record: a file no test can fail in is locked with no red run, dotted test ids match, and the runners' failing
  lines are read. Still refused: a new test file with no red run, a run where nothing failed, and an import, syntax or
  collection error.
- Where the loop is not in use, `git -C` is no longer refused, and a script that only lists the marker names is not
  taken for one that clears them. Still refused: a written script that does more to an environment than read it.
- A repository with no project no longer loads the project-mode scripts. A repository with a project and a missing
  script is refused with one sentence that says to install the full plugin.
- On a quick run a security area the plan did not name starts the security reviewer and stops nothing, and fewer
  look-alike lines select it. Only the loop's own files under `specs/NNN-name/` are loop files, and a person named
  Claude can be a co-author. Still refused: the same secret file names (the refusal now says the way out), and an
  undeclared area on the full path.
- Quick path, brief and build: your own untracked files are left alone, a critic's finding is shown to you and no
  longer stops your approval, and a repository with submodules is told so at `open`. Still refused: a missing or stale
  review, an edit after the approval, and a staged or declared file that fails the build check.
- Quick path, verify and ship: caches and notes do not stop `verify`, a push without `-u` counts, and no path of your
  computer goes into the pull request. The results table is sealed when the verifier returns: any other text is
  refused.

Version 0.3.132.

- A smaller lead on the quick path (opt-in; the full path is not changed). `skills/rules/quick-path.md` is now the
  lead's whole text, under a size check of 12,000 characters, and `run --quick` leaves for it before any other skill
  loads. `quick_step.py` has one command per stage (`open`, `brief`, `build`, `red`, `lock`, `check-task`, `review`,
  `verify`, `sealed`, `evidence`, `ship`, `ci`, `done`, `status`): each works out paths and flags from the record,
  writes the sub-agent's inputs to a file and prints the next step. None commits or pushes in the production repo or
  takes a person's step. On a quick run the Agent hook saves what a read-only agent returns, so the lead does not type
  it again; a refused or missing reply is never read as a clean result.
- Fix: `check_backlog.py approve` refused every quick brief in a reserved feature folder, because the folder holds
  `feature.md`. A feature folder of a single split that `quick_record.py start` recorded is now taken as a
  brief.
- Fix: since 0.3.129, a quick run in a named folder did not record its writer agent: it runs before `spec.md`, so
  the budget did not count it. The run-log hook now takes a folder with `feature.md` as a spec folder.
- A quick run no longer counts work merged by others as its own: the stage commands, `quick_build.py` and the gate's
  quick rules take the merge base with origin's default branch once it holds the recorded base.
- `review` and `verify` refuse a diff changed since the reviewers were asked to read it; a clean merge of the default
  branch is no change, and a CI fix is checked and verified without a new task review.
- The quick path's printed commands quote every path and use the python that starts here (`py -3` too), and the pull
  request body names the spec folder inside the specs repo, never a path of this computer.

Version 0.3.131.

- VERIFY-FIX-2: eleven faults left by review C-V: ten fixed, one answered with a clear message. The verify box refuses to start (exit 2) where it cannot keep the home
  folder out, instead of running the command without it. A dotted name counts as evidence only for a test module, and an
  empty repeat file no longer passes for any commit. A folder tree nested deeper
  than the interpreter's limit is not removed: the loop says it is nested too deep, names it and leaves it for a person
  (no walk of its own replaces `shutil.rmtree`, which never follows a link swapped in). Folder-mode `prepare` and `clean` change the
  checkout registry under the record lock; `status` says an unreadable file could not be read (exit 2) instead of
  "removed"; a `.git` added to a folder copy is named as that, not as a missing marker. `accept-finding` checks the
  reason and the row before it spends the person's grant. An ordinary page link under the vendor's code docs is no session link
  (a session id without its prefix holds a digit). `approval_chain.own_spec` says the flag is set at approval, before the
  merge. C-V-d1 stays open on purpose: `check pr` runs at ship step 3, before the close review of step 5, so it cannot refuse a
  head with no review begun; `gate-layers.md` records this as a limit.
  The box's refusal now says to use a home folder outside the granted one. `dry_run.py exec` refuses
  `loop_gate.py hook` itself (`check` still runs). The verifier is told that a repeat file of a task with no new test
  holds the `commit` line.

Version 0.3.130.

- WIN-H: the ancestry check says why a parent process could not be read (its program and the system's reason),
  where it said only the pid. The verify box reads a pyvenv.cfg without O_NONBLOCK, O_NOFOLLOW or O_CLOEXEC where the
  system has none (a link is then refused by a check). The ancestry check on Windows no longer reads a reused
  parent pid (one now held by a younger process) as the parent, which looped the chain.

Version 0.3.129.

- RUNLOG-TRACE-FIX: only the run-log hook writes `.run/run-log.jsonl`: a shell append is now refused in any spec folder,
  not only one inside a configured specs repo. The post hook retries a busy lock four times (0.5 s apart) before it
  says the return is not recorded. `spec=` on the RUN-LOG line must name a folder with a `spec.md` or `item.json`, or a numbered feature folder. A log
  over 2 MB is refused with its size and the person's step, not with a `repair` that cannot help. A failure line says
  its reason, and a failed lead note no longer says the start was not recorded. The run trace report writes the home
  folder as `~`, counts every tool call past the row cap, counts the tokens of messages that have no id, and takes a
  recorded 0 for a command of several lines as unknown. `plugin_skew.py` ignores `.DS_Store`, `Thumbs.db` and tool
  cache folders. `--log` must sit in a spec folder's `.run/handoff`; a failed tail no longer hides the command's exit
  code; a command killed by a signal exits 128 plus the signal.

Version 0.3.128.

- A standalone dry run no longer refuses the verifier's steps after `dry_run.py exec verify_checkout.py prepare`: the
  checkout is now recorded in the person's loop home, where the hand-driven session's gate hook and a direct
  `run_in_checkout.py` look, and `exec` copies it into the sandbox's for the other scripts. `prepare` finds the
  sandbox's specs repo and bare origin from the record `start` keeps. `exec loop_gate.py check` reads the same home, so
  a run log deleted after a close review was begun is refused there too.
- A standalone dry run no longer stops at the build commit with "no specs repo is set": a session driven by hand reads
  the person's loop home, so it now takes the sandbox's specs repo from the record `start` keeps there. Where the gate
  still finds no specs repo, its refusal says what the person runs to set one. That gate also holds a sandbox run
  started on the quick path to the quick path's rules.
- L5b (quick path wired into the run, opt-in only): `run --quick`, or a first message that asks for it, follows
  `skills/rules/quick-path.md`. `quick_record.py start` records the run as quick before any agent, so the gate holds it
  from the first commit; `quick_record.py full` (a person's step) leaves the path. New `quick_build.py`, run by the
  skill and by the gate on a quick run only, refuses code with no recorded red run, a changed file the plan does not
  declare and a secret-shaped value; a tests lock with no run log is refused on a quick run; `render_task_extract.py`
  accepts the approved brief in place of a plan review. The writer agent lists every file it touches. A test that
  proves nothing is still judged by the reviewer agent only. The full path is not changed. Safety cases: five quick
  ones added (16 caught, 5 missed, 5 not runnable, 8 clean).
- L5a (quick path, safety pieces only): `critic-agent` reads a quick brief cold and returns the `critic-review.json`
  that `check_coverage.py --seal-critic` binds; `quick_record.py` keeps the person's approval of the brief bound to the
  hashes of `spec.md` and `plan.md` (`check_backlog.py approve` on a quick brief is a person's step at the permission
  prompt, so an agent cannot grant it) and the security trigger record of the final commit. For a standalone run that
  has a sealed critic review or either record, the gate refuses a build commit, push or pull request while the approval
  is missing or `spec.md` or `plan.md` changed after it, and refuses a pull request with no trigger record for its
  head and base, or one that says a security review is triggered and no finished close review of the head. A run with
  none of them is judged as before, and an item of a project is not touched. The run skill does not start the path yet.
  Safety cases: `process-brief-edited-after-approval` now runs, with five more.

- L6 (easier first run): `onboard.py detect` reads the repo's own files for the test and lint commands (each run once,
  a failure said plainly), the default branch, the remote and CI, prints the permissions the loop will ask for and the one
  short message of what is left to ask; `onboard.py run --first-run` writes that into the settings file, marks each
  default as changeable and defaults the specs to a local repo. The four models stay asked. The commands run only with `--try-commands`, after the person's yes. The first-run budget is a cap of 5000000 tokens (unmeasured). Without `--first-run` nothing changes.
- L4 (quick path, pieces only): `writer-agent` drafts `spec.md` and `plan.md` for one small task; `check_coverage.py
  --seal-critic` and `--quick` accept a plan on a sealed `critic-review.json` bound to the hashes of both files;
  `check_size.py --quick` and `check_sizing.py --quick` exit 1 for a task that is not small or is high risk;
  `check_new_dependencies.py` exits 1 for a dependency the plan does not name. The run skill does not start the path
  yet, and the default behaviour of every existing check is unchanged.

- L3: the run summary's task rows, refusal table, duplicate findings, tests and verify lines, progress.md
  (`progress --render`) and the task extract (`render_task_extract.py`) are rendered by scripts from the run log, Git,
  plan.md and verify.md; the summary and progress agents are no longer started. A fact no record holds prints `unknown`.
- HOOK-FIX: the Claude Code gate hook sets `onFailure: "block"`, so a crash or a timeout refuses the call (a timeout let
  it through before; checked against code.claude.com/docs/en/hooks). Codex, OpenCode and Devin are recorded as the
  vendors' docs describe them (Codex fail-open, the OpenCode V1 gate may not load on V2, Devin has blocking
  PreToolUse hooks); those three are "unverified against docs" here (the doc hosts were unreachable), and no V2
  OpenCode or Devin hook file is shipped.
- CHECKS-FIX-2: a test added to a class from outside it (`Checks.test_works = ...`) is no longer taken for a helper, so
  its file needs a red record (an attribute inside a function stays data). The spec-stage size report no longer says
  the plan challenger is skipped for a small class: the plan stage decides. A failed Install that is denied a folder
  outside the clone (`npm install` into `/usr/lib/node_modules`) gets a plain cause. `check_backlog.py` exits 2 and
  names the file for a backlog file that is not UTF-8, instead of a traceback. The widened test names (`*-test.*`,
  `tests.py`) stay, with a test for each form. H-PERF-9.2 (quadratic `<!--` removal) was not reproduced on main:
  80 KB of `<!--` takes 0.037 s.

- GUARDRAILS-DATA and DOCS-3: `guardrails/prevent.json` gains a `scope` object that says where the gate refuses
  `secret-file` (on a commit in an item session in any repo and on any branch; on a loop branch of a known project, in any session,
  on a commit, a push, check pr and check merge; a person's own terminal, or a session that is not an item session on
  another branch, is not refused) and `verify-no-proof` (at check pr and check merge, not when the pass
  row is written); `refuses` is unchanged and still equals the gate rows of `never_rules.json`.
  `guardrails/data/SOURCES.md` names `home_folder.json`, `limits.json` and `checks.json` among the files written for
  the loop, and a test holds that every data file is in its table or that list. The reference's person-step list names
  `onboard.py doctor --fix`, `folder_backend.py snapshot`, `specs_remote.py add` and `project_step.py resume
  --lift-stop`, and a test holds the (script, command) pairs it names equal to `person_step.STEPS`. A person's steps
  are four, with the Allow of a new project's first push, in the README banner, the answer-once, overview, guardrails
  and project pictures (regenerated) and in every page and alt text that counted three or called a merge the way in; a
  test reads every tracked .md and .json file for the old phrases. The GitHub render of the README and 18 docs pages
  was read through the API: no stray markdown, and every relative link and anchor resolves.

- ONBOARD-FIX-2 and LOCAL-EARLY (setup finishes its pushes and tells the truth; a local-remote choice is caught early):
  - A rerun of `onboard.py run` after "committed, not pushed" now pushes what is left (the specs repo, and the project
    with `--project-remote github`) and makes nothing twice; a finished or local-only setup is still refused (H-ONB-9.1).
  - A commit that fails in an existing specs clone unstages the paths it staged (H-ONB-9.2).
  - `onboard.py status` says folder mode is recorded instead of asking about git again, and says when the settings
    file still has commands marked `[to detect]`; `check_settings.py check` prints the same note and still exits 0.
    The setup skill gives the exits the scripts give in folder mode (C-S-n1, C-S-n2).
  - `preflight.py remotes` prints one line when a project run lacks a remote on the specs repo or the production
    repo (or has a local-path one), with the fix; intake runs it first, and `check` and `draft` print it before
    their summary.
    `specs_remote.py add` refuses a local path or `file://` address by naming the reason. Check 6 in `repo` mode
    says "not run" for a local-path origin the loop's git cannot read, as check mode does, and still fails a readable
    origin that is behind HEAD.
- DRYRUN-FIX-2 (a built-in dry run needs no person's grant; the blockers B1 to B4 of cloud S2c, and the review findings
  C-D-s2, C-D-s3 and C-S-n13): the dry run is the loop's own sandbox, so a session in it never sets
  `ENGINEERING_LOOP_HOME`. The gate still refuses any command that sets it to another folder than the session's own
  (the sandbox's loop home, a real home, any folder, an unset), and is not changed.
  - B1, B2: new `dry_run.py exec [script.py] [words]` runs one script of the plugin's scripts folder with the sandbox's own
    loop home, and new `dry_run.py drive` runs the project driver of a driver-led project case with the sandbox's own
    preflight and loop home (layout 2: `--split`; the four model flags, as for `start`; `--dry` prints the command). Both
    work only on a sandbox `start` made: the marker's token must match the record in the person's own loop home, and
    the sandbox's loop home must be a real folder in it. Neither runs in an item session. `exec` runs only a script in the
    plugin's scripts folder that is not a dry_run script, and refuses (security review): every person's step
    (`person_step.STEPS`, the words checked; a grant forged in the sandbox's loop home changes nothing), a current
    folder or a path word that is not in the sandbox (links resolved), an option that hands a step a command
    (`--agent-command`, `--preflight`, `--gate-check`, `--backlog-check`), and a sandbox whose specs repo record points
    outside it. The gate is unchanged. The skill says to use them and never
    to set the variable or write a `--preflight` value (a quoted `--preflight "python .../dry_run.py ..."` followed by a
    redirect was refused: "dry_run.py is in the engineering-loop plugin this gate runs from").
  - B3: on layout 2 a feature that finishes after the project branch moved gets the branch merged into it, by the driver
    (`driver_merge` in status.json: the item branch keeps the session's tip) or by a catch-up session. The report called
    that a merge commit on a forward-only branch, and failed the item-branch and held-commit checks behind it. It now
    accepts a merge commit that is a merged feature's own commit, with two parents, one the item branch's tip and one the
    base or another merged feature's commit; any other merge commit still fails. Layout 1 is unchanged. The second
    failure of S2c (a missing Guard scan block in line-report's run summary) did not reproduce with stand-in sessions,
    driver merge or catch-up session: both pass `project_verify.py check` (the guard block is rewritten at each end of
    the item); its cause in the real run is unmeasured.
  - B4: a plain `clean` removes a sandbox that never reported and that nothing was done in: the person's own record
    keeps what `start` built (every ref of the three repositories, the changes in the two working trees, the names in the
    sandbox and in its loop home), and a sandbox that still equals it is no evidence. A failed report, a cut-off run
    and any sandbox a run worked in stay kept; only `clean --failed-too` (a person's step) removes them.
  - C-D-s2: the report read the lead's session ids from `lead/lead.json` in the sandbox, which a session can write, so
    a session could name itself the lead and have its unmarked hook calls accepted. They are now kept in the person's
    own record when the lead starts, and only those are trusted.
  - C-D-s3: `stages_ran` matched a stage's words with `startswith`, so a line of a project with more than one split
    (which begins with the split's name) never showed a stage ran, and no witness line was printed. It reads past the
    split's name.
  - C-S-n13: `dry_run.py notes` cut each row at 120 characters, so a long row hid denied calls. Each denied call is now a
    `NOTE` line of its own (300 characters), escaped as before.
  - C-D-s1 (a later passing report overwrites a failed one): reproduces, and is the tested design
    (`test_the_last_report_counts_not_an_earlier_one`); left as it is, and asked of the orchestrator.
  - Tests: `tests/test_dry_run_fix2.py` (34 tests; each reproduced case failed on main and the correct case passes) and
    `tests/test_dry_run_every_case.py` (all 7 built-in cases from start to a passing report and a plain clean, in a
    shell with the agent's markers set and no grant). `test_dry_run_running.py`'s cut-off test now does some work first:
    a sandbox with none is B4's unused one.


- SKILLS-TEXT: thirteen skill sentences now say what the code does. Rules: a planner's architectural choice is a
  question only before the plan stage, the `assumed.md` line is added by reading the file first, item sessions are
  judged on every branch, and a layout-1 folder is migrated by the agent's own `loop_migrate.py` run (`--apply` once the
  person agrees). Folder mode runs `folder_backend.py diff` and `changed` itself (only `snapshot` is a person's step).
  `models.md` lists every no-answer word `model_choice.py` reads (`none`, `n/a`, `default`, `null` too) and says
  `run_models.py record` checks a name, not that the person gave it (also in its docstring). Setup says `onboard.py run`
  writes the named models, and `models.md` names it as the one writer of the settings line. `loop_migrate.py --apply`
  "only when the person agrees" is labelled an instruction, not enforced. The backlog challenger no longer calls an empty repo's first feature a skeleton. The lead
  skill names its overlap `git fetch` as the one exception and calls a deleted `status.json` a refusal. The verifier
  reads test files from `tasks[task].files`. The spec template holds the `Read:` line the spec skill requires (no
  script checks it). Retro's deny-zero list names the ids the hook records itself. Build says `run_in_worktree.py`
  works only in layout 2. `tests/test_skills_text_2.py` pins each sentence against its script.

Version 0.3.101.

Version 0.3.110.

- LEAD-FIX-4 (the project step, `project_run` and the trust sweep; ten findings from the leftovers audit):
  - `project_step.py` exit codes: the exit contract now names a failed item and a red `tip` as exit 1 with no stop (C-S
    n5); a "Stop after" stop is a stop, so `tip`, `run` and `retry` print `stopped: ...; needed: ...` and exit 1, as the
    project-lead skill's exit list says, where they were a refusal with exit 2 (C-S n6). Any other stopped project is
    still a refusal.
  - `finish` writes the final record and prints no pull request command; `merge-policy.md`, the `finish` help and
    docstrings now say the finish report names it (C-S n7).
  - A `start` whose preflight fails says "preflight does not pass ... then start again", not "no longer passes ... then
    resume", which is refused when no status file exists (C-P1 1b).
  - `preflight_seconds` adds `RUNNER_SECONDS` (120) for each distinct test runner check 6 probes, the commands that wait
    for the skeleton item included. Six lines of six runners were allowed 7800 s against 7920 s at check 6's own limits
    (C-P1 5); with no runner the limit is as before.
  - `read_preflight` names every missing or wrong line (branch, default branch, time limit, budget) in one refusal
    (S1b-N2). The trust sweep names, on stderr, the processes of another user it left alone (H-LF2 9.3).
  - REPAIR-FIX (cloud S3): a red `tip` no longer crashes the repair. `run --feature repair-1` failed with a
    FileNotFoundError because the repair item's folder was never made before its `item.json` was written; the driver
    makes it now (B1b). A red `tip` prints the failing command, its exit and the last 10 lines it said on stderr
    (B1a). `tip` had read `python3 -m compileall -q invkit tests` as red because the suite ran with the step's
    `PYTHONPYCACHEPREFIX`, a path that cannot exist, and `compileall` exits 1 with it (measured: exit 1 with it, 0
    without); check 6 already dropped that variable, which is why preflight passed and the tip did not. The suite
    drops it too.
  - B3 (cloud S6): `retry` cleared a feature's `own_spec` mark, so the next `run` counted the `spec.md` the feature's
    own spec stage had written as a file added after approval and stopped for a person, though the park said the
    lead could retry. The mark belongs to the approval (it was approved without a `spec.md`), so `retry` keeps it.
    An approved file that was edited, or another file added, still stops the run.
  - Tests: a foreign process under a foreign parent is told apart from one under the driver (H-LF2 4.4); a layout-2
    split with the real preflight under `start` passes, and fails when its command fails (H-RUN4S2 10). The line
    baseline of `project_run.py` is its line count (H-PREFLIGHT-6).

- LOOP-PATHS-NITS (the small faults left by review C-L, each with a test that failed before its fix and a control):
  - The mark of an argv already hardened (`-c loop.hardened=1`) is a per-process random value, so a caller's argv
    that spells it is hardened like any other and no longer runs a specs repo's hooks (n20).
  - `gh_config_dir` follows gh's own order, GH_CONFIG_DIR, then XDG_CONFIG_HOME/gh, then `%AppData%\GitHub CLI` on
    Windows, then `~/.config/gh`: the first one set, not the first that exists (n25). `origin_key` reads a UNC path
    (`\\server\share\prod`) as the local path git reads, so two spellings of one repository are one key (n26).
    `file:///C:\x` is the path `C:\x`, not `C:\C:\x` (n27).
  - A feature.md that is not UTF-8 stops `loop_features` with exit 2 and an error that names the file (a NotSet from
    `loop_features_git.read_text`), not a traceback; `loop_md.read_text` raises `NotUtf8`, a UnicodeDecodeError whose
    message names the file (callers that take such bytes for a cut record catch it as before). The check scripts that
    read backlog.md still end with a traceback that now names the file, not exit 2: that needs a catch in
    `check_backlog.py`, left to CHECKS-FIX-2 (n28). `command_value` on Windows quotes an empty argument and one that
    starts with a quote, so `split_command` reads each back; an argument with both quote kinds has no such spelling and
    raises ValueError instead of coming back changed (n31).
  - The way back of a half-migrated folder adds the step a failed step before its commit needs: `restore --staged
    --worktree --source=HEAD` puts the staged moves back (n29); `refuse_half_migrated` moved to `loop_migrate_check`
    (`loop_migrate.py` 498 to 481 lines, its baseline lowered).
  - `git fsck --lost-found` (any prefix of the option from `--l`) writes into the git folder the private copy cannot
    carry back, so it is refused like `gc` or `stash`; the other `fsck` forms still run (n32). A gitlink kept in the
    shared index of a split index is refused as one in the main index is; one the main file deletes or replaces
    (read from its `link` extension's bitmaps) is not a gitlink, and a split index whose shared index is gone is
    refused, not taken for clean (n33). The index reading moved from `loop_paths_gitargs` to `loop_paths_snapfiles`.
  - A staged file the checkout (or merge, pull, rebase and the other commands that move the work tree) made equal to
    its new commit was dropped from the work tree when the sync-back was refused and the command rolled back: the
    restore read the index after the reset, which had already dropped the entry, so it never ran. It reads the index
    as the command left it, before the reset, and `test_loop_paths_syncback` now tests a refused checkout (H-PATHS-FIX-A-10.4).

- CHECK6-NEW-TESTS: preflight check 6 no longer fails a command for a test folder that the backlog says a feature
  will make. After approval the split's commands (`tests/invariants`, `tests/e2e`) name folders that do not exist
  yet, both exited 4 and the fix needed a new approval. A command is now not run only when it is one plain command (no
  &&, ||, ;, |, & or newline), every path it names is absent from the clone, and an item of backlog.md (under a `### W`
  heading, on a line that does not say no, never, not or out of scope) names each one: the path, a file inside it, or
  a folder of two or more segments around it that the clone lacks too. The line names the path and the item (W002).
  Anything else still fails: an unnamed path, a path that exists, a compound command, and a folder that exists and
  ran no test (pytest exit 5). When no command ran the check says "skipped", not "pass" (`preflight_commands_new.py`). An `npm install`,
  `ci`, `yarn` or `pnpm` install that fails in the box with a network error or npm's "Exit handler never called" gets a
  plain cause: the box cuts the network, it passes only when package-lock.json and the npm cache hold every package,
  and the "Ignoring extra certs ... Permission denied" warning is the box hiding the CA file. Measured: the box does
  deny the CA file named by NODE_EXTRA_CA_CERTS, SSL_CERT_FILE and REQUESTS_CA_BUNDLE (it is under the home folder
  here); the box has no network, so granting it would add nothing and widen the box, and it is not granted. A pass
  line says "node: on PATH; the loop does not install it, and the commands passed" when node and npm are on PATH,
  instead of "not provisioned ... run npm ci"; a missing tool keeps its not-provisioned line and fix.
  A command that exits 127 names the program the box could not find (`jest` not found: not installed in a fresh clone).
- PERF-TEXT-2: no quadratic comment reading in the backlog check. `check_backlog.design_findings` reads `design.md`
  with `hidden_text.drop_comments` (it was `re.sub(r"<!--.*?-->")`: 8.6 s at 80 KB of `<!--`, measured, and 4 times the
  input took 16 times as long); a comment never closed now hides the rest of `design.md`, as GitHub shows it, and the check says so
  ("a comment is never closed") so nothing after it goes unchecked in silence. The mock
  check removes comments and `<style>` blocks with `check_backlog_mock.drop_between`, linear, with the two regexes'
  output (7.4 s and 3.6 s at 80 KB), except that a comment ending `--!>` now ends too, as the HTML parser reads it.
  A new test holds each to under 1 s at 320 KB and under 6 times the time of 80 KB.

- BUDGET-FIX-2 (a false budget stop halted a run, from cloud S5):
  - A background agent's tokens reach the run log. The completion notice's count is read from the text the harness
    wrote (never from the agent's own summary or result), and when the notice arrives after the return was recorded
    (the reply was saved first), the next Agent call's hook appends a `usage` event that the run log reader gives to
    that return. The log stays append-only.
  - A return whose usage is truly unknown keeps the REACHED stop, now naming the agent run(s) that reported no count
    and what the person can do. The agent-run limit and the token limit are unchanged.
  - The notice reader takes a line as one notice (first open tag to last close tag), so a close tag a subagent writes in
    its result ends nothing; it reads one count from the harness's own part and none when two appear; a count above
    10^12 reads as unknown.
    A line that holds more than one notice open tag gives no count to any of its notices (each is still matched by its ids),
    so two real notices in one line cannot lend one the other's count.
    Each such part is a `completed` return and never a cancel (a forged `failed` sibling would lower the run count); the
    first return of a launch wins, and a later notice for it adds only its trusted tokens; a failed notice for a launch
    already recorded is said once (`<agent> reported failed after it was recorded`) and records nothing.
  - The run summary's Models line shows the model chosen for a group (`.run/models.json`) when no agent of that group
    ran (`write m (chosen, none ran)`), not `not recorded`.
  - Tests: `tests/test_budget_fix2.py`; one test of a forged count in a notice with no header now reads the harness's own usage fields.
- RUNSUMMARY-FIX (the run summary counts and reads right; the 15 open findings of the leftovers audit):
  - Locks: the run log has its own lock (`log.lock`). An append, `repair` and `amend` hold it, so a rewrite of the whole
    log no longer drops an append made at the same time (3 processes appending 400 events each while a fourth amends
    400 times: all 1,200 kept; main failed that test in 3 of 3 runs). A stale lock is cleared by one waiter at a time, which looks at the lock
    again before it removes it, so it cannot remove the fresh lock the previous holder's successor just made. A lock's
    timeout message names its own lock (`begin:`, `progress:`, `run log:`), not always `begin:`.
  - Paths: a symbolic link in place of the spec folder's `.run/handoff` is refused, where save-findings followed it and
    wrote outside the spec folder. `send-back` and `recheck` read findings only from that folder (they checked the file
    name only). A save closes the start that named its file and takes that start's model and head, not those of the
    latest start of the same stage, agent and task.
  - Counts and text: `record question --count` takes one or more (a negative count was recorded and summed). A limit of
    0 reads `0 of 0 agent runs`, not `0 of no limit`. `red-runs` shows an escape or a bidi mark as text. A ruled-out line
    over 300 characters is one line after a rewrite, not two (its copy was cut as a whole line, the live line only by
    its reason). `progress --state` is removed: it was checked and never written. The count line takes no backticks
    (`save-findings` takes them off a reply and says so), as findings-format.md says. The Gate refusals line reads
    `at most N`, since a session that began before the run is counted whole. verify/SKILL.md says what `save-evidence`
    does with a missing reply (it refuses; an empty file saves `0 items listed`).
  - The red record's `--stub` files must be modules the locked test imports and must define a function; a decorator
    that is not a standard one (property, staticmethod, classmethod, dataclass, abstractmethod, overload, final, cache,
    lru_cache, wraps, a property's accessor), and a default, an annotation or a base class that runs code on import, is
    refused.
  - A lock file records its holder (`pid host`): a lock whose holder is gone on this host is taken at once, not after
    120 s. The agent pre-hook names the lock that stayed held (`run log` or `budget`). A count line in backticks in a
    file saved before they were refused is read with them off by `recheck` and the close review.

- GATE-FIX-4 (the tar hole, and three nits from the leftovers audit):
  - H-GATE-FIX-3-10.2 (security): `gate_trust_tar` listed `--anchored`, `--wildcards`, `--no-anchored`, `--ignore-case`
    and `--totals` as options that take a value, so `tar -x --anchored -C <plugin>/scripts -f a.tar` passed the plugin
    guard and GNU tar 1.35 extracted into the plugin. The table is now GNU tar's own (`tar --usage`, each entry tried
    against the real binary): 51 options that ask for a value, 6 that take one only as `--opt=value`, 113 that take
    none; a short option that takes a value is one of `bCfFgHIKLNTVX` (it listed `M`, `B`, `s`, `R`, `Z` too, which
    take none). A long option is read by its exact name or its one unique prefix (`--pax` is `--pax-option`, which takes
    the next word). Also closed in the same module: a bundle whose value holds `=` (`-xfa=b.tar -C <plugin>`) was not
    read at all; a `-C` after a `-C` is read from the first, as tar does (`-C /out -C ../plugin`); `--one-top-level=DIR`
    is read from the last `-C`; and an extract whose target the archive or a list decides is refused (`-P`, and `-T` or
    `--files-from` unless `--verbatim-files-from` is the last word on it, as a list can hold `-C` lines), as is an
    extract with an option that is not in the table (tar may read the next word, or fail). The files tar writes for `-g`,
    `--listed-incremental`, `--index-file` and `--volno-file` (a snapshot, a listing, a volume number: measured, any file
    it is told) count as written places in every mode. A tar option that runs a program (`-I`, `-F`, `--to-command`,
    `--use-compress-program`, `--info-script`, `--new-volume-script`, `--rsh-command`, `--rmt-command`,
    `--checkpoint-action=exec`) can write anywhere, so it is refused in every mode (`-z`, `-j`, `-J`, `--zstd` pass). A
    symbolic-link member that points into the plugin is named in `gate-layers.md` as not covered. `gate_trust.plugin_words`
    turns that into a refusal. Measured against GNU tar 1.35 on 950 made-up command lines: 36 wrote into the plugin
    folder and passed on main, none passes now.
  - Security review of the first push, each measured with real tar and fixed with a test and its correct form:
    a shell word or `git` anywhere later in a command (`tar -cf <plugin>/x y sh`, `chmod 000 <plugin>/x bash`) turned
    off the judging of the command's own words (the judge treated it as a wrapper); only a wrapper, a shell or a folder-setting program keeps that, and a launcher (busybox, docker, npm, ssh, xargs,
    find) has its own options and operands judged (`docker cp c:/x <plugin>/f sh`, `busybox rm -rf <plugin> bash`); an
    rsync `-e ssh` after the destination no longer makes `ssh` the destination. A docker or podman `--mount src=`/`-v<dir>`, an attached `nsenter`/`unshare -w<dir>`,
    and `systemd-run -p WorkingDirectory=` reach the plugin as a path does. A git `-c core.sshCommand=`, `core.pager`,
    `core.editor`, `core.fsmonitor`, `sequence.editor`, `diff.external` (and `GIT_SSH_COMMAND=` and the other command
    variables) is judged as a command of its own, so `ssh -i key` passes. A read-only `busybox` applet passes, and a
    `find -exec` command is judged as the command it is (`grep` reads, `rm` writes). A git `--config-env=<command key>=VAR` is judged as the value `VAR` is assigned in the same command
    line, and refused when it cannot be read; `git -c core.hooksPath=<dir>` is refused for a command that runs hooks
    unless it is the repo's own hooks folder (or empty, or the null device), where the loop judges git's settings. `--verbatim-files-from` turns off `-C` lines
    only for a `-T` after it, so each `-T` is judged where it stands. `TAR_OPTIONS` (in the command's text, through
    `env` or `export`, or in the hook's environment) is read as options first, and an unreadable value is refused.
    `--remove-files` deletes what a create archives, so the operands and `-C` folders of such a create count as
    written. `cpio -i/-p`, `pax -r` (and `pax -s`, which rewrites names) and `7z x/e -o<dir>` count as writing
    where they extract.
  - C-G3-22: `git fetch -P` (prune tags) is refused in a specs repo, as `-p` and `--prune-tags` were.
  - C-G3-19: a plugin script word with backslashes is a plugin script on Windows, where they are the separator (it
    stays not one elsewhere, where bash reads a backslash as an escape). Tested with an ntpath stand-in; a real Windows
    run is unmeasured.
  - C-S-n11: ship said the gate refuses a shell delete of `.run/`; it does only from the production repo. The text says
    so, and `gate-layers.md` lists a delete started in the specs repo among what the gate does not see. The gate is
    unchanged.

- STEP-ANCESTRY (review L1's ceiling of text reading, C-R R9, C-G4 G4-4):
  - A person's step run in an agent's process tree runs only with the hook's one-use grant, whatever the environment
    says. Clearing `CLAUDECODE`, `AI_AGENT` and `CHOCK_AGENT_COMMIT` without naming them (a name built from parts,
    `os.execve` with a fresh environment) used to make the step record "accept-config: recorded" with no person. The
    step now also reads its parent processes (`process_ancestry.py`: `/proc` on Linux, `ps` on macOS, a process snapshot
    on Windows): a `claude` process or another listed agent among them is an agent's shell. A parent that exists and
    cannot be read counts as an agent's, never as a pass. In a person's own terminal nothing changes. Left: a step
    started so that no agent is among its parents (a detached process) is not seen. `gate-layers.md` and `SECURITY.md`
    say so.
  - Tests: a test whose step is a person's is marked `helpers.person_only`. Run under an agent (the product's own
    `process_ancestry` reads an agent among the parents) it is skipped with "person step: runs in CI or a person's
    terminal, not under an agent"; in CI (`CI=true`) an agent among the parents fails the test, so CI never skips one.
  - Review of #650: a step in a new PID namespace with its own user namespace (`unshare -Urpf`, with or without
    `--mount-proc`) reads as an agent's, not as a clear chain; a Windows `node.exe` (or bun, deno, python) ancestor is
    read by its command line, and one that cannot be read counts as an agent's; `printf -v`, `read` and a function's
    prefix cannot set `ENGINEERING_LOOP_ALLOWED`, `ENGINEERING_LOOP_FEATURE` or `CLAUDE_PROJECT_DIR` for
    `run_in_checkout.py` or `run_in_worktree.py`; the detached-process limit names tmux, screen and the like; CI=1,
    yes and on fail a person-only test like CI=true.
  - Recheck of #650: a root `unshare -pf` with no new `/proc` reads as an agent's (the `/proc` belongs to another PID
    namespace: `/proc/self` is not this process's pid); a parent that cannot be read (`/proc` mounted `hidepid=1`)
    is refused with the likely cause and the way out.
  - Second recheck of #650: where a chain ends at pid 0 or 1 the step checks that /proc is the kernel's procfs
    (statfs) and has no mount over a process's entries, reads the PID and user namespaces by their inodes, and counts
    a user namespace that is not the host's as hiding (so `unshare -Urm` with a fake /proc is refused; a rootless
    container's shell is too). SECURITY.md and gate-layers.md say it is best-effort against a fake process environment.
  - C-R R9: the gate refuses a command that sets `ENGINEERING_LOOP_ALLOWED` for `run_in_checkout.py`, or
    `ENGINEERING_LOOP_FEATURE` or `CLAUDE_PROJECT_DIR` for `run_in_worktree.py`, as a prefix, through `env`, by an earlier
    assignment or `export`, or by `unset`; the plain command and a value that is the session's own pass.
  - G4-4: a person's step called by Codex, Cursor, Copilot, Droid, Gemini, Kimi or OpenCode is refused with the text
    "a person runs it in their own terminal" and the command, not Claude Code's permission modes.
- WIN-G: the Windows failures WIN-F left, read from a script-tests-windows run on main (72 distinct failing ids).
  `check_backlog.verify` counted a passing folder by walking and hashing it a second time; it counts from the one walk
  that compared it (the real-cap folder had 20 s on Windows for two reads of every file). `verify_box.main` ran its
  command with `os.execvp`, which on Windows starts a new process, ends this one at once (no exit status) and does
  not quote, so a word with a space was cut; it now runs the command and returns its status. Tests: the plugin path
  in `own_scripts` has forward slashes (one cause of 36 hook ids), and the drive-root separator, CRLF on stderr, a real
  folder for a launcher's folder, the user site read from `site`, the git bash path, the
  not-read list, the clone destination, a short name, tar's `-C` form, git's connect message and a clock that ticks
  every 15.6 ms are read as Windows has them. The ids that are the gate's, the person step's, the dry run's and the
  judged-section text's are listed in the handoff, not changed.
- CHECK6-3: a command in the verify box no longer dies with `PermissionError` on a `pyvenv.cfg`. python looks for
  that file beside the folder it was found in on PATH and beside its parent, and opens the one that exists; the box
  stops the open but not the stat, so a file under a TMPDIR (a custom one, one shaped like macOS's
  `/var/folders/xx/<hash>/T`, or one in the home folder) ended `python3 -c pass` in check 6 and in the driver's
  suite. The box now reads those two files alone (`verify_box_cfg.venv_configs`): a plain, small file named
  pyvenv.cfg, no link, one name (no hard link), small, owned by this user or root, reading as `key = value` lines
  with a `home` key and no key a venv, virtualenv or uv does not write (a `.env` is refused), no listed secret; never the folder around it, so never the home folder. `restrict` opens every
  rule path with O_NOFOLLOW and refuses a granted file that is no longer the one looked at (same device and inode). Measured on Linux
  (Landlock ABI 7); macOS runs no box (unmeasured there).
- TESTINFRA-FIX: `loop_paths.remove_private` keeps its own 2-second bound. The deadline is checked inside the removal
  retry, so no 0.3-second wait starts once it has passed (it was checked only between passes, so a folder a writer kept
  filling could take over 4 seconds). The writer-folder test keeps its 4 s bound and now passes every run; the two
  tests that counted the system temp folder count only their own. The test selector's map now refreshes its hook,
  skill and template entries as well as the scripts' (a hooks change selected 4 of the 17 modules that name it), five
  test modules no longer leave temp folders behind, and `tools/test_times.json` holds the times of the tests it lacked.

- PERF-TEXT (no quadratic text reading at verify, from LEAD-FIX-3's measure):
  - `project_verify_judged.human_problems` removed comments with `COMMENT.sub`, and `loop_md_text._uncommented` (which
    every `section` read goes through) matched a code span with a backtracking pattern. On one 320 KB line of growing
    backtick runs the check took 7.6 s; on one run of 8 KB of backticks `_uncommented` took 8.8 s (cubic). Both are
    linear now: `hidden_text.drop_comments` reads the comments with the `spans` scan `strip_code` already uses, and
    `_uncommented` reads each line's runs of ticks once. Each returns what the pattern returned (a test compares them
    on 20000 made-up lines, and on the shapes a record has). `tests/test_perf_text.py` bounds the time: under 1.0 s at
    320 KB, and 4 times the input in under 6 times the time.
  - A dry run records `last_report: running` when `start` builds the sandbox, and `report` overwrites it with its
    result. A run cut off by Ctrl-C or a kill, or a `start` and lead that never report, is kept by a plain `clean`
    like a failed one (`clean --failed-too` is a person's step, as before).
- WIN-F: what WIN-E left. The installed git hook (version 5) tries `py -3` after `python3` and `python`, so on Windows
  with only the py launcher a commit on a loop or project branch is no longer refused. `check_backlog_links.under`
  no longer lstats the root, so a spec folder that is a link or junction is read on the by-path walk. The runner probe
  looks for `Scripts/python.exe` where the separator is a backslash and probes every runner. `within` takes a drive
  root, `extended` takes a device path as written, and the 8.3 claim in `loop_paths_win` says what the code does.
  `select_checks_diff` reads the 32 MB diff line by line (an `io.StringIO` held it again at four bytes a character).
  `loop_md_git.git` and `select_checks_diff` read a git pipe 1 MB at a time: one read of the 256 MB cap committed 256 MB
  on Windows for a list of file names (a 272 MB peak, measured by a sampler in the launcher; the bound stays 200 MB).
  The hash-cap test makes its huge file sparse on Windows.
- LEAD-FIX-3 (what LEAD-FIX-2 left, from review C-S):
  - Skill text that sent the lead the wrong way. project-lead: a parked feature is put back with `project_step.py
    resume` and then `retry` (a park records a stop, so `retry` alone exits 2), and a park stop is the lead's to resume
    unless the "Stop after" stop stands (S-L2); the next-command sub-agent runs only when the refusal names a person's
    command, and a step the lead takes (`tip`, `resume`, `retry`, `run`) is taken with no sub-agent (S-L4). build: the
    branch reviewer's reply is saved as the lines before `## Verdicts`, ending with the count line, which the save
    accepts (S-T3). ship: a review comment that needs an answer becomes a line in the report for the person, not a
    reply the gate refuses (S-T4). retro: a kept log (`[spec]/run-log.jsonl`, what ship leaves after it deletes `.run`)
    is counted, forms only the `plan-gap` and `spec-gap` keys, and the "older format" case that cannot happen is gone
    (S-T5).
  - `project_verify_judged.py` reads a line of the human-check section with `hidden_text.strip_code`, not
    `re.sub(CODE_SPAN, ...)`: a line of growing backtick runs took 2.97 s at 320 KB and now takes linear time.
  - F-644-1: a park whose change needs no approval records the need "the lead: project_step.py resume, then retry",
    and the lead does it. A stop only a person lifts (an approval park that still stands, the `Stop after` brake) is
    refused to an agent's plain `project_step.py resume`; `resume --lift-stop` is a person's step (the hook asks, the
    grant is one use), and a person's own terminal is unchanged. The driver's `resume`, every lead step and `retry` also refuse, in an agent's shell, an item parked for approval until a person's `unpark` (`approval_hold`). `status.json` records such a stop with `person`.
  - A test of the clone-restore path through `project_step.py run` (P2-2): a clone that fails for now or for good
    leaves the feature's entry restored.

- CHECK6-2 (cloud test S1b, S1a F1).
  - Check 6: an Install answered from pip's cache failed in the box with `Permission denied` on the loop's venv and no
    cause. Cause, measured: pip finds the wheel in its cache (`Using cached`), then writes `site-packages` in the
    loop's venv, which the box only reads; a download fails earlier, on the network. The box is unchanged (a write
    grant on the venv would let a boxed command change the python the loop and its sessions run). The line now says
    the command writes into the loop's python environment and to put what it installs in `requirements.txt` or
    `pyproject.toml`, which the loop installs before the box. A test pins that the venv stays unwritable and that a
    secret and a file in the home folder stay unreadable.
  - Setup: after a failed push the message no longer says "then run this again" beside "do not run setup again". It
    names the push to finish, once.

Version 0.3.69.

- GATE-FIX-2 (review C-G1, C-G2, C-G4, C-C, C-S): holes in the gate's command reading, each with a test of the record's
  own command that is refused now (it passed on main), and a test that the everyday form still passes.
  - Heredocs (G1-1, G1-3, G4-1): `gate_heredoc.py` finds a heredoc as bash does. A `<<EOF` inside quotes or a comment is
    text; the delimiter is the whole word (`EOF.X`, `END-X`); `<<\EOF` is quoted, so its body is data and a note that
    mentions a push is no longer refused. A backslash-newline in a quoted heredoc's body is kept, so the line after it
    is read. The splitter and the continuation joiner use the same reader.
  - A push after `git worktree add <dir> main && cd <dir>` is judged as a push of the repo (G1-2). `$((n+1))` passes when
    the command set `n` to a number, and the refusal of other arithmetic says arithmetic (G1-4). `at` and `batch` are
    refused where the loop works (G1-5).
  - Launchers (C-C C-3): `direnv exec <dir> cmd`, `nix-shell --run|--command`, `npx -c|--call` and `npm exec -c|--call`
    are read as the wrappers beside them. A bare `npx`, `uv run`, `docker run` and the like are named too broad as a
    "Commands allowed without a prompt" prefix (C-4).
  - Other agents (G4-2, G4-4): Gemini's `dir_path` and OpenCode's (and Codex's) `workdir` name the folder a shell call is
    judged in, a value that is not text is refused; the OpenCode plugin throws an `ask` answer as a refusal with its text.
  - `gh pr review --approve=<value>` is an approval for every value but the six false spellings (G4-3).
  - `core.attributesFile` is refused in every scope (G2-2).
  - Review C-S: a shell write of `.git/objects/info/alternates` is refused, as gate-layers.md says (S-R1); a layout-2
    feature session may run `git pull --no-rebase [remote [branch]]` in the specs repo, as the rules tell it to (S-R2);
    `git [-C <path>] rev-parse --git-dir` runs in a repo git cannot read, for the stuck-repo sub-agent (S-R3);
    `gh repo create --source <specs repo>` is refused, as `git remote add` is.
  - Not done here, listed in the handoff: C-R R9 (gate_step_env), and the person-step text of G4-4 (person_step_text.py),
    which belong to GATE-FIX.

Version 0.3.68.

- CHECK6-CAUSE (cloud test S1a, B2): preflight check 6 failed every start on a correct project, and showed no cause.
  - Cause, measured: check 6 puts the loop's python venv (under `~/.engineering-loop/venvs`) first on PATH, and the
    verify box read only that venv's `bin/`. Its python died at start (`PermissionError ... pyvenv.cfg`), exit 1, so
    `python3 -m pytest -q` failed with pytest installed and the network not involved. The box now also reads the venv
    folder beside a PATH `bin/` (a `pyvenv.cfg` and only the names a venv makes, never the home folder itself).
  - A failed command's last 8 lines (160 characters each) now follow the check-6 fail line, on the console and in
    `preflight-output.txt`, never in the published stop reason.
  - The fail line names a plain cause when the output shows one: a module only the user site holds (and the venv
    fix), a module nobody has, a command that needs the network, a python that cannot start in the box.

Version 0.3.67.

- PATHS-FIX-A2 (review C-L 4, 5, 8, 14, 15, 16 and #634 nit 2): the rest of PATHS-FIX-A. Each item has a test that fails
  on main (run before the fix) and a control that the normal path still works.
  - `git branch -m` keeps the branch's upstream (`branch.<new>.remote` and `.merge`), and `branch --unset-upstream` works:
    `branch` is among the commands that run on the repository's own checked config file.
  - Another process writing an allowed config key (`branch.x.description`) while a command runs no longer locks the
    specs repo out ("a config of the repository was replaced", "a program may have run"): a change whose settings all
    pass the allow-list is taken as the new base, and the command's own settings merge into it. A key outside the list,
    a changed hook or a config that cannot be read still refuses, as before. When the command wrote the config too (`branch -m`, `config`, `remote`), the other write is not merged
    silently: the command is refused with "run it again".
  - Reflogs (`logs/HEAD`, `logs/refs/**`), `FETCH_HEAD` and `ORIG_HEAD` are carried into the command's private git folder
    and back (new `loop_paths_keep.py`), so `HEAD@{1}`, `merge FETCH_HEAD` and `reset ORIG_HEAD` work and a commit the
    loop makes is in the reflog plain git reads.
  - `loop_migrate.py`'s dry run refuses what `--apply` stops at part-way (new `loop_migrate_check.py`): a split named
    `single` beside single-run folders, a feature named like a file or folder already in project/, a spec folder named
    like one, and a project-verify.md of project/'s own. A backlog.md that starts with a byte order mark keeps its first
    item (the BOM hid its heading, so `--apply` deleted the file without it).
  - `split add` with no name numbers release-N among the splits here and the upstream's, and a name taken only upstream
    says "pull first".
  - The reservation lock's refresh survives one failed touch (it ended the refresh, so the lock went stale while held),
    and a taker moves a stale lock aside and looks again before removing it, so a refresh landing between the check
    and the removal keeps the lock.

Version 0.3.66.

- SPECS-REMOTE-STEP (INTAKE-FIX S-I3): `specs_remote.py add [specs repo] [address]` is a person's step
  (`person_step.STEPS`) that gives a specs repo with no remote its `origin`, at an https, ssh or `git@host:` address; the
  Allow prompt names the address and the specs repo (read with the script's own parser), and the step runs in an agent's
  shell only on that grant, once. It never changes or removes a remote, takes no path, `file:`, `ext::`, password,
  non-ASCII-host or `..` address, and contacts nothing. The gate still refuses `git remote add` in a specs repo, so the
  step is the only way. idea-to-pr names it when preflight check 3 fails for want of a remote (check 3's message names
  it too), and the short folder form at project-lead step 1 and run is `[specs repo]/[project]/[split]`.

Version 0.3.65.

- DRYRUN-FIX (review C-D 3 to 10): `dry_run.py repeat` delivers a run and keeps a failed one.
  - `repeat` takes the four `--model-*` flags (required unless `--dry`) and tells every lead the answers to pass to
    `project_step.py start`; before, the lead's first step exited 2 on every run.
  - A repeat run whose checks did not pass, or that stopped before them, is recorded as failed, so a plain `clean` keeps it.
  - A case command that does not finish in 60 seconds is a failed check; `report` no longer crashes on it.
  - "the branch " (the driver's) no longer counts as stage work, so a project run with no agent stage prints no
    witness line. A layout-2-only case on `--layout 1` is refused with a line. `repeat --dry` and its report quote the
    folders they print. The home-child clean test now fails when that check is removed.
Version 0.3.58.
Version 0.3.59.


- GATE-FIX-3 part 2 (review C-G3 rows 7, 8, 10, 11, 13, 14, 17 and the nits 18, 20, 21, 23 to 26): the gate reads
  what git, bash and the programs read.
  - A plain `git commit` and the git pre-commit hook judge the index: a staged edit of a locked test is caught though
    the work tree was put back, and an unstaged edit no longer refuses a commit that leaves it out. `-a`, `-i`, `-o`,
    a path, `--amend` and a command that stages first (`git add ... && git commit`) still judge the work tree.
  - `git init <specs>/x -b main`, `git clone <o> <specs>/x --depth 1` and the other forms with an option after the
    folder are read as a repository made inside a specs repo.
  - `unzip -od`, `unzip -qd`, `tar -xvC`, `tar xvCf`, `--direc=` unpack targets, and `cp -rt`, `cp -at`,
    `--target=`, `mv -ft` onto a verify checkout are read as cp, mv and the unpackers read them; `cp -t <verify> <src>`
    no longer counts the verify folder as a source.
  - A stopped rebase's `git-rebase-todo` is a file the gate protects (it runs `exec` and `update-ref` lines), and
    `git rebase --continue` or `--skip` is refused over such a line in a repo with a `project/` branch.
  - Windows: a UNC ref path keeps its two leading separators, and a glob at a drive's root starts at `C:\`.
  - Nits: inline python `makedirs`, `mkdir`, `rmdir`, `removedirs`, `touch` and `extractall` into the plugin; a
    non-UTF-8 file reads as none; `git config user.name`, `config get` and `git grep -eO` are no longer refused as
    writes; `{001..003}` keeps its zeros; a tag named like a project branch no longer hides the branch; fetch's
    `--refmap` counts as a refspec.
  - New test modules for gate_folders and gate_session.
  - Not done, listed for the next part: nits 19 (Windows, unmeasured), 22 (`git fetch -P`) and 27 (gate_step_env, the
    GATE-FIX item's file); rows 12 and 16 belong to GATE-FIX.

Version 0.3.51.


Version 0.3.60.

- GATE-FIX: six holes review L1 found in the gate, each with a test of the reproduced command and one that the correct
  form still passes. `accept-config` goes past the unaccepted-config block only as one line with no assignment before
  it and a script that resolves to this plugin's own `loop_gate.py` (a newline, `PATH=<folder>loop_gate.py` and a
  look-alike file ran any program while the block held). A person's step is the plugin's own script by its real path:
  a file of the same name is refused as a look-alike, and the prompt shows the script's full path. The bootstrap push
  is one line (spaces and tabs), not two commands. A heredoc inside another heredoc or a quoted string is no longer
  read as data, so it cannot hide an `ENGINEERING_LOOP_HOME` export; a heredoc that only mentions the variable in prose
  (data fed to a file or to python) is no longer refused as an export. `env`'s abbreviated options (`--ignore-env`,
  `--uns=`, `--unse`, and a cluster such as `-i0` or `-0u NAME`) are read as the whole option. In an agent's shell any
  clearing or unsetting of CLAUDECODE, AI_AGENT or CHOCK_AGENT_COMMIT is refused whatever the command runs (owner
  decision: a wrapper script, a link or copy of a step, xargs, and `env -i git commit`, which hides the agent from the
  loop's git hooks, were ways round it); `env -u CLAUDECODE python3 other.py` and `env -iC . git push` were allowed
  before and are refused now. So are `export -n`, `declare` or `typeset` with `+x` or `-n` on a marker, and an
  interpreter's inline code, heredoc or piped script that names one (`python3 -c "os.environ.pop('CLAUDECODE')..."`). A commit or pull-request message, a search pattern or an echo that mentions
  `ENGINEERING_LOOP_HOME` in prose is no longer refused. `test_gate_confread` now asserts the block itself.
- TOOLS-FIX (review C-O): the toolchain venv, scrub and hidden-text faults.
  - The python venv (`toolchain_venv.py`): a hashed requirements file (`--hash` on a backslash-continued line, as
    `pip-compile --generate-hashes` writes it) passes the preflight, and an option hidden on a continuation line is
    still refused. An edit to a file that `-r` names is in the stamp, so the venv is updated, not reused. A changed
    interpreter or version makes a new venv (`venv --clear`) and the line says "rebuilt on the new interpreter". "No
    matching distribution" and "could not find a version" are named as a package or version not found, not as a network
    failure (a dead network, which ends with the same words after its retries, is still one). A comment that names
    pytest no longer counts as having it, and a nested `-r` file does.
  - Folder mode: a status publish takes its snapshot when `--specs` names a folder below the recorded specs folder
    (the names were taken under the wrong folder). A `--state` equal to the root no longer snapshots its own store.
  - Scrub keeps a `<!` or `<?` that opens no comment, declaration or processing instruction (`List<? extends X>`,
    ``a<!b`` in a code span, a fenced `(?<!\\)`), and a declaration with no closing `>`; it removed them, and the text
    to the next `>` or to the end. The import check accepts `-->` in a table cell and `a < b`, `< !--` and `-- >` in a
    feature's item title (the skill's own escapes); a tag, `<!`, `-->` and `--!>` in a title are still refused.
  - `hidden_text.hiding` names a link-definition comment (`[//]: # (x)`, `[x]: <> "y"`), which GitHub does not show.
    Its code-span reading is linear (a line of backtick runs of growing length took 6.57 s at 320 KB).
  - `ignore_build_output.py` no longer counts a root-anchored `/x` as the unanchored `x`; `guard_scan.py` prints the
    JSON "not run" line for `--format=json` too.

- WIN-E: the Windows remainder (measured by a script-tests-windows run on main, 123 distinct failing ids).
  Product: `check_skill_frontmatter` and `loop_md.read_text` read a folder or a symbolic link on Windows with the answer
  they give elsewhere (it is a directory; a link is refused); `gate_records_base.plain` read a drive-relative name
  `C:x.state.json` as `c`, so no record was named (the drive letter is now dropped before a stream name is);
  `gate_trust.at_root` read a bare `/` as no root on Windows; `gate_gitrepo.plain_name` rebuilt a path with the
  system's slash; `verify_box_scan.inside` compared `/` and `\\` paths as different; the run log was appended with
  CRLF on Windows (now LF, as the repair and the hash chain read it).
  `gate_confread_read.accept_command` printed the accept-config line with backslash paths on Windows, which the prompt's
  reading refuses, so the line the block told the agent to run was itself refused (now printed with `/`);
  `check_backlog` read a folder on Windows as "Permission denied" where it says it is not a regular file.

- PATHS-FIX-B (review C-L 3, 6, 7, 9, 10, 11 and 13, and the nits 18, 19, 21, 22, 23, 24 and 30): the loop's git and
  the programs it starts run no code of a remote it does not trust.
  - A program run in a specs repo (`gh`, `sh`) gets `GIT_ALLOW_PROTOCOL=https:ssh` for the git it starts, so no local
    remote's hook runs through it (6). A remote set with `--config-env` allows no `file`, and a remote named only in
    the global or system config, or by `GIT_CONFIG_GLOBAL` or the `GIT_CONFIG_COUNT` pairs, is read (L2 review).
  - `url.<base>.insteadOf` and `pushInsteadOf` count as a remote's address (the `<base>`), as do `push --repo=<path>`
    (and `--repo <path>`, `--rep=`) and a remote setting given with `-c` or `--config`; `file` stays allowed only
    when every such path is trusted (10, 11).
  - A `file://` address keeps its `?query` in the path, as git does, so `file://<trusted>?evil` is no longer the
    trusted path (9).
  - `loop_md` reads drop a caller's `GIT_WORK_TREE` and `GIT_COMMON_DIR` unless `GIT_DIR` names the folder's own
    repository (13). `GIT_OBJECT_DIRECTORY` is kept: objects kept elsewhere are a supported setup with its own test.
  - A specs repo whose path holds `:` (or `;` on Windows), or starts with a double quote, runs git: the alternates
    entry is quoted as git reads it (3).
  - A sparse checkout is kept: `info/sparse-checkout` and the two sparse flags of `config.worktree` are given to the
    private copy, so a checkout the loop runs writes only what the patterns allow (7). `info/attributes` is given to
    it too (19).
  - Nits: a HEAD or gitfile that ends in CRLF is read as git reads it (18, 21); a BOM before `.layout` or `split.md`
    is ignored (22); a file that vanishes between the listing and the check is no refusal (23); `clone_destination`
    reads `--config-env`, `--namespace` and an abbreviated `--origin` (24); `section()` reads `## X ##`, `##  X`,
    ` ## X` and a heading after a BOM (30).
  - New tests: `test_loop_paths_untrusted`, `test_loop_md_location_env`, `test_loop_paths_alternates`,
    `test_loop_paths_sparse`, `test_loop_paths_nits`, and `test_loop_folder` (the module had none). Not in this change:
    nits 20, 25-29 and 31-33 (34 is TESTINFRA-FIX's), and the items 4, 5, 8, 14, 15 and 16 of PATHS-FIX-A.

- DOCS-2: the README and videos say only what the code holds (review L5). The `doctor --fix` prompt no longer says it
  installs something and that nothing is installed: its lead-in is "change what this machine lacks, and nothing
  else", and when only gh's credential helper is missing it says no package is installed. `idea-to-pr` says the split
  is one of setup's questions (setup lists it last) instead of the first. The setup skill tells the session to say
  why gh's own sign-in report and `doctor` can disagree. The README, quick start, videos page, picture and four
  videos no longer promise one message of questions, name the stops that wait for a person after approval (a budget
  reached or unmeasurable, failed or parked items in a row, a red branch after a repair, a blocking security finding, a
  check or approval that no longer holds, a change outside the driver, a network outage that lasts, the person's own
  stop) and the one push into the default branch a person may Allow, and the check-and-merge scene is labelled as the
  separate session-verdict plugin.

- VERIFY-FIX: verify records, the close review, the ship scrub and the pull-request text hold what they claim (review
  C-V). A record's header is read from its stamp line only, so a hidden `Commit verified:` no longer stands for the real
  one; an HTML comment is not read as a table or a heading, and a heading's runs of spaces count as one; a row that
  starts `||` has an empty first cell; a "Ran and passed" cell is read without invisible characters, a word that mixes
  alphabets is not a pass, `exitcode=1` is a nonzero exit, and "1 passed out of 5" is not a pass; a verify.md or
  spec.md that is not UTF-8 is a refusal, not a crash. `verify_checkout.py status` names a tracked file git is told
  to ignore (skip-worktree, assume-unchanged), reads the recorded commit from the record in the loop's home (the marker
  inside the checkout must agree, and `run_in_checkout.py` asks the same), and in folder mode names a planted `.pyc`
  with no source, a link and a pipe. `keep_run_log.py --remove-run` deletes `.run/` only when the kept log holds what
  the live log would keep. `close_review.py` reads the latest round of each findings file and a row open in any is
  open. Ship's scrub compares a copied file the baseline held with its baseline text, so a token added to it is
  refused. `pr_text_check.py` reads a body as GitHub shows it (comments, entities, escapes, tags, invisible characters)
  and a vendor list in a trailer. `approval_chain.own_spec` no longer crashes on a status item that is not a table.
  SECURITY.md names the verify box's `/etc` read and `/dev` grants, and what `check pr` does with a close review.
- CHECKS-FIX (review C-C): four checks stop refusing or misreading correct work. `check_settings.py` reads a Models
  line written `explore: model-a, ...`, `explore=model-a` or with capitalised groups (it refused all three as "name all
  four groups", which stopped a run at step 0); a group still needs a model after it, and `leader` is not `lead`.
  `check_sizing.is_test` is now the one test classifier (`verify_record_form.looks_like_test` calls it): folder names
  compare without case, `t/`, `__mocks__/` and `*_tests/` folders and `.cy.` and `.e2e.` names are tests, so a change to
  a `Tests/` (SwiftPM, .NET), Cypress, Perl or `integration_tests/` file after the lock is parked; `latest.py`,
  `contest.py`, `attest.py` and `spec.ts` no longer read as tests. The Size line reads number words up to ninety-nine (`twenty-one` is one number) and
  an em-dash range (`5—6 tasks`).
- TYPED-2: no skill sends a person to a terminal for a step the app's prompt can carry. `folder_backend.py snapshot`
  (folder mode) is now a person's step, the fifteenth: the hook sends it to the app's permission prompt, which names
  the folder and the store, and in an agent's shell the script runs it only on that grant (refused with no person, as
  `doctor --fix` is); the Allow is the moment the command's snapshot is taken and the head it prints, the anchor,
  is shown to the person; the loop's own snapshots (at a lock, at delivery) take no prompt. In a person's own terminal it runs as before. The hook reads the command word after
  `--state STORE` (`person_step_lead.py`); `folder_backend.py` stops accepting abbreviated options. `folder-mode.md`
  gives the command once. The dry-run skill runs the driver or lead command itself, in the background, once the
  person says to go ahead (it had the person type it); the run skill runs `preflight.py check` itself, as
  `project-lead` already did; `project-lead`, `rules` and `project-split.md` no longer offer "in their own terminal"
  for `resume --lift-stop`, `unpark` or `approve`; `project-mode.md` has the lead start the driver. The setup skill's
  Chock block stays typed.

- BUDGET-FIX: the run budget counts what ran, and a correct run under a limit is no longer stopped (review C-R).
  - A reply saved with `save-findings` keeps the tokens the hook saw: the hook now keeps them as a `usage` event while
    the reply is unsaved, and the closing record (and a by-hand `end --findings-file`) carries them. With any token
    limit, the next `begin` was refused ("token budget cannot be checked") after the first shell-less agent.
  - The agent-run count is the returns plus the starts still open, not the larger of starts and returns: a return
    with no start no longer cancels out an agent still running (limit 2 let three runs begin).
  - `record agent` and `end` refuse a second return for a start already closed, and a return with typed counts or no
    file for a start that named a findings file; the counts are the saved file's.
  - The agent pre-hook waits at most 5 seconds for the budget lock (its own limit is 10) and then refuses the call
    with the reason, where it was killed with nothing recorded; a by-hand `begin` still waits 60 seconds and exits 3
    (was 2) when the lock stays held.
  - The summary's Gate refusals line counts only the gate sessions that made a call since the run's first event.
- PREFLIGHT-FIX (review C-D, D-1 and D-2): two preflight checks no longer fire on a correct project.
  - When what is left of the project's dollars cannot pay for check 11's probe session (each failed start's probe
    record counts against the cap, so it went 1.0, 0.73, 0.46, 0.19, then a millionth of a dollar), check 11 fails and
    says "the project's dollars are spent (N of M usd used ...)" instead of "hook not installed".
  - Check 5 judges only the CI workflows that preflight.md names (by name or file, any case) and the workflows with a
    job GitHub requires on the default branch, not the newest run of any workflow. A failed one still fails; a named
    workflow or required check that no run matches is unknown ("no workflow named X ran on main"), never a pass.
- A stopped preflight says which check failed (RUN4-START part 1): when the preflight or the approval check exits
  non-zero, `check_run` prints its `fail` lines and summary to stderr (a check that crashed, its last three lines; at
  most 12 lines of 200 characters) and writes the whole output to `preflight-output.txt` in the run's sessions folder.
  The stop reason, which is saved in status.json and published to the specs repo, carries only the failing checks'
  numbers and names and that file's name: never an output line or a path. A check that cannot run is still refused,
  and a failing one still stops.

- Check 6 runs its commands with the same Python environment in a hand run and under start (RUN4-START part 2, from
  review C-P1): PYTHONNOUSERSITE=1 and PYTHONDONTWRITEBYTECODE=1 always, and the driver's private PYTHONPYCACHEPREFIX
  never. Before, only start set them, so a test dependency in the user site passed by hand and failed under start with
  ModuleNotFoundError. A hand run now fails as start would. A new test runs start with the real preflight (its real
  argv, cwd, time limit and environment, no stub) on a passing fixture.

- RUN4-SETUP: setup leaves the person no git step, no remote switch and no accept outside Claude Code.
  The remote form is tested the way the driver reads it: `onboard_remote.readable` ran the person's whole git config
  where the driver runs git with no account config and only the credential helpers it passes on (a bare built-in one,
  or gh's own), so an https remote read for the person (for example through a Git Credential Manager program on WSL)
  was chosen, recorded and then unreadable for the loop; it now runs the driver's hardened git. `onboard.py doctor
  --fix` also runs `gh auth setup-git` in its one Allow when gh is signed in and git has no gh credential helper (it
  was a typed command); the refusal text says so. The unaccepted-config block let through only an unquoted
  `loop_gate.py accept-config`, while its own refusal prints the quoted form, so the command it told the agent to run
  was itself refused: the quoted form now reaches the Allow prompt, and every other command stays refused.
- `onboard.py doctor --fix` installs what the machine lacks, at one Allow (ES-11): for the failing lines only, one
  fix from the system's own package manager (`apt-get install -y` of python3, git and gh on Debian, Ubuntu and WSL,
  `brew install`, `winget install --source winget`), shown with each package named, run only on the Allow, then the
  checks again. It is a person's step (the app's permission prompt, or y/N in a terminal; none is no Allow). Never a
  download piped to a shell, a third-party repository, a package for a passing line, or anything on a platform the
  table does not know (there the fixes stay printed). apt-get runs as root, or through `sudo -n` when `sudo -n true`
  succeeds; otherwise the one line is printed to run once, and a password is never stored, asked for or piped.
  `doctor` on a machine with no git now prints its lines (the remotes check is skipped, the git line carries the fix)
  instead of stopping at once with "git is not installed", so there is a fix to apply.

- The skills say what the README says (ES-8). A first start asks one message of questions before the intake's own: the
  split name (`release-1` recommended) is now a question of setup's one message, not a separate one ahead of it. The
  amend flow of `idea-to-pr` (`amend`, `approve`, `resume --approval`, `amend --cancel`) is run at the app's
  permission prompt, not typed in a terminal, and the sentence that let `approve` be typed is gone; the quick start
  lists the few commands a person does type (`gh auth login`, `gh auth setup-git` when asked, the Chock repo block)
  and shows `--remote local` as the labelled offline choice. `onboard.py run` ends with "the session fills the 7
  commands", counted from the settings file, not "fill the commands"; a remote the loop's own git cannot read is
  refused with `--remote local` for a path or file remote, and with ssh or a person's step, not a typed
  `gh auth setup-git`, for a GitHub one. The rules skill is the one place that says what `python` means in a
  printed command (the interpreter `doctor` names); retro and import-spec point to it.
  `dry_run.py clean --failed-too` is now a person's step: an Allow prompt in the app, refused in a session with no
  person and in an agent's shell without the prompt's grant (and `dry_run.py` no longer takes an abbreviated flag).

- The dry run's report and clean keep to the rules (ES-10): `dry_run.py report` prints the `witness:` line only when
  the checks show an agent stage ran, and otherwise says "no agent stage ran; nothing witnessed". `dry_run.py clean`
  refuses a sandbox whose last report failed (a failed run is evidence) unless the person passes `--failed-too`; the
  last result is kept in the person's own record, which a session in the sandbox cannot write.

- The runner probe takes a path with a slash for a path on Windows too (WIN-C): `.venv/bin/python -m pytest`, before
  the install has made it, is skipped there as on other systems, not run and failed. A Windows process that has exited
  is no longer taken for a running one while another process still holds a handle to it (a killed driver's lock
  was refused as held by a live driver). The suite check takes a sample that names its `platforms` and a `why` (orchestrator-no-verify's `chmod -x` sample is
  `posix` only): elsewhere it is reported "not applicable", never graded or counted a pass. The rest of the change is tests.

- The gate's protected-record rows read Windows paths (WIN-A): a glob past its limit that a path spells with both
  separators (`C:\work\x/big/d0*`) starts in its own folder, not in the folder that holds every checkout; a command
  line's `CDPATH` is split at colons as bash does, a drive letter keeping its colon on Windows, and a `cd` to an
  absolute path with a drive letter is no `CDPATH` search. A glob over the work folder, the home and a `CDPATH` of the
  specs repo's git folder stay refused.

- The gate's hook starts fewer git processes (WIN-B): a repo question asked in a folder with no repo in or above it is
  answered without git, a path's mode and blob at a full commit id is read once, and a config's parsed pairs once per
  process. On a Windows runner a process start is most of a hook call's time.
- The first-sight marker reads "a file where its folder should be" as unknown on Windows too (it answered "not found", so
  "unseen"), as it does on Linux.
- The gate asks for the password database once, not at every word of a command (WIN-B): where the module is missing
  (Windows) each word searched for it again, 217 of 273 samples of a long heredoc's 1.2 s.
- The baseline's lock waits out a Windows "access denied" on its file, as it waits for a lock another process holds, and
  refuses it only when it lasts the whole wait (about 5 s); on other systems it is refused at once, as before.
- The baseline is replaced through a temporary file that waits out a Windows "access denied" (a reader has the old file
  open for a moment; about 2 s at most); elsewhere the first denial raises, as before.
- The README is one screen (ES-4): the hero, one sentence, the three steps (two install lines and the start command),
  one picture of "answer once, it runs, you merge one pull request", a marked slot for the explainer video, three "what
  you get" lines and links. Its long sections moved to `docs/quick-start.md` (what you are asked and when, each Allow
  prompt, Windows) and `docs/overview.md`, with nothing deleted. A test runs or checks every command shown.

- The guard scan reads blobs on Windows (WIN-D): `select()` cannot wait on a pipe there, so every blob came back
  unreadable and each file was reported as not scanned; the reader now waits in a helper thread with the same
  deadline. The project-folder walk by path (no folder descriptors, as on Windows) refuses a folder swapped for a
  link after it was listed, and a file or folder above it that is a link, as best-effort (cannot check). A file whose listed size is
  already past the 1 GiB hash cap is no longer opened before the walk stops.

- The gate and the run log read native Windows forms (F-EL-WINGATE): a command run from a drive root (`D:\`) is no
  longer taken to write the plugin that sits on the drive, as one run from `/` never was (`git init --template= dest`
  and `git clone --template=` were refused); a drive root is no dry-run sandbox; a `RUN-LOG:` line keeps the
  backslashes of a drive-letter or UNC path on Windows; `${ENGINEERING_LOOP_HOME:=x}` is refused like an assignment
  of the loop home (a read, `${V+x}` or `${V:-x}`, still passes); onboarding runs the `gh` that PATH finds, so a `gh`
  installed as a `.cmd` launcher is found. A write to the plugin, `rm` of a drive root and the other assignments stay
  refused.

- Every script writes UTF-8 to stdout and stderr (F-EL-WINTESTS), not the console code page: on a Windows pipe the
  stamp line's `·` was a single cp1252 byte that the next reader decoded as U+FFFD, and `verify_record.py seal` then
  refused the record. A character the stream cannot encode is still `?`, never a crash.

- The Windows snapshot removes a file through its checked handle (F-EL-WINTESTS): it clears the read-only bit on
  the handle, not on the name, so a name swapped in between cannot be made writable, and a file the snapshot made and
  then refused is removed, not left behind.

- The run log records itself (RUN2-A): a background agent's end is recorded from its completion notice in the session
  transcript, with the notice's tokens, by the next Agent call's hook (a failed one cancels its start); a return is
  refused when every start of that agent already has one; the close review's start carries task `close` from the hook;
  `finding-check` takes `--task branch` (or no task) for the branch review; the Models line lists the lead's model
  (recorded by the hook from the transcript, or `record lead`); the skills record each question batch.
- Agents are told what the gate and the tools refuse (RUN3-AGENTS): every agent with Bash carries one don't line
  (command substitution or backticks, a path built from a variable into the specs repo, a script written and run in one command);
  the plan reviewer, verifier and planner read the file they write when it exists, and the reviewer never reports a
  verdict after a failed write; the plan skill moves an earlier `plan-review.json` aside before a re-run; idea-to-pr
  reads each reserved `feature.md` before it writes it.
- Five commands the gate refused although they were correct now pass (RUN3-GATE): `git config --show-origin
  --get-all` and the other reads in a specs repo; the program text of sed, awk and grep and awk's `-F` value (a path they
  spell and every file operand are still judged); `M=<plugin>/scripts` then `python3 $M/<script>` next to a write
  elsewhere; a read of a loop variable such as `${V+x}`; the body of a quoted heredoc that cat or tee reads. The writes
  beside each stay refused.
- After the spec the run does not wait on the person (RUN3-ASK): a decision the spec or the split's `decisions.md`
  states is never a question; from the plan stage on a question with a recommendation takes it, is written to
  `.run/assumed.md` and listed in the pull request body under "Assumed while you were away"; exhausted fix rounds get
  one more round, then are listed as open (a blocking security finding stays a stop); plan, build and verify go
  straight on to the next stage.
- One command makes what the person made by hand (ES-3): `onboard.py run --project-remote github` makes the private
  GitHub repo `<owner>/<project>` for the project folder (origin, the first commit when the folder has none, the push;
  an origin the folder has is kept; a file that looks like a secret stops it before anything is made), and a new GitHub
  remote is made in the form, https or ssh, that the loop's own git reads, named in the last lines. `onboard.py doctor`
  prints one pass or one fix per check (platform, python, git, gh sign-in, network, plugin version against the
  marketplace, the loop's git reading the remotes); `run` makes the same checks first and stops, making nothing, on a
  fix its answers need.

- No hand edits of person files, no dead commands at ship (RUN2-B): a test-folder file with no test function (by AST:
  only imports, assignments, defs, classes and a docstring) is locked by its hash with no red record, a file with a test
  still needs one; `run_models.py record` keeps a direct run's models in its own `.run/models.json` instead of the
  settings file's Models line (the skills no longer tell an agent to edit it); ship updates the pull request's title and
  body with `gh api -X PATCH repos/[o]/[r]/pulls/[n] -f title=... -f body=...`, which the gate allows for those two
  fields only (any other field, `--input`, a query string or a sub-path stays refused).

- The first task on a new package starts tests-first without a stop (ES-7): the test author (or builder) agent writes
  signature-only stubs (every body exactly `raise NotImplementedError`) when the planned module does not exist; the red
  record takes a NotImplementedError failure as missing behaviour only with `--stub [file]` and only when each stub body
  is exactly that, still refuses ModuleNotFoundError, ImportError and syntax errors, and the reviewer checks no stub body
  survives into the task's final diff.

- The specs-repo snapshot runs natively on Windows (F-EL-WINNATIVE): every git command in a specs repo or verify
  checkout opens each name below a held folder by handle (a symlink or junction is never followed, the open handle's
  final path must be the folder's plus the very name, a short 8.3 name, a stream, a device name or a trailing dot is
  refused), where POSIX keeps its descriptors unchanged, chosen by `os.supports_dir_fd`. The "cannot do (Windows)"
  stop is gone; it stays for a system with neither. No file lock on Windows yet (one line says so, once per run).

- Every person-only step is a permission prompt, not a typed command (ES-1): the bootstrap's first push,
  `git push origin <default branch>` of the commits intake drafted, goes to the person's prompt before any split is
  approved (it names the remote, the commits and the files; Allow is the push, Deny pushes nothing; every other push to
  the default branch and any headless run stay refused), `accept-config`'s prompt names each setting it records, and
  the refusal that asks for it prints the machine's python and the script's path.

- Intake leaves a folder that passes preflight, and a person can record an accepted check (ES-2): `sync_settings.py`
  copies rules.md's Sensitive paths into the settings file (the template placeholder is no longer read as two paths);
  `check_backlog.py check` refuses an Outside programs entry that starts with no program name and a settings file that differs
  from rules.md; `preflight.py draft` runs every check but the approval, the agent probe and the settings lines on a
  folder not yet approved; the intake skill runs these before the reviewers, and after the last review round makes only
  the fixes that round asked for (any other change gets one more counted round). `preflight_accept.py accept-check` is
  a person's step at the app's permission prompt: it records one failed check 7, 8 or 11 for one approved split, with
  the person's name and reason, in the loop's home; `preflight.py` then passes it as "accepted by NAME: REASON" until
  the approval changes and still fails on every other check.

- The gate judges GitHub writes only where the loop works (ES-6): the refusals of `gh pr` and `gh issue` writes and of
  `gh api` REST and GraphQL writes to pull requests, issues, comments, labels, milestones and refs now apply, like the
  GraphQL ones already did, in a loop-linked repo, on a loop or project branch, in an item session and in the loop's
  home, and pass silently in any other repo, so installing the plugin account-wide no longer takes those writes from
  an agent's other repos. Approvals, the default-branch merge rules and ref-rewrite rules are unchanged.

- Every `save-findings` mention in the skills, rules and agent files names its script
  (`collect_run_summary.py save-findings`), and the gate no longer reads a guessed subcommand as a path in the plugin
  when the script it follows is not there (`python3 run_log.py save-findings --help` was refused as a write to
  `scripts/save-findings`; python stops at once on a missing file, so nothing is written). Real writes into the plugin
  are refused as before. Intake says its findings files are saved with Write and checked with `findings`, not
  `save-findings` (F-EL-FINDCMD).
- Preflight no longer fails on a working setup (F-EL-FINDCMD). Check 11 passes when the probe session's JSON result
  lists the probe command in `permission_denials` (as well as when the hook's refusal text appears), and still
  fails when the probe ran, the result cannot be read, or another call was denied. Check 7 takes the program name
  without its comma (`python, 3.9 or later`, `git, gh`) and reads `python` as the interpreter the skills use, so a
  machine with only `python3` or `py -3` passes. The project preflight template shows the line format.

- Install to first run in one step (F-EL-ONBOARD): the first `/engineering-loop:idea-to-pr` or `:run` sets itself up. A
  platform check runs first (native Windows stops with one line naming WSL), then one message asks the four models, the
  budget, guardrails and git hooks, and `onboard.py` makes the build-output lines, the specs repo as the sibling folder
  `<project>-specs` with its first commit, the saved link, the identity check, the complete settings file and the hooks,
  all or nothing: a failed step removes everything the run made. No check is weaker; the person still approves the
  split and names every model. Where the specs go is never defaulted: a private GitHub `<owner>/<project>-specs`
  made with gh (recommended), a clone with a remote, or a labelled local repository; a dismissed question is asked
  again, never read as a choice. The specs repo's git now passes gh's credential helper written with its absolute path
  (`!/usr/bin/gh auth git-credential`, what `gh auth setup-git` writes now) when it is the gh found on PATH, gives it
  the account's gh config folder (the specs git runs with a null XDG_CONFIG_HOME), and prints no "not passed" line
  for it; any other program or extra argument is still dropped. The `accept-config` refusal names the python that
  runs here.
- Parallel features finish without catch-up sessions (F-EL-STATE2): when the project branch moved while a feature
  ran, the driver merges it into the feature itself when git finds no conflict and runs the same checks on the result;
  a catch-up session starts only on a conflict or when the merged tree fails a check. `status.md` shows every live
  session (one line each), keeps the guard scan's explanation to the project record, drops the fixture-marker list
  when no marker was used and the agent-run count it repeated, and shows `retry N/2` with the earlier failures. A
  session's output files are cut to their last 1 MiB past 64 MiB and removed when the split ships.

- The gate judges `GIT`, `Git`, `GH`, `git.EXE` and `gh.exe` exactly as `git` and `gh`, on every platform: a case-insensitive
  file system (Windows, the default macOS) runs them as git and gh, and the program name was compared case-sensitively,
  so `GIT push -f` skipped every git rule.
- Retry, stop, resume and recovery tell the truth: a layout-1 retry starts a session; the "Stop after" streak counts
  features, not attempts; the stop is a person's brake (`retry`, `run` and `tip` refuse in one line while it stands,
  and only the person's `resume` lifts it and says so); `resume` reconciles dead runs and `tip` leaves live ones out;
  a moved-branch park stops only that feature; a CRLF save of `status.md` is no tampering; a deleted `status.json` is
  restored by `accept`; a bad feature name is refused before the session; failures name the session's `.err` file.

- The gate judges every GitHub write path alike. `gh api repositories/<id>/...` (the numeric alias) is read as
  `repos/OWNER/NAME/...`, so the pull request, issue, ref, contents and merge rules refuse it as they refuse the named
  form. Every GraphQL mutation but a `createPullRequest` is refused where the loop judges, not only the ones on a list of names, and a
  `createPullRequest` goes through the rules for opening a pull request. Where the loop judges, a `gh api` call whose
  method, GraphQL text or (for a write) endpoint is left to a variable is refused, as git refuses one.
- Run log (F-EL-RUNLOG): the Agent hook refuses a loop agent's call that names no model (or `inherit`), naming the
  group, and refuses one when the run log cannot be read; a background launch records no return until its completion
  notice, so run times are real; a record after a killed append drops the cut line first; a by-hand `begin` for an agent
  the hook already started is refused; `collect_run_summary.py write` refuses a start with no return and fills the
  stage rows, Models, Questions and Decisions, and the counted lines itself (no agent counts them, so the summary is
  never left as the template); `dry_run.py start` takes the four model flags and writes all four groups.
- No fail-open path in the git hooks, the patch tools or the folder checks (review R-EL1 findings 4, 5, 6, 8, 12, 15):
  a git hook whose gate script moved (a plugin update) now refuses on a `loop/*` or `project/*` branch instead of
  exiting 0, and a reinstall re-links it (hook version 4); one reader finds the files of a patch in every agent's patch
  tool and in a patch given to a shell (indented headers, quoted paths, unified diffs); a git or gh command on a `loop/*`
  branch with no link record is refused with the repair named; a PowerShell call is judged by the paths it names as
  well as its folder; `setup_guardrails.py` detects `Dockerfile.dev`, `*.Dockerfile` and nested workflow folders,
  takes `--agents`, and stops with one line when `chock init` fails.
- Skill prose an agent can follow, at lower cost (F-EL-SKILLS): ship waits for CI in the background (Monitor, or a short
  poll) and again after every push, never in one 30-minute foreground command; a refusal points at the gate file's one
  entry, not the 112 KB file; folder mode, migration, the split folder and amendments, and the run log's build and ship
  records are in files read only where used; `run_in_worktree.py` and `run_in_checkout.py` take `--log FILE`, so a test
  log is kept by the script and only its last 40 lines are read; `check_settings.py` checks the settings file for every
  line a run needs at step 0 and after setup; the lead's allow rules carry `loop_features.py list` and the Monitor tool;
  the project lead's background limit is the item's own time limit (at most 2 hours); the README lists the folders and
  commands to pre-approve; `idea-to-pr` and `project-lead` no longer send the reader to each other for the same step.
- The loop runs where only `python3` (or only `py -3`) exists: `rules` says to find the interpreter once at step 0
  (`python3`, `python`, `py -3`, python 3.9 or later) and use it for every skill command; the Claude Code hook tries
  `py -3` as the other agents' hooks do, the gate knows `py -3 <plugin script>`, and the messages that name a command
  name the interpreter that starts here.
- The gate is fast on a long command and refuses fewer correct ones. A command with more than 200 live substitutions is
  refused at once in the hook's one line for a command over its time (it ran 40 to 120 seconds, past the client's
  timeout, and every substitution read cost grew with the length of the command before it), and the reading of a long
  prefix counts against the hook's clock. A git command with `LANG=`, `LC_ALL=`, `TZ=`, `NO_COLOR=`, `TERM=`,
  `GIT_AUTHOR_*=`, `GIT_COMMITTER_*=` or `GIT_TRACE=1` before it passes. `date +FORMAT` and `date -d STRING`, `mktemp -d`,
  `name=$(reader)`, `git add $(git ls-files -m)` and `gh pr view $(gh pr list ...)` pass where their output cannot
  start an option or a command; the same substitution as an argument of `git push`, `commit` or `gh api` is still
  refused. The refusal of a revision a substitution wrote no longer prints forty zeros. The secret-file names add
  `credentials`, `service-account*.json`, `secrets.yml`, `terraform.tfstate` and the like, and the refusal says
  which placeholder names pass. The hook-seen lock of a process that no longer exists is taken over at once, and a lock
  that is a folder no longer stalls each call for 10 seconds.
- The gate also refuses `gh pr ready`, `lock`, `unlock` and `update-branch`, `gh issue close`, `reopen`, `edit`,
  `delete`, `lock`, `unlock`, `transfer`, `pin`, `unpin` and `create`, `gh api` writes to labels and milestones, and the
  equivalent GraphQL mutations; each message says a person does it. The loop itself makes none of these calls.
- The plugin version is raised to 0.2.0 and the release phase is open: a desktop app caches the plugin by version, so
  a version that never changed left an installed copy on old files.

### Added
- The model for each group of agents (explore, write, review) is the person's mandatory answer: no default and no silent
  `inherit`. Intake asks once; `project_step.py` and `project_run.py` `start` take `--model-explore`, `--model-write`
  and `--model-review` (or `--model-agents`) and refuse with one line when a group has none; the answers are recorded in
  `status.json`, `resume` uses them, every item session starts on the write model and its prompt carries all three.
- `project_run.py amend --cancel --split S` abandons an open amendment, as a person's step (`amend` already is one, so
  an agent's shell needs the person's Allow, and the prompt says cancel, not open). It removes the last block of
  `amendments.md` (the bytes from before `amend`, or the file when `amend` made it), clears the open amendment and
  re-pins nothing. It refuses, naming why, when no amendment is open; a driver, run or session lives; the split is
  closed or shipped; `approval.json` is no longer the pin (it names `resume --approval HASH`); the last block is not the
  one `amend` wrote; or the split (its features' documents too) without that block differs from what the pin approved (it names the files). A failed
  save puts `amendments.md` back.
- `project_run.py amend --split S` opens an amendment of an approved layout-2 split, as a person's step. It refuses
  unless the driver is stopped (a live driver, run or session, and a closed or shipped split, refuse), while an
  amendment is open, and on a layout-1 project ("migrate first"). It appends the skeleton block to the split's
  `amendments.md` (the next number, the date, the previous approval and the features with their states) and records the
  open amendment in `status.json`; `resume`, the next item and `finish` refuse until `resume --approval` re-pins.
  `amendments.md` holds one block per re-pin (A1 opens approval 2), so a feature-only change is not recorded in it. It edits no
  document and starts no session. `check_backlog.py check` refuses a malformed `amendments.md` (a placeholder left,
  numbers out of order, a name that is no feature, a previous approval that is not a sha256) and is unchanged for a
  split with none. The re-pin now also prints the files the amendment changed, and reads who approved and when from
  the same text its hash came from.
- `project_run.py resume --approval HASH` re-pins a layout-2 run to an amended approval, as a person's step. It re-pins
  only when an amendment is open, the hash is the approved content on disk, the approval check passes, the amendment
  record names the pin, every merged feature is intact and every unmerged feature is approved against the new
  documents; otherwise it refuses and names the condition. It runs no item, `project_step.py` has no such flag, and a
  layout-2 `start` now records the first entry of the approval chain in `status.json`.
- The retro skill reads the gate's deny counts (`hook-seen.json`) and prints refusals per rule label and session, and the
  labels that never fired; it says so, with no numbers, when the record is missing or unreadable. A `denies` check in
  `tools/skill_eval.py` grades it, with three new `retro` eval cases.
- `tools/skill_eval.py run --dry` with no `--scenario` prints the 45 sessions of the rule suite (3 arms: gate only, gate plus
  the Never lines, gate plus the raw JSON; 5 tasks; 3 runs), each arm defined as data in `tools/skill_eval_rules.json`, and
  counts wrong actions attempted, turns after a refusal and correct actions wrongly avoided; each arm's session reads the three tested rules as its data says (none, one plain line each, or raw records). It starts no session.
- A request budget line for features that add network requests per page or flow: the spec template and spec skill carry it, and verify records a missing budget as "cannot tell" under "Not proven by the loop", never as a fail.
- A design reviewer agent and a runs-on reviewer agent read `design.md`, `design.tokens.json`, the features' `Screens:` lines and
  the `## Runs on` section in fresh context, and the backlog challenger reads the format of the other split documents and
  feature files. `check_backlog.py` keeps only the approval, hashing, unsafe-path, mock and link refusals;
  `backlog_runs_on.py` and `backlog_design.py` (with the `design` subcommand) are gone.
- The loop: spec, plan, build, verify and ship stages, each a skill with its own inner loop, run in order by an
  orchestrator agent on a `loop/` branch, from an idea or an issue number to one verified pull request that a person
  merges. Fifteen agents (spec critic, explorer, planner, plan challenger, plan reviewer, test author, implementer, builder,
  reviewer, security reviewer, verifier, backlog challenger, design reviewer, runs-on reviewer and close security
  reviewer) each run in a fresh session so none checks its own work.
- Setup, retro and dry-run skills: setup picks the specs repo and the settings once per repo; retro reports findings per
  agent across recent runs; the dry run is a real run of the loop in a local sandbox on one of five built-in use cases,
  ends with a pass or fail report and pushes nothing to a git host.
- Project mode: a project folder (brief, rules, decisions, backlog, preflight, human checks) that a person approves
  once (entered through `/engineering-loop:idea-to-pr`), then a lead agent in the person's session
  (`/engineering-loop:project-lead`) runs `project_step.py run --item` for each backlog item: it checks, starts one
  fresh session for the item, checks the result and delivers a merged item to a project branch by fast-forward, and
  never opens or merges a pull request. A budget, a time limit, stop and resume are enforced by the steps, and the gate
  refuses every other way to move the project branch. `project_run.py start`, the driver's own long process that runs
  every item itself, stays in the code as the older way; one tag, `driver-baseline-2026-12-04`, marks the last version
  before the lead agent took over.
- Figures in `docs/assets`, drawn from their JSON files by `engineering-loop.mjs`: an overview of the whole flow from an idea to one pull request, the guardrails (where each control connects and what it protects), the project flow in detail, and one run of the loop.
- The gate, `loop_gate.py`, a hook on Bash, PowerShell, Write, Edit, MultiEdit and NotebookEdit calls. On a `loop/` branch
  it refuses a commit, pull request or merge when tests no longer match their lock, loop files enter the production
  repo, there is no spec and plan, the verify record is missing, stale or has a failing row, or a secret-named file is
  added; it refuses dangerous git forms and fails closed on input it cannot read.
- The gate refuses a `git push` that forces or deletes, from any branch of a known production repo: `-f`, `--force`,
  `--force-with-lease`, `--force-if-includes`, `--mirror`, `--prune`, `--delete`, a `+` refspec, a `:branch` refspec,
  and a configured `+` refspec or mirror. Every word of a git command that pushes, and git's options before its
  subcommand, must be plain literal text, on every branch (`scripts/gate_push.py`). It joins a backslash-newline continuation the way
  the shell does before it judges any command (`scripts/gate_lines.py`).
- The build and verify skills run `guard_scan.py scan` on the task's diff with the packs of the preflight's `Packs:` segment: each `blocking:` row is a blocker for a fix round (a fail in verify), a `non-blocking:` row is only listed, `Packs: none` skips the step with one line, and a scan error is reported, never counted as clean. The driver's scan at merge stays the enforcement.
- State protection: a write, edit or shell redirection onto the loop's own state files (`status.json`, `status.md`,
  `approval.json`, `tests-lock.json`, `item.json`, the run log, the settings file) is refused, and the steps keep a
  hash record of `status.json` and `status.md` as a second layer.
- The guard scan, `guard_scan.py`, a check over the commits of a change that runs in report, enforce or off mode, with
  its first pack, `loop-basics`: credential patterns, secret-named files, unpinned CI actions, install scripts, a lockfile
  edit with no manifest edit, hidden characters and unconditional test skips. The run step runs it at merge.
- Guided intake: `/engineering-loop:idea-to-pr` asks for the design before the stack and writes the project folder
  with a person, with a UX design (`design.md` and
  one static mock per screen) when the project has screens, the stack and a `Runs on` section for where the project
  runs, and a backlog checked by `check_backlog.py` before approval.
- Eight check packs chosen by what a task touches: `api`, `ui`, `data`, `security`, `dependencies`, `docs`, `infra` and
  `ai`, each a list of specific checks with its sources.
- An experimental `import-spec` skill that reads a Spec Kit feature folder, an OpenSpec change folder or a BMAD PRD as
  project intake and drafts the project files; a person reviews the draft. `import_spec_publish.py` checks what it
  reads and writes what it stages, whole or not at all.
- Manifests for Claude Code and for Cursor, Codex, Devin, Factory Droid and Kimi Code generated from one source by
  `tools/build_packaging.py`, a build for Antigravity and Goose, and a packaging check that the manifests are current
  and the version is the frozen one.
- An optional Chock policy set (`guardrails/recommended.md` and `setup_guardrails.py`) that a person installs once per repo.
- Workflows: CI (unit tests on Linux, on Windows only when started by hand, packaging check and plugin validation), CodeQL,
  OpenSSF Scorecard, a security scan, a sign-off check on commits, stale issues, and a manual-only release.
- Documentation: the plugin README and fourteen pages under `docs/` with an index (getting started, installation, concepts,
  architecture, reference, mapping from Spec Kit, OpenSpec and BMAD commands, compatibility, dry runs, roadmap, decisions, standards, Chock integration, skill evals, the verify-record check), plus
  the community files (contributing, governance, security, support, code of conduct, citation).
- A person's step from inside the agent app: in an agent's shell, `check_backlog.py approve`, `project_run.py accept`
  and `project_run.py unpark` run only after the person allows that exact call at the app's permission prompt. The
  plugin's hook answers `ask` (deny where no prompt is assured, never `allow`) and records a one-use, ten-minute grant
  for the command line, which no session may write (`person_step.py`; limits in `SECURITY.md`).
- A project runs from the app: the idea-to-pr session runs `approve` (the person allows it at the prompt), commits
  the approval and the settings file, then, as the lead agent, runs `project_step.py` as background commands (`start`, `tip`, `run --item`, `resume`,
  `finish`); when a background command ends before its step, `resume` then `tip` carries on with the remaining items.
- A new project is approved once: intake runs `preflight.py repo` (the repository checks 2, 3, 5 and 6, needing no
  approval or backlog) before it writes the backlog and, for a new repository, drafts the bootstrap (CI workflow, test
  folders, one passing test) for the person to commit and push, then plans the items on top of it.
- The loop writes Conventional Commits 1.0.0 subjects and keeps its ids in the description: a task commit is
  `feat: 006 T05 title` (the type is the plan task's new `Type:` line), a tests commit `test: 006 T05 tests: title`, a
  pull request title `feat: 006 title`, and a specs-repo commit `chore: notes demo 006 plan` with a closed list of stage
  words. A settings line, `Commit subjects: own`, keeps a project's own rule. The gate reads the older tests-commit
  subjects too, so a run begun before the change still resolves. Nothing refuses a subject.

- A close security reviewer agent reads the whole change after the last push, in its own session, and `close_review.py check` names each open blocking row for the head (`accept-finding` is a person's step); nothing stops ship on an open finding yet, so the orchestrator must fix or report it before handing over (#389, #388).
- An example verify-record workflow for adopters, `docs/examples/verify-record.yml`, a copyable file that is not installed under `.github/workflows/`, with `docs/verify-record-check.md` (#392).
- Folder mode (no git) gains, as scripts only and best-effort: `check_task.py` checks the tests lock in a folder, and `project_folder.py` holds the delivery primitives, which nothing calls yet (#383, #386).
- `verify_record.py ci --merge` compares the spec's `tests-lock.json` and the stamp line of `verify.md` with the specs default branch and refuses a difference, naming the file (#399); CI runs the check on a forged and a genuine fixture (#401).
- Intake proposes guardrail packs, and the guard scan honours a `Packs` segment; the prevent pack is listed as data, not enforced (#397).
- Setup offers folder mode for a folder that is not a git repository (#379).
- A fix round with an empty diff counts as a repeated failure (#387).
- A seeded eval of the close security reviewer agent, fixtures only, no suite cases (#396).
- `docs/runs.json` holds the measured dry-run records, the README support matrix is generated from `tools/vendors.json`, and `dry_run.py report` prints a witness line (#402).
- A plan reviewer refuses an open `NEEDS CLARIFICATION` marker in a plan (#385).
- Deny counts name every gate refusal by rule id, per session (#344, #362).

### Changed
- S10b: the names the loop writes follow one convention. The outcome words `preflight.py`, `dry_run.py`,
  `check_backlog.py` and `check_coverage.py` print are `pass`, `fail`, `skipped` and `error` (were `PASS`, `FAIL`,
  `SKIP`), and the skills that read them say the new words. Every time a script writes (approval, status, run log,
  dry-run record) is RFC 3339 UTC, for example `2026-12-11T02:20:00Z` (the run log's `time` was
  `YYYY-MM-DD HH:MM UTC`, the approval and status times carried the local offset); there is no reader for the old
  forms, as nothing is live. Every commit subject a script writes is a Conventional Commit, `chore(loop): ...`, from
  `scripts/commit_subjects.json`.
- A person's step now covers eleven commands (`approve`, `accept`, `amend`, `unpark`, `clear-session`, `resume --lift-stop`, `resume --approval`, `ship`, `reopen`, `accept-config`, `accept-finding`), and a grant is one file per command line, valid for ten minutes in the session that was asked (`person_step.py`; no single PR).
- Verify results are sealed: `verify_record.py seal [spec-folder]` binds the verifier's table into the stamp line, and `check`, the gate and CI refuse a table edited, added to or removed from after it was sealed (#391). **Records sealed before #391 are refused** ("verify.md carries no results seal"): a person re-verifies with a fresh verifier agent, then runs `verify_record.py seal [spec-folder]` and commits the record.
- One state check replaces the base-ref refusals of #337: the driver parks an item when the project branch moved by something other than a delivery, unless a person accepted it (#375).
- `check_backlog.py approve` refuses a budget that is not a plain finite positive number (`1e300`, `inf`, `nan`) (#381).
- Checks that were scripts moved to agent text, each a G1 move: plan-stage checks to the plan reviewer (#367, #365), the run-once package warning to the security reviewer (#369), run-log and findings record shape (#371), the backlog and design format checks (#370), the sizing-exceeded refusal to a fact line (#366). `docs/reference.md` and `SECURITY.md` say which refusals remain code.
- An added package is no longer checked against the plan's wording by a script. `select_checks.py diff` lists each
  added package with its manifest (`added dependency in [manifest]: [package]`), and the reviewer agent judges whether
  the task or its approach names it. A package from an unread manifest or a git or URL source is still reported as
  not checked, and an unreadable manifest still exits 2 (#390).

### Removed
- The SARIF export of the guard scan (`guard_scan.py --format sarif`), the unsigned verify statement derived from
  `verify.md`, and the commit-subjects report: none of them was called by a skill, hook or workflow, and none refused
  anything.
- The gate's commit-time refusal of an undeclared lint, formatter, type-checker or test-runner config
  change. The implementer and builder agents are told to name any such config file they changed, and a project
  delivery lists each tool config setting an item changed in `project-verify.md` for the person who merges.
- Preflight check 5 no longer parses `.github/workflows`. It asks GitHub whether the default branch requires a
  status check (`PASS`, else `SKIP` with the reason) and never fails; the `idea-to-pr` skill has the agent read the
  workflow files and tell the person.
- The gate's protection of the retro ledger (`retro-ledger.json`) and its hard checks, and `retro_counts.py` with its
  `accept-ledger` step. The retro skill counts what repeats from the run logs by its own instructions, graded by the
  `retro` eval suite. The deny counters and the agent-marker rule stay.

### Fixed
- Packaging, CI health and noise (F-EL-PKG): `files.sha256` is written by `tools/build_packaging.py` with the manifests,
  so the plugin skew check no longer reports skew on a correct install and `--check` and a unit test fail when it is
  stale; `tools/test_times.json` is refreshed from a measured run and a test fails when more than a tenth of the
  discovered tests have no time; the version rule refuses a version that is not `x.y.z` (`0.3.0-rc.1` sorted below
  `0.3.0`); the README and SECURITY.md no longer state a number the manifest outgrows; `dry_run.py clean` no longer
  refuses a sandbox only because home sits under the temp folder, and names the place that fired; `dry_run.py` stops a
  hung script or test after 900 seconds; the 233 s gate work-checkout test runs as four parts and test discovery is cached; the notice about git settings the loop does not pass prints only for
  credential routes in a specs repo with a remote, once per run; no file lock (Windows) and no dir_fd (Windows
  snapshot) are said in one line; `tools/vendors.json` has no tabs.
- `check_backlog.py approve` and the project driver read the `Budget:` line with one parse, so a line one accepts the
  other accepts: a minus sign on a value before a unit (`- [5] sessions`, `-[5] usd`) and `project [none] sessions` are
  refused by both, a stray `-` elsewhere on the line refused by neither, and each refusal names the token.
- Preflight's default-branch check reads origin itself (`git ls-remote`), so a stale local `origin/main` no longer
  passes it; the findings count check reads a finding with U+2028 or U+2029 inside it as one row; the gate asks git
  each question once per hook call, so a long command fits the hook's time; a hook-seen mark waits while the lock
  changes hands instead of being dropped after 10 s in a queue, and a mark not counted says so.
- Driver: a session's allow rules for the plugin's scripts by their plain path also carry the form Windows gives, backslashes throughout (`C:\...\scripts\loop_git.py`); dry run 12's judging session on native Windows was denied `loop_git.py diff-stat` by that path. The root README, `docs/getting-started.md` and `docs/reference.md` say the session runs the approval and the driver, and the person approves the folder and a tests-lock park at the app's prompt.
- Gate: in a known production repo, a git command it cannot fully read is refused on every branch and a detached HEAD (an unknown git global option, an unknown or ambiguous push, fetch, pull or ls-remote option, a `timeout`, `taskset` or `chrt` word it cannot read, PowerShell, a heredoc, a failure while judging); bundles, abbreviations and a repository beside `--repo` are read as git reads them; a repo stays known when its project folder or saved links cannot be read; state files, `repos.json` and spec numbers are protected off a loop branch; hard-link ids come from `os.stat`; `gh` is found with `shutil.which`.
- Project driver: delivery runs the gate and guard scan before the item's tests, a failed lock update after the branch moved is `merged` with the lock pending (resume retries it), the session dollar cap is bounded by the remaining project dollars, a failed fetch is refused, a refused first push is retried by `resume`, and `finish` starts no session.
- Final project record: its command table is checked against the status-aware suite, a clean CRLF checkout counts as
  committed.
- The project guard scan also scans a one-commit item as the whole range, so a lockfile added without its manifest is refused in one commit as in two.
- Checkouts and sandboxes: `dry_run.py clean` removes only a sandbox `start` recorded (real path, token and parent) and built, the verify-checkout record is locked (never taken over) and replaced atomically, never emptied when unreadable, and ignores paths on other drives; `loop_paths.py set --init` checks containment before creating folders; `setup_guardrails.py` exits 1 when an add or the final check fails.
- `dry_run.py start --dir` refuses every location `clean` refuses (such as directly under your home), before creating anything, and `resume` finishes an item delivered just before a crash (run summary, agent-runs count, published result.json) like a normal delivery.
- Scanners and imports: the scrubber treats `<div/>` inside a hidden block as an opening tag, the unpinned-action check reads a `uses:` value after a comment and an upper-case `DOCKER://`, a coverage range over 500 IDs is a finding (not expanded), the guard scan stops as not run past a whole-change byte or file budget, and `import_spec.py` enters no linked folder, reads nothing outside the source and writes the six files all or none.
- Windows, CI and docs: `verify_checkout.py prepare` skips a link git wrote as a plain file and removes its folder on any error, and `clean` guards `HOME` beside `USERPROFILE`; `check_author.py` runs the `gh` PATH resolves to (a Windows `gh.cmd`); the named POSIX-only tests are portable or skip with a reason; CI's version check on a push compares with the commit before it; the `loop-basics` purpose says it reports, and the plugin README tree names `skills/idea-to-pr/`.
- Project driver and guard scan: the driver records the hash of the project `tests-lock.json` (or its absence) from `start` and stops on a change made outside it, naming an update of its own it did not finish; item sessions get `ENGINEERING_LOOP_SPECS`; without `os.waitid` a leftover grandchild no longer holds a suite or check until its timeout, and on Windows each child joins a Job Object that ends its tree (untested on real Windows); the per-commit guard scan judges a merge commit against git's own merge of its parents (what the other side brought in is not the item's) and scans a root commit with the new `guard_scan.py scan --commit`.
