# What it does not do, and does not protect you against

The short form in plain words. The full lists are [Security](../SECURITY.md) and [Gate layers](gate-layers.md).

## What a run cannot tell you

- **What you meant.** A sentence understood the wrong way can be built, tested and shown that way. Read the pull
  request.
- **Something of your request left out.** The request in the run is the copy the agent wrote down, and the program
  can't compare it with what you typed. Look at the points in the pull request for something that is missing.
- **A test result from code made to deceive.** The tests run together with the changed code, so such code can fake a
  result. For a stranger's code, read the change yourself.
- **More than the tests show.** A test that passes shows that case, not every case. “Sort every list” can be marked as
  shown by a test that sorts one.
- **Which test of a file, with some test commands.** A point is shown by the test it names. Where the test command names
  no single test and can't run one by its name, the title must stand in the file as a new or changed test, and the end
  says that only the whole file shows the point.
- **What one test for several wishes checks.** The first line of the checked result says when one test is named under
  several points, or one point asks for more things than it has tests. Whether the test checks each of them, you see only
  by reading it.
- **Anything without tests.** With no test or no test command, every point says *not shown*.
- **Old tests that broke in a very slow suite.** A test command that takes longer than its limit is stopped (15 minutes,
  or your `- Command time limit: SECONDS` line in `engineering-loop.md`). The loop can then name only the old tests it
  saw fail before the stop, not every one your change broke. One it saw stops the pull request. If it saw none, the pull
  request can still be opened, and the first line of its checked result says that the tests did not end.
- **A second suite that `engineering-loop.md` does not name.** The first setup looks for further suites in the project's
  files, like a web part beside Python, runs each once and saves those that pass. One that is not in the `Unit tests`
  line is not run, and the end names it.
- **Which old test broke, with a runner it can't read.** pytest, unittest, node:test, jest, vitest, mocha, minitest,
  rspec, phpunit, go and cargo are read test by test, also behind a Makefile or a script. Of another runner only its
  exit code and its last lines count. If it failed before your change too and names no test, the end says that a newly
  broken one can't be told.
- **A second opinion on every change.** A change of new tests and documents alone (a readme, changelog, licence or a page
  under `docs/`) is read by nobody but the author, unless it adds a package, you ask (`--care`) or the settings say
  `Independent check: always`. Every other change gets a second reader, which reads your request and the change; it runs
  nothing.
- **A test written inside a source file** (a Rust test module, for example) can't be run without the change, because
  it stands in the changed file. A new one that passes is said so, and counts only when it uses what the change adds or
  changes. Old tests of that kind run as the change left them.
- **What your ignored files hold.** Tests run in a clean copy. Installed dependencies and small settings files that git
  ignores are linked in; other ignored files are not there, and a test that needs one says nothing. An old test that is
  red only in the clean copy is said as that, not as failing before your change.
- **Tests that need something you build first**, like a `dist/` folder that git ignores. With a line
  `- Build: COMMAND` in `engineering-loop.md` the loop builds in the clean copy when a test needs it; a new setup writes
  that line when it finds a build command. Without one, or when the build fails there, the end says “These tests
  couldn't be run on a clean copy, which lacks `dist/` because git ignores it”, and names them. They count neither as
  passed nor as red: the pull request can still be opened, and a point only they would show says *not shown*.
- **A project with git submodules** can't have a lean run yet. It is refused at the start and nothing is changed.

## Saying what it must not do

Say it in plain English: "no pull request", "don't push", "don't commit". The loop reads these forms and keeps to them;
other words are only as good as the model's reading, so look at the `Limits:` line it shows you.

A limit said in plain words, like "do not push", stays for the run. Only words like "You may push now" in a later wish
lift it, and the end of the run quotes them. The program can't tell whether the agent copied those words from you.

Words that speak of your program are not taken for a limit: "With --dry-run, do not push" or "If the tag exists already,
do not push it". The agent is asked once whether you meant the run, and the end names a sentence that was not read as a
limit. To limit the run, say it in a sentence of its own.

## What it does not protect you against

The loop has a guard. It reads each command and file change before it happens and stops the known wrong ones: a forced
push, a push to your main branch, skipping your git checks. It is built for an agent that makes mistakes.

- **A very long command.** The guard refuses one longer than 128 KB, and on Windows one with more than 16 KB outside
  here-documents; write the text to a file and pass the file.
- **An agent that tries to get around it.** The guard reads text. A command hidden inside a script, built while it
  runs, or started by another program is not seen. It is not a sandbox.
- **Tools it is not told about.** A tool that writes files and is not on the guard's list is not checked.
- **Your tests and your code.** They run on your machine, as you. They can read your files and use your network and
  your sign-ins. On the full path the checking agent also runs those tests on a copy in which it broke a file itself;
  where no verify box is available (it needs a recent Linux), that code runs with nothing around it too.
- **Every secret.** A secret split into parts or encoded can pass.
- **Every package.** A package whose name is an ordinary word of your request can be installed without a refusal.
- **What is inside an updated package.** A lock file that changes alone (`npm audit fix`, `cargo update`) passes when it
  only updates packages from the registry your project already uses. The loop reads the lock file, never the packages,
  and Cargo and Python lock files don't say whether a package runs code when it is installed; the end says so. A lock
  file it can't read (it reads those of npm 7 and later, Cargo, Poetry and uv; the last three need Python 3.11) is
  still refused when it changes alone.
- **Text that tries to steer the agent.** An issue, a comment or a file can carry instructions. The loop treats them as
  things to read and cleans some hidden text. That lowers the risk; it does not remove it.
- **You, or someone at your keyboard.** The guard does not stop a person, and git hooks can be switched off.
- **GitHub.** Protect your main branch there. The loop's checks run on your machine.
- **The plugin itself.** Installing it runs code from this repository's main branch. Releases are not signed. Read what
  changed before you update.

## If your workplace has strict hooks

A helper is sent two lines: names and the path of a file, in a folder named by a number. Your request and what was
found stand in the files the helper then reads, in the loop's own folder on your computer and in the run's `.run/`
folder in your specs repository, so your filter can look there too.

One answer does hold words of your change: when a second reader is asked, its findings come back as its answer. It can
write no file, so that nobody else can write its findings either.

What you type, the points file and the code pass your filter as always; a helper writing a filtered word into code is
stopped like any agent. After a refusal the loop stops, tells you and never tries another way. Never put real customer
data into a request.

If helpers are refused, ask whoever runs the hooks to allow `engineering-loop:coder-agent` and
`engineering-loop:reader-agent` by name.

The full path (`--full`, `--feature`, `--item`) names files the same way: a task's commit message, the check packs' text,
the requirements, the test output and the pull request body are files that a command or a prompt names. This is no way
round a hook: your hook still sees every file the agents write and read, and a file one of the loop's programs writes is
seen when it is read.

Some words are still typed: a feature's and a split's name (in folder, branch and pull request title), the short reason
given to a record command, the failing command in a repair run of a project branch, and the parts of a project folder
handed to the intake reviewers. Name features with words your filter allows.
