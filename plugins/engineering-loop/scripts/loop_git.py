"""Show the status or a diff of one git work tree through fixed read-only git commands, no option of the caller's."""
import argparse
import os
import re
import stat
import subprocess
import sys

import interpreter
import loop_paths
from loop_md import (
    NO_GIT,
    cannot_check_missing,
    console_replace,
    git_failed,
    missing_object,
    no_programs,
    read,
    shown,
    stop,
)

REF = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./@^~+-]*$")
SAFE = ["git", "-c", "core.fsmonitor=false", "-c", f"core.hooksPath={os.devnull}", "-c", "diff.external=", "--no-pager",
        "--no-optional-locks"]
DIFF = ("diff", "--no-ext-diff", "--no-textconv", "--no-color", "--ignore-submodules=dirty", "--submodule=short",
        "--src-prefix=a/", "--dst-prefix=b/")
SNIFF = 8000  # git's own rule for binary content: a NUL byte this far in
MAX_SHOWN_BYTES = 32 * 1024 * 1024
PATHS_AT_ONCE = 20000  # characters of path names on one command line
SOURCE = tuple(f".{end}" for end in re.findall(r"\w+",
    "py pyi js jsx mjs cjs ts tsx mts cts java kt kts scala groovy go rs rb php pl pm lua r jl c h cc cpp cxx hpp m mm "
    "cs fs swift dart ex exs erl clj hs ml sh bash zsh fish ps1 psm1 bat cmd sql vue svelte astro html htm xhtml tf "
    "hcl gradle cmake mk proto graphql yml yaml"))  # a NUL byte does not make one of these a binary file


TRANSPORT_VERBS = ("clone", "fetch", "pull", "push")  # what keeps its transport: they exist to reach a remote


def stripped_env(args=(), env=None):
    """Return env (default os.environ) with no GIT_* name, lazy fetch off, and transports off but for transport verbs.

    In a partial clone a missing object makes git fetch it from the promisor remote, and the repo's own config names
    the command that fetch runs (remote.<name>.uploadpack, an ext:: URL, core.sshCommand), so a read would run it. The
    names are added after the stripping, or a caller's GIT_* strip would drop them. GIT_NO_LAZY_FETCH=1 stops the fetch
    on a git that knows it (upstream 2.45.0 on); an empty GIT_ALLOW_PROTOCOL allows no transport, which older gits
    honour too. A verb that talks to a remote on purpose (the first word of args that is not a leading `-c key=value`
    pair is in TRANSPORT_VERBS) keeps its transport; any other leading option, as `-C` or `--git-dir`, does not.
    """
    env = {name: value for name, value in (os.environ if env is None else env).items() if not name.startswith("GIT_")}
    env["GIT_NO_LAZY_FETCH"] = "1"
    place = 0
    while place + 1 < len(args) and args[place] == "-c":
        place += 2
    if place >= len(args) or args[place] not in TRANSPORT_VERBS:
        env["GIT_ALLOW_PROTOCOL"] = ""
    return env


def git(repo, *args):
    """Run git in a folder with no caller GIT_* variable and a fixed argv; return the finished process or stop.

    Hardened as loop_paths.harden says (in a specs repo, hooks, programs and config kept out and the config checked;
    git pinned to the repo itself), and run without any program the repository's config names (loop_md.filters_off).
    """
    env, args = stripped_env(args), no_programs(args)
    try:
        made = set(loop_paths.SNAPSHOTS)
        argv, env = loop_paths.harden([*SAFE, "-C", repo, *args], None, env, snapshot="lenient", programs=(repo, args))
        end = loop_paths.ender(made)
        try:
            done = subprocess.run(argv, executable=interpreter.started(argv), capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", check=False, env=env,
                                  timeout=loop_paths.GIT_LIMIT)
        except BaseException:
            end(False)
            raise
        end(True)
        return done
    except loop_paths.NotSet as error:
        stop(str(error))
    except subprocess.TimeoutExpired:
        stop("git did not finish in time (a pipe where git reads a file of the repository?)")
    except FileNotFoundError:
        stop(NO_GIT)
    except OSError:
        stop("git is not available")


def work_tree(path):
    """Return the real path of a git work tree's top when the path is exactly that top, else stop."""
    real = os.path.realpath(path)
    top = git(real, "rev-parse", "--show-toplevel") if os.path.isdir(real) else None
    ok = top is not None and top.returncode == 0 and top.stdout.strip()
    found = os.path.realpath(top.stdout.strip()) if ok else ""
    if not found or os.path.normcase(found) != os.path.normcase(real):
        stop(f"{path} is not the top folder of a git work tree")
    return real


def commit(repo, ref):
    """Return the commit a ref names as a full sha, or stop when the ref is not plain or names no commit."""
    if not REF.match(ref) or ".." in ref:
        stop(f"{ref!r} is not a plain commit, branch or tag name")
    result = git(repo, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
    if result.returncode != 0 or not result.stdout.strip():
        stop(f"{ref} names no commit in {repo}")
    return result.stdout.strip()


def options(limit=MAX_SHOWN_BYTES):
    """Return git's -c words: names in other scripts as written, and no file over the limit diffed in memory."""
    return "-c", "core.quotepath=off", "-c", f"core.bigFileThreshold={limit}"


def side(repo, name, mode, sha, limit):
    """Return (size, the bytes up to the size limit) of one side of a change; (None, None) when it has none."""
    if mode == "000000":
        return None, None
    if sha.strip("0"):
        size = read(repo, "cat-file", "-s", sha).stdout.strip()
        if not size.isdigit():
            stop(f"git cannot read {shown(name)}")
        return int(size), read(repo, "cat-file", "blob", sha).stdout if int(size) <= limit else None
    full = os.path.join(repo, name)  # the work tree side: git gives no object name for it
    try:
        found = os.lstat(full)
        if stat.S_ISLNK(found.st_mode):
            data = os.fsencode(os.readlink(full))
            return len(data), data
        if not stat.S_ISREG(found.st_mode) or found.st_size > limit:
            return found.st_size, None
        with open(full, "rb") as handle:
            return found.st_size, handle.read(limit)
    except OSError as error:
        stop(f"cannot read {shown(name)}: {error.strerror}")


def printed_binary(repo, revisions, *flags, limit=MAX_SHOWN_BYTES):
    """Return (the paths of files git prints as binary though they are text, one line naming each other such file)."""
    done = read(repo, *options(limit), *DIFF, *flags, "--raw", "--numstat", "-z", "--no-abbrev", *revisions, "--")
    if done.returncode != 0:
        git_failed("git diff", done.stderr.decode("utf-8", "replace"))
    parts = iter(done.stdout.decode("utf-8", "surrogateescape").split("\0"))
    entries, hidden, named = {}, [], []
    for part in parts:
        if part.startswith(":"):
            old_mode, new_mode, old_sha, new_sha, status = part[1:].split(" ")
            old = next(parts)
            new = next(parts) if status[:1] in "RC" else old
            entries[new] = (old, old_mode, new_mode, old_sha, new_sha)
            continue
        if not part:
            continue
        added, removed, name = part.split("\t", 2)
        if not name:  # a rename: the two names follow
            next(parts)
            name = next(parts)
        if (added, removed) != ("-", "-"):
            continue
        old, old_mode, new_mode, old_sha, new_sha = entries[name]
        sides = [side(repo, old, old_mode, old_sha, limit), side(repo, name, new_mode, new_sha, limit)]
        sizes = " -> ".join("none" if size is None else f"{size} bytes" for size, _ in sides)
        label = name if old == name else f"{old} -> {name}"
        if any(size is not None and size > limit for size, _ in sides):
            named.append(shown(f"file too large to show, read it: {label} ({sizes})"))
        elif not name.lower().endswith(SOURCE) and any(data and b"\0" in data[:SNIFF] for _, data in sides):
            named.append(shown(f"binary file: {label} ({sizes})"))
        else:
            hidden += dict.fromkeys((old, name))
    return hidden, named


def as_text(repo, revisions, paths, *flags):
    """Return the diff of these paths as text, whatever an attribute or a setting says about them."""
    found, batch = [], []
    for place, path in enumerate(paths):
        batch.append(f":(literal){path}")
        if place + 1 < len(paths) and sum(map(len, batch)) < PATHS_AT_ONCE:
            continue
        done = read(repo, *options(), *DIFF, *flags, "--text", *revisions, "--", *batch)
        if done.returncode != 0:
            git_failed("git diff", done.stderr.decode("utf-8", "replace"))
        found.append(done.stdout.decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n"))
        batch = []
    return "".join(found)


def one_line_names(diff):
    """Return a diff with each header line's unseen characters written out: one name, one line."""
    lines, header = diff.split("\n"), False
    for place, line in enumerate(lines):
        if line.startswith("diff --git "):
            header = True
        elif line.startswith("@@"):
            header = False
        if header:
            lines[place] = shown(line.rstrip("\t"))
    return "\n".join(lines)


def extra(repo, revisions):
    """Return what follows git's own diff: hidden text files as text, and each binary file with its size."""
    hidden, named = printed_binary(repo, revisions, "-M")
    parts = []
    if hidden:
        parts += ["Shown as text, though .gitattributes or a setting calls these binary:\n",
                  one_line_names(as_text(repo, revisions, hidden, "-M"))]
    parts += [line + "\n" for line in named]
    return "".join(parts)


def main():
    """Print git status --short, or a diff or its stat between two commits, of one work tree."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status").add_argument("repo")
    for name in ("diff-stat", "diff"):
        each = sub.add_parser(name)
        each.add_argument("repo")
        each.add_argument("base")
        each.add_argument("head", nargs="?", help="omit to compare the work tree")
    args = parser.parse_args()
    repo = work_tree(args.repo)
    if args.command == "status":
        argv = ["status", "--short"]
    else:
        short = ["--stat=200,150"] if args.command == "diff-stat" else []
        revisions = [commit(repo, ref) for ref in (args.base, args.head) if ref is not None]
        argv = [*options(), *DIFF, *short, *revisions, "--"]
    result = git(repo, *argv)
    if result.returncode != 0:
        if missing_object(result.stderr):
            git_failed(f"git {args.command}", result.stderr)  # cannot check, exit 2: one line naming the way out
        cannot_check_missing(repo, [args.command], result.stderr)
    out = result.stdout
    if args.command == "diff" and result.returncode == 0:
        out = one_line_names(out) + extra(repo, revisions)
    sys.stdout.write(out)
    sys.stderr.write(result.stderr)
    return result.returncode


if __name__ == "__main__":
    sys.exit(main())
