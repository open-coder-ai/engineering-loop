"""Whether verify.md is about the current candidate, may merge, and carries the k runs of the new tests."""
import collections
import os
import re

from loop_md import section, table_rows
from verify_record_base import header, quoted, read, refuse_unsafe, same_text, text_form
from verify_record_git import head
from verify_record_ran import plain
from verify_record_summaries import COUNT_AFTER, COUNT_BEFORE, EXIT, FAILURE_WORD, PASSED_COUNT, WRONG, ZERO_FAILURE
from verify_record_table import results_findings, rows


def stale(spec_dir, repo, rev="HEAD"):
    """Return why the record is not about the current candidate; nothing when it is. Needs a well-formed header."""
    verify = read(os.path.join(spec_dir, "verify.md")) or ""
    commit, spec_hash, lock = header(verify)
    hashed_text = text_form(verify)
    found, now = [], head(repo, rev)
    if commit != now:
        found.append(
            f"verify.md verified commit {str(commit)[:12]}, but the branch is now at {now[:12]}. "
            "Verify again with a fresh verifier agent; evidence does not carry over to a later commit."
        )
    if not same_text(spec_hash, os.path.join(spec_dir, "spec.md"), hashed_text):
        found.append("spec.md has changed since it was verified. Verify again against the spec as it is now.")
    path = os.path.join(spec_dir, "tests-lock.json")
    if not (lock == "none" and not os.path.exists(path) or lock != "none" and same_text(lock, path, hashed_text)):
        found.append(
            "tests-lock.json is not the one that was verified. Verify again against the tests as they are now."
        )
    return found + results_findings(verify)


NOT_A_FAILURE = re.compile(r"\bexpected failures?\s*[:=]\s*\d+|\bran \d+ tests?\b")
KINDS = re.compile(r"\b(?:failures|errors)\s*=\s*(\d+)")  # unittest splits its count in two


INTERPRETER = re.compile(r"(?:python[\d.]*|py|node|bash|sh)(?:\.exe)?")
PREFIXES = ("npx", "env", "time", "-3")
SUBCOMMANDED = ("npm", "pnpm", "yarn", "cargo", "go", "make", "dotnet", "mvn", "gradle", "gradlew", "ruff", "mix")
CHECKERS = [words.split() for words in (
    "pytest", "unittest", "jest", "vitest", "mocha", "rspec", "phpunit", "tox", "nox", "mypy", "pyright", "tsc",
    "eslint", "flake8", "ruff check", "npm test", "npm run", "yarn test", "pnpm test", "cargo test", "cargo clippy",
    "go test", "go vet", "make test", "make check", "make lint", "dotnet test", "mvn test", "gradle test")]


def failures(result):
    """Return how many failures a Commands table result states: its largest count, or 1 for a failure with none."""
    text = NOT_A_FAILURE.sub(" ", " ".join((plain(result) or result).lower().split()))
    counts = [found.group(1) for found in COUNT_BEFORE.finditer(text)] + COUNT_AFTER.findall(text)
    largest = max([int(count) for count in counts if count != "no"] + [sum(map(int, KINDS.findall(text)))])
    if largest:
        return largest
    if any(int(code) for code in EXIT.findall(text)):
        return 1
    if counts or any(pattern.search(text) for pattern in PASSED_COUNT):
        return 0
    return int(bool(WRONG.search(text) or FAILURE_WORD.search(ZERO_FAILURE.sub(" ", text))))


def command_key(cell):
    """Return a command cell as two rows of the same command both write it: no backticks, no closing note."""
    return " ".join(re.sub(r"\([^()]*\)\s*$", "", cell.replace("`", "")).lower().split())


def words_of(command):
    """Return a command text's words, each without the folder in front of it; quotes and chain signs part them."""
    return [word.rstrip("/").rsplit("/", 1)[-1] for word in re.findall(r"[^\s'\"`;&|()]+", command)]


def command_head(command):
    """Return the words that name what a command runs, without its interpreter, runner prefix, options and paths."""
    words = words_of(command)
    while words and ("=" in words[0] or words[0] in PREFIXES or INTERPRETER.fullmatch(words[0])
                     or words[0] == "-m" or words[:2] in (["uv", "run"], ["poetry", "run"], ["bundle", "exec"])):
        words = words[2:] if words[0] in ("uv", "poetry", "bundle") else words[1:]
    head = words[:1]
    for word in words[1:] if head and head[0] in SUBCOMMANDED else []:
        if not re.fullmatch(r"[A-Za-z][\w:-]*", word):
            break
        head.append(word)
    return head


def project_heads(spec_dir):
    """Return what the project's settings commands run, [] when no settings file above the spec folder names one."""
    from lean_commands import LABELS
    from onboard_rules import settings_commands
    folder = os.path.abspath(spec_dir)
    for _ in range(4):
        folder = os.path.dirname(folder)
        path = os.path.join(folder, "engineering-loop.md")
        if os.path.isfile(path):
            return [head for head in map(command_head, settings_commands(path, LABELS)) if head]
    return []


def can_be_red(command, heads):
    """Say whether a row's failure is a red run: it runs one of the project's commands or a known checker, anywhere
    in the line. With no command in the settings every row is judged, as nothing tells the project's runs apart."""
    words = words_of(command)
    return not heads or any(words[at:at + len(head)] == head
                            for head in heads + CHECKERS for at in range(len(words)))


def baseline_names(spec_dir):
    """Return, for each line of the build's baseline.md that names a test, the words that stand for that test."""
    text = None
    for path in (os.path.join(spec_dir, ".run", "handoff", "baseline.md"), os.path.join(spec_dir, "baseline.md")):
        refuse_unsafe(path)
        text = read(path) if text is None else text
    found = []
    for line in (text or "").splitlines():
        entry = re.sub(r"^[\s\-*+|>\u2715\u00d7\u2717]+|^\d+[.)]\s+", "", line.replace("`", "")).strip(" |.:")
        if not entry or line.lstrip().startswith("#") or entry.lower().startswith(("none", "no ")):
            continue
        words = [word.strip(".:,;()") for word in entry.split()]
        names = [word for word in words if ("::" in word or re.match(r"test_\w|Test[A-Z_]", word)
                                           or re.search(r"\w\.test_\w|\w#\w", word))]
        found.append(names or [entry])
    return found


def red_commands(spec_dir, verify):
    """Return why the record's own 'Commands run' table shows a red run that nothing answers.

    A red row stands unless a later row of the same command is green, it ran the verifier's broken copy under
    build/scratch, its result is marked '(as required)', or its Notes say pre-existing and name, as baseline.md does,
    at least as many tests as failed."""
    table = [cells + [""] * 3 for cells in table_rows(section(verify, "Commands run (real output)")) if cells[0]]
    found, heads = [], project_heads(spec_dir)
    for at, (command, result, notes) in enumerate(cells[:3] for cells in table):
        count = failures(result)
        answered = "build/scratch" in command or "(as required)" in result.lower()
        if not count or answered or not can_be_red(command, heads):
            continue
        if any(command_key(later[0]) == command_key(command) and later[1].strip() and not failures(later[1])
               for later in table[at + 1:]):
            continue
        if "pre-existing" in notes.lower():
            said = notes.replace("`", "")
            named = sum(any(re.search(rf"(?<![\w]){re.escape(name)}(?![\w])", said) for name in names)
                        for names in baseline_names(spec_dir))
            if named >= count:
                continue
        found.append(f"verify.md: the Commands table says '{quoted(result)}' for '{quoted(command)}'. A red run is no "
                     "pass: fix it and verify again. A test red before the build: Notes say pre-existing and name it "
                     "as baseline.md does.")
    return found


def not_all_pass(spec_dir, cannot_tell=False):
    """Return why the record may not go on: a fail never may, and to merge every requirement must be a pass."""
    verify = read(os.path.join(spec_dir, "verify.md")) or ""
    found = red_commands(spec_dir, verify)
    for cells in rows(verify):
        result = cells[5].lower()
        if result == "fail":
            found.append(f"{quoted(cells[0])} is 'fail' in verify.md. Fix it through the plan stage and verify again.")
        elif result == "cannot tell" and not cannot_tell:
            found.append(
                f"{quoted(cells[0])} is 'cannot tell' in verify.md. The loop may not merge this itself: "
                "leave the pull request open for a person."
            )
    return found


def repeat_setting(spec_dir):
    """Return (k, finding) from a 'Repeat new tests:' line in the spec folder's or its project's preflight.md."""
    import check_backlog
    for folder in (spec_dir, os.path.dirname(os.path.abspath(spec_dir))):
        path = os.path.join(folder, "preflight.md")
        refuse_unsafe(path)
        text = read(path)
        if text is not None and check_backlog.preflight_value(text, "Repeat new tests") is not None:
            return check_backlog.repeat_count(text)
    return None, None


def repeat_state(spec_dir, repo, rev="HEAD"):
    """Return ([why the runs may not stamp], True when k is set and no run names a test).

    Each .run/repeat-N.txt starts with 'commit [sha]' (the commit verified) and holds 'pass|fail|skip [test id]' lines;
    blank lines are ignored; a file of only the commit line means the task added no test (an empty file is
    refused). Only a test that both passed and failed
    is flaky; one skipped in some runs and passing in others is not.
    """
    k, problem = repeat_setting(spec_dir)
    if problem or k is None:
        return ([problem] if problem else []), False
    now, seen, runs = head(repo, rev), collections.defaultdict(set), []
    for number in range(1, k + 1):
        name = f"repeat-{number}.txt"
        path = os.path.join(spec_dir, ".run", name)
        refuse_unsafe(path)
        text = read(path)
        if text is None:
            return [f"Repeat new tests is {k}: .run/{name} is missing; run the tests the task added {k} times"], False
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        runs.append(set())
        if not lines or lines[0] != f"commit {now}":  # an empty file names no commit, so it proves none
            return [f".run/{name} is not about commit {now[:12]}: its first line must be 'commit [sha]'; "
                    "run the tests again and rewrite every repeat file"], False
        for line in lines[1:]:
            result, _, test = line.partition(" ")
            if result not in ("pass", "fail", "skip") or not test.strip():
                return [f".run/{name}: '{quoted(line)}' is not 'pass|fail|skip [test id]'"], False
            seen[test.strip()].add(result)
            runs[-1].add(test.strip())
    if not seen:
        return [], True
    for number, run in enumerate(runs, 1):
        if run != set(seen):
            return [f".run/repeat-{number}.txt does not name the same tests as the other runs"], False
    flaky = sorted(test for test, results in seen.items() if {"pass", "fail"} <= results)
    return ([f"flaky: {', '.join(flaky)}; not stamped"] if flaky else []), False


def repeat_findings(spec_dir, repo, rev="HEAD"):
    """Return why the k runs of the new tests may not stamp; see repeat_state."""
    return repeat_state(spec_dir, repo, rev)[0]
