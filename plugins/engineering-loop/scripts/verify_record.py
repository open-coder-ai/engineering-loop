"""Read verify.md by one schema and one policy: is it well formed, is it about the current candidate, may it merge."""
import argparse
import base64
import contextlib
import hashlib
import io
import json
import os
import re
import stat
import subprocess
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

import check_tests_locked
import loop_paths
from loop_md import requirement_rows, section, table_rows

RESULTS = ("pass", "fail", "cannot tell")
PASSED = re.compile(r"^yes\b|\bpass(ed|es|ing)?\b|\bok\b|\bsuccess(ful|fully)?\b")
NONE_PASSED = re.compile(r"\b0\s+(tests?\s+)?pass(ed|ing)?\b|\bpass(ed|ing)?\s*[:=]\s*0\b|^no\b|\bnot (ok|run)\b|\bdid not\b")
BAD = r"(?:fail(?:ed|ures?|ing|s)?|errors?|errored)"
COUNT_BEFORE = re.compile(rf"\b(\d+|no)\s+(?:tests?\s+)?{BAD}\b")
COUNT_AFTER = re.compile(rf"\b{BAD}\s*[:=]\s*(\d+)\b")
WRONG = re.compile(rf"\b{BAD}\b")
TESTS_RUN = re.compile(r"\btests? run\s*[:=]\s*(\d+)")
NAME = re.compile(r"[\w./\\-]*\w")
FILE = re.compile(r"[\w./-]*\w\.\w+")
COMMAND = re.compile(r"^`?command:\s*\S")
COMMIT = re.compile(r"Commit verified:\s*\[?([^\s·\]]+)")
SPEC = re.compile(r"Spec:\s*sha256\s*\[?([^\s·\]]+)")
LOCK = re.compile(r"Tests lock:\s*sha256\s*\[?([^\s·\]]+)")
BRANCH_NAME = re.compile(r"loop/(\d+-[a-z0-9]+(?:-[a-z0-9]+)*)")
FULL_COMMIT = re.compile(r"[0-9a-fA-F]{40}")
SUMMARY_LIMIT = 140
HISTORY_NOTE = "lock history: not available in this checkout"
TAIL = "Verified by a fresh agent that took no part in the build"
STATUS_TOKEN = "ENGINEERING_LOOP_STATUS_TOKEN"
GIT_BASE = "ENGINEERING_LOOP_GIT_BASE"  # tests only: where the production repos are fetched from instead of GitHub
ENV_PROJECTS = "ENGINEERING_LOOP_PROJECTS"
OWNER_NAME = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
LOOP_REF = re.compile(r"loop/([0-9]{3,})-([a-z0-9][a-z0-9-]*)")
CONTEXTS = (("engineering-loop/verified", False), ("engineering-loop/all-pass", True))
STATES = {0: "success", 1: "failure", 2: "error"}
NO_CURRENT = "engineering-loop: not verified: no current record"
REWRITTEN = "engineering-loop: the specs repo's history was rewritten"
MAX_BYTES = 2 * 1024 * 1024
NET_TIMEOUT = 120
RUN_SECONDS = 480
MAX_POSTS = 400
VERSIONS = 2000
BLOB_BATCH = 50
LOOPBACK = ("127.0.0.1", "localhost", "::1")


class CannotCheck(Exception):
    """The record could not be compared with the repository, so there is no verdict."""


class CannotJudge(Exception):
    """The CI inputs could not be read, so there is no verdict; the text is fit for a status line."""


def read(path):
    """Return a file's text, or None when it is absent."""
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except OSError:
        return None


def refuse_unsafe(path):
    """Raise CannotJudge when a file is a symbolic link, not a regular file, or over 2 MB; an absent file passes."""
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return
    except OSError as error:
        raise CannotJudge(f"{os.path.basename(path)} cannot be read: {error.strerror}") from error
    name = os.path.basename(path)
    if stat.S_ISLNK(info.st_mode):
        raise CannotJudge(f"{name} is a symbolic link")
    if not stat.S_ISREG(info.st_mode):
        raise CannotJudge(f"{name} is not a regular file")
    if info.st_size > MAX_BYTES:
        raise CannotJudge(f"{name} is over 2 MB")


def claim_of(folder):
    """Return a project folder's production key after the file checks; CannotJudge when it cannot be read."""
    refuse_unsafe(os.path.join(folder, loop_paths.CLAIM))
    try:
        return loop_paths.folder_claim(folder)
    except (loop_paths.NotSet, ValueError) as error:
        raise CannotJudge("a project folder's production key could not be read") from error


def sha256(path):
    """Return the sha256 of a file's bytes, or None when it is absent."""
    try:
        with open(path, "rb") as handle:
            return hashlib.sha256(handle.read()).hexdigest()
    except OSError:
        return None


def head(repo, rev="HEAD"):
    """Return the production repo's current commit, or the commit a revision names."""
    result = subprocess.run(["git", "-C", repo, "rev-parse", "--verify", f"{rev}^{{commit}}"],
                            capture_output=True, text=True, check=False, timeout=NET_TIMEOUT)
    if result.returncode != 0:
        raise CannotCheck(f"git rev-parse {rev} in {repo}: {result.stderr.strip()}")
    return result.stdout.strip()


def in_repo(repo):
    """Say whether the folder is inside a git repository that has a commit."""
    return subprocess.run(["git", "-C", repo, "rev-parse", "HEAD"], capture_output=True, check=False,
                          timeout=NET_TIMEOUT).returncode == 0


def lock_hash(spec_dir):
    """Return the sha256 of the spec folder's tests-lock.json, or 'none' when it has none."""
    return sha256(os.path.join(spec_dir, "tests-lock.json")) or "none"


def header(text):
    """Return the commit, spec hash and tests-lock hash the record names; None for a field it lacks."""
    return tuple(found.group(1).lower() if found else None for found in (p.search(text) for p in (COMMIT, SPEC, LOCK)))


def rows(text):
    """Return every body row of the 'Every requirement' table, padded to its seven columns."""
    return [cells + [""] * (7 - len(cells)) for cells in table_rows(section(text, "Every requirement")) if cells[0]]


def tracked(repo, rev="HEAD"):
    """Return the paths the production repo has at HEAD, or at the given commit."""
    result = subprocess.run(["git", "-C", repo, "ls-tree", "-r", "--name-only", "-z", rev], capture_output=True,
                            check=False, timeout=NET_TIMEOUT)
    names = result.stdout.decode("utf-8", "surrogateescape").split("\0")
    return [name for name in names if name] if result.returncode == 0 else []


def names_evidence(cell, repo, rev="HEAD"):
    """Say whether a 'Tests that prove it' cell names a file the production repo has, or the command that was run."""
    if COMMAND.search(cell.strip()):
        return True
    named = [name.lstrip("./") for name in FILE.findall(cell)]
    if repo is None:
        return bool(named)
    paths = tracked(repo, rev)
    stems = {os.path.splitext(os.path.basename(path))[0] for path in paths}
    bases = {os.path.basename(path) for path in paths}
    for name in named:
        if name in paths or ("/" not in name and name in bases):
            return True
        if "/" not in name and name.rsplit(".", 1)[-1] in stems:
            return True
    return False


def problems(spec_dir, repo=None, rev="HEAD"):
    """Return what is wrong with the form of verify.md against spec.md; nothing when it is well formed."""
    spec, verify = read(os.path.join(spec_dir, "spec.md")), read(os.path.join(spec_dir, "verify.md"))
    if spec is None:
        return [f"{spec_dir} has no spec.md."]
    ids = [req_id for req_id, _ in requirement_rows(spec, "Requirements")]
    if not ids:
        return ["spec.md has no requirement rows (R1, R2, ...) under '## Requirements', so nothing can be verified."]
    found = [f"spec.md lists {req_id} more than once." for req_id in sorted({i for i in ids if ids.count(i) > 1})]
    if verify is None:
        return [*found, f"{spec_dir} has no verify.md. Run the verify stage first."]
    commit, spec_hash, lock = header(verify)
    if commit is None or not re.fullmatch(r"[0-9a-f]{40}", commit):
        found.append("verify.md: 'Commit verified:' must be followed by the full 40-character commit hash.")
    if spec_hash is None or not re.fullmatch(r"[0-9a-f]{64}", spec_hash):
        found.append("verify.md: 'Spec: sha256' must be followed by the 64-character hash of spec.md.")
    if lock is None or not (lock == "none" or re.fullmatch(r"[0-9a-f]{64}", lock)):
        found.append("verify.md: 'Tests lock: sha256' must be followed by the hash of tests-lock.json, or none.")
    table = rows(verify)
    seen = [cells[0] for cells in table]
    found += [f"verify.md: {req_id} has no row." for req_id in ids if req_id not in seen]
    found += [f"verify.md: {req_id} has more than one row." for req_id in sorted({i for i in seen if seen.count(i) > 1})]
    found += [f"verify.md: {req_id} is not a requirement in the spec." for req_id in sorted(set(seen) - set(ids))]
    for cells in table:
        req_id, tests, ran, result, reason = cells[0], cells[2], cells[3].lower(), cells[5].lower(), cells[6]
        if result not in RESULTS:
            found.append(f"verify.md: {req_id} result is '{cells[5]}'; it must be exactly pass, fail or cannot tell.")
        elif result == "pass" and not names_evidence(tests, repo, rev):
            found.append(
                f"verify.md: {req_id} is a pass but 'Tests that prove it' names no file"
                f"{' the production repo has at this commit' if repo else ''}; name the test file, or start the "
                "cell with 'command:' when the requirement was proven by running the program."
            )
        elif result == "pass" and not ran_and_passed(ran):
            found.append(
                f"verify.md: {req_id} is a pass but 'Ran and passed' says '{cells[3]}'; it must say the tests "
                "passed (yes, passed, OK, or the runner's own line) and report no failure or error."
            )
        elif result != "pass" and not reason:
            found.append(f"verify.md: {req_id} is '{result}' with no reason.")
    return found


def ran_and_passed(cell):
    """Say whether a 'Ran and passed' cell says the tests passed: by counts and status words, never by a path's text."""
    text = " ".join(word for word in cell.strip().lower().split() if not re.search(r"[/\\]|\w\.\w|::", word))
    counts = [found.group(1) for found in COUNT_BEFORE.finditer(text)] + COUNT_AFTER.findall(text)
    if any(count not in ("0", "no") for count in counts):
        return False
    text = COUNT_AFTER.sub(" ", COUNT_BEFORE.sub(" ", text)).strip()
    if NONE_PASSED.search(text) or WRONG.search(text):
        return False
    ran = TESTS_RUN.search(text)
    return bool(PASSED.search(text)) or bool(ran and int(ran.group(1)) > 0)


def stale(spec_dir, repo, rev="HEAD"):
    """Return why the record is not about the current candidate; nothing when it is. Needs a well-formed header."""
    commit, spec_hash, lock = header(read(os.path.join(spec_dir, "verify.md")) or "")
    found, now = [], head(repo, rev)
    if commit != now:
        found.append(
            f"verify.md verified commit {str(commit)[:12]}, but the branch is now at {now[:12]}. "
            "Verify again with a fresh verifier agent; evidence does not carry over to a later commit."
        )
    if spec_hash != sha256(os.path.join(spec_dir, "spec.md")):
        found.append("spec.md has changed since it was verified. Verify again against the spec as it is now.")
    if lock != lock_hash(spec_dir):
        found.append("tests-lock.json is not the one that was verified. Verify again against the tests as they are now.")
    return found


def not_all_pass(spec_dir, cannot_tell=False):
    """Return why the record may not go on: a fail never may, and to merge every requirement must be a pass."""
    found = []
    for cells in rows(read(os.path.join(spec_dir, "verify.md")) or ""):
        result = cells[5].lower()
        if result == "fail":
            found.append(f"{cells[0]} is 'fail' in verify.md. Fix it in the build stage and verify again.")
        elif result == "cannot tell" and not cannot_tell:
            found.append(
                f"{cells[0]} is 'cannot tell' in verify.md. The loop may not merge this itself: "
                "leave the pull request open for a person."
            )
    return found


def findings(spec_dir, repo, merge=False, pull_request=False):
    """Return every reason the record does not stand: form, staleness, then the pull request or merge policy."""
    head(repo)
    found = problems(spec_dir, repo)
    if found:
        return found
    found = stale(spec_dir, repo)
    if merge or pull_request:
        found += not_all_pass(spec_dir, cannot_tell=not merge)
    return found


def stamp_line(spec_dir, repo):
    """Return the header line a record for the current candidate must carry."""
    spec_hash = sha256(os.path.join(spec_dir, "spec.md"))
    if spec_hash is None:
        raise CannotCheck(f"{spec_dir} has no spec.md")
    return f"- Commit verified: {head(repo)} · Spec: sha256 {spec_hash} · Tests lock: sha256 {lock_hash(spec_dir)} · {TAIL}"


def clean(text, hidden=()):
    """Return text as one plain line: runner paths replaced by their names, control characters and backticks gone."""
    for name, path in sorted(hidden, key=lambda item: -len(item[1])):
        text = text.replace(path, name) if len(path) > 1 else text
    text = "".join(" " if unicodedata.category(char)[0] == "C" else "'" if char == "`" else char for char in text)
    return " ".join(text.split())


def summary(outcome, detail=""):
    """Return the one-line verdict for a commit status: at most 140 characters, no path."""
    line = f"engineering-loop: {outcome}" + (f" {detail}" if detail else "")
    return line if len(line) <= SUMMARY_LIMIT else line[: SUMMARY_LIMIT - 3].rstrip() + "..."


def ci_spec_folder(args, specs):
    """Return the spec folder the CI arguments name: given directly, or found from the branch and production key."""
    if args.spec_folder:
        parts = args.spec_folder.replace("\\", "/").split("/")
        found = os.path.join(specs, *parts)
        inside = not os.path.isabs(args.spec_folder) and ".." not in parts
        links = any(os.path.islink(os.path.join(specs, *parts[:count])) for count in range(1, len(parts) + 1))
        if inside and not links and os.path.isdir(found) and os.path.realpath(found).startswith(
                os.path.realpath(specs) + os.sep):
            return found
        raise CannotJudge("spec folder not found")
    named = BRANCH_NAME.fullmatch(args.branch)
    if named is None:
        raise CannotJudge("the branch is not loop/NNN-slug")
    key = args.production_key.strip().lower()
    projects = []
    for name in sorted(os.listdir(specs)):
        folder = os.path.join(specs, name)
        if name.startswith(".") or os.path.islink(folder) or not os.path.isdir(folder):
            continue
        claim = claim_of(folder)
        if claim and claim.lower() == key:
            projects.append(folder)
    if len(projects) != 1:
        raise CannotJudge(f"{len(projects)} project folders hold the production key, not one")
    found = os.path.join(projects[0], named.group(1))
    if not os.path.isdir(found) or os.path.islink(found):
        raise CannotJudge("no spec folder is named by the branch")
    return found


def ci_findings(folder, production, commit, merge):
    """Return the findings, prefixed as the local checks prefix them, and whether lock history was unavailable."""
    import loop_gate

    for name in ("spec.md", "verify.md", "tests-lock.json"):
        refuse_unsafe(os.path.join(folder, name))
    found = [f"verified: {item}" for item in problems(folder, production, commit)]
    if not found:
        found = [f"verified: {item}" for item in stale(folder, production, commit)]
        found += [f"verified: {item}" for item in not_all_pass(folder, cannot_tell=not merge)]
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            _, changed = check_tests_locked.lock_differences(production, folder, commit)
        found += [
            f"tests locked: {name} differs from the tests lock at commit {commit[:12]}. Restore it; a locked test "
            "changes only through check_tests_locked.py lock with --reason and --approved-by."
            for name in changed
        ]
        found += loop_gate.rule_lock_kept(folder)
    except (SystemExit, loop_gate.CannotCheck) as error:
        raise CannotJudge("tests-lock.json is not a valid tests lock") from error
    found += loop_gate.rule_no_loop_files(tracked(production, commit))
    kept = os.path.exists(check_tests_locked.lock_path(folder))
    shallow = subprocess.run(["git", "-C", folder, "rev-parse", "--is-shallow-repository"], capture_output=True,
                             text=True, check=False, timeout=NET_TIMEOUT).stdout.strip() == "true"
    return found, kept and (shallow or not check_tests_locked.committed_locks(folder, check_tests_locked.HISTORY))


def ci(args):
    """Judge a pull request from two plain checkouts; print the findings, then one summary line."""
    specs, production = os.path.abspath(args.specs), os.path.abspath(args.production)
    hidden = [(name, path) for name, base in (("specs", specs), ("production", production))
              for path in {base, os.path.realpath(base)}]
    try:
        if bool(args.spec_folder) == bool(args.branch) or (args.branch and not args.production_key):
            raise CannotJudge("give --spec-folder, or --branch with --production-key")
        if not FULL_COMMIT.fullmatch(args.head):
            raise CannotJudge("--head is not a full 40-character commit")
        if not os.path.isdir(specs) or not os.path.isdir(production):
            raise CannotJudge("a checkout was not found")
        commit = args.head.lower()
        try:
            known = head(production, commit)
        except CannotCheck as error:
            raise CannotJudge("the commit is not in the production repo") from error
        if known != commit:
            raise CannotJudge("the commit is not in the production repo")
        found, no_history = ci_findings(ci_spec_folder(args, specs), production, commit, args.merge)
    except CannotJudge as error:
        print(summary("could not judge:", str(error)))
        return 2
    except subprocess.TimeoutExpired:
        print(summary("could not judge:", "git timed out"))
        return 2
    lines = [clean(item, hidden) for item in found]
    for line in lines:
        print(line)
    note = f"; {HISTORY_NOTE}" if no_history else ""
    if no_history:
        print(f"engineering-loop: note: {HISTORY_NOTE}")
    if lines:
        print(summary("not verified:", f"{len(lines)} finding(s){note}; first: {lines[0]}"))
        return 1
    print(summary("verified", f"({HISTORY_NOTE})" if no_history else ""))
    return 0


def redact(text, token):
    """Return text with the token, and the form git sends it in, replaced."""
    for form in ([token, base64.b64encode(f"x-access-token:{token}".encode()).decode()] if token else []):
        text = text.replace(form, "***")
    return text


def say(text, token=""):
    """Print one plain, redacted line that starts with the fixed prefix, so no log line can be a runner command."""
    print(f"engineering-loop: {redact(clean(text), token)}")


def parse_allow(pairs, text):
    """Return {project folder: 'owner/name'} from --allow values and the variable's text; CannotJudge when malformed."""
    found = {}
    for item in [*pairs, *re.split(r"[,\n]", text)]:
        if not item.strip():
            continue
        project, _, repo = (part.strip() for part in item.partition("="))
        if (not project or project.startswith(".") or re.search(r"[/\\\x00-\x1f]", project)
                or not OWNER_NAME.fullmatch(repo) or any(set(part) == {"."} for part in repo.split("/"))):
            raise CannotJudge("an allow-list entry is not project=owner/name")
        if found.setdefault(project, repo).lower() != repo.lower():
            raise CannotJudge(f"{project} is listed for two repositories")
    return found


def git_base():
    """Return where production repos are fetched from: GitHub, or the test stand-in."""
    return (os.environ.get(GIT_BASE) or "https://github.com").rstrip("/")


def git_env(token):
    """Return git's environment; the token goes in git's config environment, never in an argument."""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "", "GIT_CONFIG_COUNT": "0"}
    if token:
        login = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0=f"http.{git_base()}/.extraheader",
                   GIT_CONFIG_VALUE_0=f"Authorization: Basic {login}")
    return env


def run_net(args, token):
    """Run a git command that talks to the remote, with a 120 second limit; CannotJudge when it fails."""
    try:
        result = subprocess.run(["git", *args], capture_output=True, check=False, env=git_env(token),
                                timeout=NET_TIMEOUT)
    except subprocess.TimeoutExpired as error:
        raise CannotJudge("git timed out") from error
    if result.returncode != 0:
        raise CannotJudge(f"git failed: {result.stderr.decode('utf-8', 'replace').strip()[:100]}")
    return result.stdout.decode("utf-8", "surrogateescape")


def fetch_commit(work, repo, commit, token):
    """Fetch the one commit into a new repository at work."""
    os.makedirs(work, exist_ok=True)
    run_net(["init", "-q", work], token)
    run_net(["-C", work, "fetch", "-q", "--depth", "1", "--no-tags", f"{git_base()}/{repo}", commit], token)


def remote_heads(repo, token):
    """Return {loop branch: tip} from the production repo's listing; names are validated, others ignored."""
    out = run_net(["ls-remote", f"{git_base()}/{repo}", "refs/heads/loop/*"], token)
    tips = {}
    for line in out.split("\n"):
        sha, _, ref = line.partition("\t")
        if FULL_COMMIT.fullmatch(sha) and ref.startswith("refs/heads/") and LOOP_REF.fullmatch(ref[11:]):
            tips[ref[len("refs/heads/"):]] = sha.lower()
    return tips


def agrees(specs, project, repo):
    """Raise CannotJudge unless the project folder is real and its .production-key names the allowed repo."""
    folder = os.path.join(specs, project)
    if os.path.islink(folder) or not os.path.isdir(folder):
        raise CannotJudge("there is no such project folder")
    if (claim_of(folder) or "").lower() != f"github.com/{repo}".lower():
        raise CannotJudge(".production-key does not agree with the allow-list")


def judge(specs, production, rel, commit, merge):
    """Run the ci judgement in-process; return (exit code, its last line)."""
    ask = argparse.Namespace(specs=specs, production=production, head=commit, spec_folder=rel, branch=None,
                             production_key=None, merge=merge)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = ci(ask)
    return code, out.getvalue().splitlines()[-1]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse every redirect, so the token never follows one to another host."""

    def redirect_request(self, *args, **kwargs):
        """Return no request: the redirect is an error."""
        return None


def post_status(repo, commit, status, token):
    """Post one commit status to the GitHub API; return None when it was created, else why not."""
    api = (os.environ.get("GITHUB_API_URL") or "https://api.github.com").rstrip("/")
    parts = urllib.parse.urlsplit(api)
    local = parts.scheme == "http" and parts.hostname in LOOPBACK
    if parts.scheme != "https" and not local:
        return "GITHUB_API_URL is not https"
    request = urllib.request.Request(
        f"{api}/repos/{repo}/statuses/{commit}", data=json.dumps(status).encode(), method="POST",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                 "Content-Type": "application/json", "User-Agent": "engineering-loop-verify",
                 "X-GitHub-Api-Version": "2022-11-28"})
    opener = urllib.request.build_opener(NoRedirect, *([urllib.request.ProxyHandler({})] if local else []))
    try:
        with opener.open(request, timeout=30) as answer:
            return None if answer.status == 201 else f"GitHub answered {answer.status}"
    except urllib.error.HTTPError as error:
        return f"GitHub answered {error.code}: {error.read(200).decode('utf-8', 'replace')}"
    except (urllib.error.URLError, OSError, ValueError) as error:
        return f"the post failed: {getattr(error, 'reason', error)}"


def bodies_for(description, state, target):
    """Return the two status bodies, one per context, all with one state and one description."""
    return [{"state": state, "description": description, "context": context, **target} for context, _ in CONTEXTS]


def deliver(ctx, rel, commit, bodies, lenient=False):
    """Post (or print) status bodies on a commit, never twice and never a better state over a worse one this run."""
    failed = 0
    for body in bodies:
        key, rank = (ctx["repo"].lower(), commit, body["context"]), list(STATES.values()).index(body["state"])
        if ctx["done"].get(key, -1) >= rank:
            continue
        if key not in ctx["done"] and len(ctx["done"]) >= MAX_POSTS:
            ctx["cut"].append(key)
            continue
        ctx["done"][key] = rank
        if not ctx["posting"]:
            print(json.dumps({"repo": ctx["repo"], "commit": commit, **body}, sort_keys=True))
            continue
        why = post_status(ctx["repo"], commit, body, ctx["token"])
        say(f"{rel}: {body['context']} {body['state']}" + (f": not posted: {why}" if why else ": posted"),
            ctx["token"])
        failed += bool(why) and not (lenient and why.startswith("GitHub answered 4"))
    return failed


def record_commits(specs, project):
    """Return every commit any version of any [project]/[nnn]-[slug]/verify.md in the specs history named."""
    folder = project.replace("\\", "/")
    log = subprocess.run(["git", "-c", "core.quotepath=off", "--literal-pathspecs", "-C", specs, "log",
                          f"-n{VERSIONS + 1}", "--no-renames", "--raw", "--no-abbrev", "--format=%x01", "--", folder],
                         capture_output=True, check=False, timeout=NET_TIMEOUT)
    if log.returncode != 0:
        raise CannotJudge("the specs history could not be read")
    pattern = re.compile(re.escape(folder) + r"/[^/]+/verify\.md")
    blobs = []
    for line in log.stdout.decode("utf-8", "surrogateescape").split("\n"):
        meta, _, path = line.partition("\t")
        fields = meta.split()
        if line.startswith(":") and len(fields) == 5 and pattern.fullmatch(path) and set(fields[3]) != {"0"}:
            blobs.append(fields[3])
    blobs = list(dict.fromkeys(blobs))
    if len(blobs) > VERSIONS:
        say(f"{project}: more than {VERSIONS} record versions in the history; reading the newest {VERSIONS}")
        blobs = blobs[:VERSIONS]
    found = []
    for start in range(0, len(blobs), BLOB_BATCH):
        chunk = blobs[start:start + BLOB_BATCH]
        out = subprocess.run(["git", "-C", specs, "cat-file", "--batch-check"], input="\n".join(chunk) + "\n",
                             capture_output=True, text=True, check=False, timeout=NET_TIMEOUT).stdout.splitlines()
        small = [sha for sha, line in zip(chunk, out) if line.split()[-1:] and line.split()[-1].isdigit()
                 and int(line.split()[-1]) <= MAX_BYTES]
        if not small:
            continue
        data = subprocess.run(["git", "-C", specs, "cat-file", "--batch"], input="\n".join(small).encode() + b"\n",
                              capture_output=True, check=False, timeout=NET_TIMEOUT).stdout
        at = 0
        while at < len(data):
            end = data.index(b"\n", at)
            parts = data[at:end].split()
            if len(parts) != 3 or not parts[2].isdigit():
                at = end + 1
                continue
            size = int(parts[2])
            named = header(data[end + 1:end + 1 + size].decode("utf-8", "replace"))[0]
            if named and FULL_COMMIT.fullmatch(named):
                found.append(named)
            at = end + 1 + size + 1
    return list(dict.fromkeys(found))


def judge_target(ctx, name, tip):
    """Judge one loop branch tip and post both statuses on it, always; return how many posts failed."""
    rel, number = f"{ctx['project']}/{name}", next(ctx["count"])
    link = os.environ.get("GITHUB_SERVER_URL"), os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_RUN_ID")
    target = {"target_url": f"{link[0]}/{link[1]}/actions/runs/{link[2]}"} if all(link) else {}
    folder = os.path.join(ctx["specs"], rel)
    try:
        if time.monotonic() > ctx["deadline"]:
            bodies = bodies_for(summary("ran out of time"), "error", target)
        elif os.path.islink(folder) or not os.path.isdir(folder):
            bodies = bodies_for(summary("not verified:", "no spec folder for this branch"), "failure", target)
        elif not os.path.lexists(os.path.join(folder, "verify.md")):
            bodies = bodies_for(summary("not verified:", "no verification record"), "failure", target)
        else:
            fetch_commit(os.path.join(ctx["work"], f"p{number}"), ctx["repo"], tip, ctx["token"])
            bodies = []
            for context, merge in CONTEXTS:
                code, line = judge(ctx["specs"], os.path.join(ctx["work"], f"p{number}"), rel, tip, merge)
                bodies.append({"state": STATES[code], "description": line, "context": context, **target})
    except CannotJudge as error:
        say(f"{rel}: could not judge: {error}", ctx["token"])
        bodies = bodies_for(summary("could not judge:", str(error)), "error", target)
    except Exception as error:  # noqa: BLE001 - one target's surprise must not end the run
        say(f"{rel}: could not judge: unexpected {type(error).__name__}", ctx["token"])
        bodies = bodies_for(summary("could not judge:", "an unexpected error"), "error", target)
    return deliver(ctx, rel, tip, bodies), target


def judge_project(ctx, only=None):
    """Post on every loop branch tip of one allowed project; queue its revocations; return how many failed."""
    agrees(ctx["specs"], ctx["project"], ctx["repo"])
    try:
        tips = remote_heads(ctx["repo"], ctx["token"])
    except CannotJudge as error:
        raise CannotJudge(f"{error}; no status posted for this project") from error
    chosen = sorted(((-int(branch[5:].split("-")[0]), branch[5:], tip) for branch, tip in tips.items()
                     if not only or branch[5:] == only))
    if only and not chosen:
        say(f"{ctx['project']}: no loop branch {only} in the production repo")
        return 1
    failed, target = 0, {}
    for _, name, tip in chosen:
        more, target = judge_target(ctx, name, tip)
        failed += more
    if not chosen:
        say(f"{ctx['project']}: no loop branch in the production repo")
    if not only:
        ctx["later"].append((ctx, {tip for _, _, tip in chosen}, target))
    return failed


def revoke(ctx, tips, target):
    """Post failure 'no current record' on every commit an old record named that is not a tip posted on this run."""
    try:
        named = record_commits(ctx["specs"], ctx["project"])
    except (CannotJudge, OSError, subprocess.SubprocessError) as error:
        say(f"{ctx['project']}: old records not revoked: {error}", ctx["token"])
        return 1
    return sum(deliver(ctx, ctx["project"], commit, bodies_for(NO_CURRENT, "failure", target), lenient=True)
               for commit in named if commit not in tips)


def history_rewritten(allow, base):
    """Post error on every loop tip of every allowed project and judge nothing; return 1."""
    for project, repo in sorted(allow.items()):
        ctx = {**base, "project": project, "repo": repo}
        try:
            for branch, tip in remote_heads(repo, base["token"]).items():
                deliver(ctx, f"{project}/{branch[5:]}", tip, bodies_for(REWRITTEN, "error", {}))
        except CannotJudge as error:
            say(f"{project}: could not post: {error}", base["token"])
    return 1


def ci_status(args):
    """Post each allowed project's loop-branch records as two statuses on each branch tip; exit 1 on a failure."""
    specs, work = os.path.abspath(args.specs), os.path.abspath(args.work)
    token = os.environ.get(STATUS_TOKEN, "").strip()
    if args.post and not token:
        say(f"nothing posted: {STATUS_TOKEN} is not set")
        return 1
    if re.search(r"\s", token):
        say(f"nothing posted: {STATUS_TOKEN} is not a token")
        return 1
    try:
        allow = parse_allow(args.allow or [], os.environ.get(ENV_PROJECTS, ""))
    except CannotJudge as error:
        say(f"nothing judged: {error}")
        return 1
    if not allow:
        say(f"nothing judged: no project allow-list; give --allow project=owner/name or set {ENV_PROJECTS}")
        return 1
    only = None
    if args.spec_folder:
        parts = args.spec_folder.replace("\\", "/").split("/")
        if len(parts) != 2 or parts[0] not in allow:
            say("nothing judged: the spec folder is not project/NNN-slug of an allowed project")
            return 1
        allow, only = {parts[0]: allow[parts[0]]}, parts[1]
    base = {"specs": specs, "work": work, "token": token, "posting": args.post or (bool(token) and not args.print),
            "deadline": time.monotonic() + RUN_SECONDS, "count": iter(range(10 ** 6)), "done": {}, "later": [],
            "cut": []}
    if args.history_rewritten:
        say("the specs repo's history was rewritten: nothing is judged, every loop tip gets error")
        history_rewritten(allow, base)
        return 1
    failed = 0
    for project, repo in sorted(allow.items()):
        try:
            failed += judge_project({**base, "project": project, "repo": repo}, only)
        except CannotJudge as error:
            say(f"{project}: refused: {error}", token)
            failed += 1
        except Exception as error:  # noqa: BLE001 - one project's surprise must not end the run
            say(f"{project}: refused: unexpected {type(error).__name__}", token)
            failed += 1
    for ctx, tips, target in base["later"]:
        if time.monotonic() > base["deadline"]:
            say(f"{ctx['project']}: old records not revoked: ran out of time")
            failed += 1
            continue
        failed += revoke(ctx, tips, target)
    if base["cut"]:
        say(f"the run's cap of {MAX_POSTS} status posts was reached; {len(base['cut'])} were not posted")
        failed += 1
    return 1 if failed else 0


def main(argv=None):
    """Run check, stamp, ci or ci-status; exit 0 when the record stands, 1 when it does not, 2 when not checkable."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    chk = commands.add_parser("check", help="is verify.md well formed and about the current commit, spec and tests")
    chk.add_argument("--merge", action="store_true", help="also require every requirement to be a pass")
    chk.add_argument("--pr", action="store_true", help="also refuse a fail; cannot tell may open a pull request")
    stp = commands.add_parser("stamp", help="print the header line verify.md must carry for the current candidate")
    cis = commands.add_parser("ci", help="judge a pull request from a specs checkout and a production clone, in CI")
    cis.add_argument("--specs", required=True, help="a checkout of the specs repo")
    cis.add_argument("--production", required=True, help="a clone of the production repo that has the commit")
    cis.add_argument("--head", required=True, help="the full 40-character commit the pull request points at")
    cis.add_argument("--spec-folder", help="the spec folder, relative to --specs")
    cis.add_argument("--branch", help="instead of --spec-folder: the pull request branch, loop/NNN-slug")
    cis.add_argument("--production-key", help="with --branch: the key a project folder's .production-key holds")
    cis.add_argument("--merge", action="store_true", help="also require every requirement to be a pass")
    cis.set_defaults(run=ci)
    sts = commands.add_parser("ci-status", help="post each loop branch record's verdict as two statuses on its tip")
    sts.add_argument("--specs", required=True, help="a checkout of the specs repo, with its history")
    sts.add_argument("--work", required=True, help="a folder for the fetched branch tips")
    sts.add_argument("--allow", action="append", metavar="PROJECT=OWNER/NAME",
                     help=f"bind a project folder to its production repo (repeatable; also {ENV_PROJECTS})")
    sts.add_argument("--history-rewritten", action="store_true",
                     help="history was force-pushed: post error on every loop tip, judge nothing, exit 1")
    sts.add_argument("--spec-folder", help="judge only this spec folder, project/NNN-slug, by the same rules")
    how = sts.add_mutually_exclusive_group()
    how.add_argument("--post", action="store_true", help=f"post the statuses; needs {STATUS_TOKEN} in the environment")
    how.add_argument("--print", action="store_true", help="print what would be posted, as JSON lines")
    sts.set_defaults(run=ci_status)
    for sub in (chk, stp):
        sub.add_argument("spec_dir", help="the spec folder in the specs repo")
        sub.add_argument("--repo", default=".", help="the production repo (default: current directory)")
    try:
        args = parser.parse_args(argv)
    except SystemExit as refused:
        if refused.code and (sys.argv[1:] if argv is None else list(argv))[:1] == ["ci"]:
            print(summary("could not judge:", "the arguments were not understood"))
        raise
    if args.command in ("ci", "ci-status"):
        return args.run(args)
    try:
        if args.command == "stamp":
            print(stamp_line(args.spec_dir, args.repo))
            return 0
        found = findings(args.spec_dir, args.repo, args.merge, args.pr)
    except CannotCheck as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    if found:
        print(f"verify record: REFUSED ({len(found)} finding(s))")
        for finding in found:
            print(f"- {finding}")
        return 1
    print("verify record: ok" + (" to merge" if args.merge else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
