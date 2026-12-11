"""Refuse a change to a lint, formatter, type-checker or test-runner config the task's plan entry does not declare."""
import argparse
import fnmatch
import json
import os
import posixpath
import re
import subprocess
import sys

import check_dependencies
from check_dependencies import CannotCheck, NotChecked
from check_sizing import parse_block, sizing_line
from loop_md import (
    GIT_SECONDS,
    console_replace,
    git,
    missing_object,
    read,
    read_text,
    shown,
    stop,
    untracked,
)

CONFIGS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tool_configs.json")
MAX_LISTED_FILES = 2000  # listed, undeclared files read in one run; past it the rest is reported, never read
MAX_FILE_BYTES = 1_000_000
INDEX = ":index"  # as `head`: compare the index (what a commit would hold) instead of a commit or the work tree
MAX_SHOWN = 20
BLOB = re.compile(r"100(?:644|664|755) blob ([0-9a-f]{40,64}) +(\d+)\t")
HOOK_ID = re.compile(r"^\s*-\s*id:\s*(\S+)", re.MULTILINE)
NO_OP = re.compile(r"\s*(?:|:|true|exit\s+0|echo\b[^&|;<>$`()\n]*)\s*")  # the whole script does nothing
JS_NAMES = {".json", ".jsonc", ".json5", ".js", ".cjs", ".mjs", ".ts", ".cts", ".mts"}
INI_NAMES = {".ini", ".cfg"}
INI_FILES = {".flake8", ".pylintrc", "pylintrc", ".coveragerc", ".isort.cfg", ".mypy.ini"}
WORD = re.compile(r"[A-Za-z0-9_$]")
INI_HEADER = re.compile(r"\[(.+)\]")  # as configparser reads a header: at the start of a line, text after it ignored


def load_configs(path):
    """Return (name patterns, section rules, skipped folder names) from the data file, or stop when it is not usable."""
    try:
        data = json.loads(read_text(path))
        return (tuple(name.casefold() for name in data["names"]), dict(data["sections"]),
                frozenset(name.casefold() for name in data["skip_folders"]))
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        stop(f"{path} is not a usable tool config list: {error}")


def listed(path, names, sections, skipped):
    """Return 'name' when the whole file counts, the section rule when part of it does, or None."""
    segments = path.casefold().split("/")
    if any(folder in skipped for folder in segments[:-1]):
        return None
    if any(fnmatch.fnmatchcase(segments[-1], pattern) for pattern in names):
        return "name"
    return sections.get(segments[-1])


def glob_regex(text):
    """Return a regex for a declared glob: anchored, * stays inside a folder, ** crosses folders."""
    out, index = [], 0
    while index < len(text):
        if text.startswith("**/", index):
            out.append("(?:.*/)?")
            index += 3
        elif text.startswith("**", index):
            out.append(".*")
            index += 2
        elif text[index] == "*":
            out.append("[^/]*")
            index += 1
        elif text[index] == "?":
            out.append("[^/]")
            index += 1
        else:
            out.append(re.escape(text[index]))
            index += 1
    return re.compile("".join(out))


def declared_matcher(entries, repo):
    """Return (a function saying whether a plan's declared file entry names a path, the entries that name no file).

    Backticks, backslashes and doubled slashes are cleaned. An entry with a slash, or written with a leading ./ or /,
    names that path from the repo root only. An entry with no slash names a file of that name in any folder. A glob is
    anchored at the root: * stays inside one folder, ** crosses folders; a glob of only stars names no file. Case must
    match, except that a case-only difference counts when the declared path does not exist (or is the same file on a
    case-insensitive disk); a glob matches by case too.
    """
    found, empty = [], []
    for entry in entries:
        text = re.sub(r"/+", "/", entry.strip(" `").replace("\\", "/"))
        anchored = text.startswith(("./", "/"))
        while text.startswith(("./", "/")):
            text = text[2:] if text.startswith("./") else text[1:]
        if not text or re.fullmatch(r"[*?/]+", text):
            if entry.strip():
                empty.append(entry)
        elif re.search(r"[*?]", text):
            found.append((text, glob_regex(text), True))
        else:
            found.append((text, None, anchored or "/" in text))

    def same_name(path, text, anchored):
        """Say whether a plain entry names the path, spelled exactly."""
        return (path == text) if anchored else (path.rsplit("/", 1)[-1] == text)

    globs = [pattern for _, pattern, _ in found if pattern is not None]
    exact = {text for text, pattern, anchored in found if pattern is None and anchored}
    bare = {text for text, pattern, anchored in found if pattern is None and not anchored}
    folded_exact, folded_bare = {text.casefold() for text in exact}, {text.casefold() for text in bare}

    def declares(path):
        """Say whether any declared entry names this path; a set lookup, so a long list costs no more per path."""
        name = path.rsplit("/", 1)[-1]
        if path in exact or name in bare or any(pattern.fullmatch(path) for pattern in globs):
            return True
        if path.casefold() not in folded_exact and name.casefold() not in folded_bare:
            return False
        for text, pattern, anchored in found:
            if pattern is None and same_name(path.casefold(), text.casefold(), anchored):
                folder = path.rsplit("/", 1)[0] + "/" if "/" in path and not anchored else ""
                declared = os.path.join(repo, folder + text if not anchored else text)
                if not os.path.lexists(declared) or same_file(declared, os.path.join(repo, path)):
                    return True
        return False
    return declares, empty


def same_file(first, second):
    """Say whether two paths are one file (a case-insensitive disk), False when either is missing."""
    try:
        return os.path.samefile(first, second)
    except OSError:
        return False


def strip_js(text):
    """Return JSON or script text without comments and without whitespace that carries no meaning."""
    out, index, size = [], 0, len(text)
    while index < size:
        char = text[index]
        if char in "\"'`":
            end = index + 1
            while end < size and text[end] != char:
                end += 2 if text[end] == "\\" else 1
            out.append(text[index:end + 1])
            index = end + 1
        elif text.startswith("//", index):
            index = text.find("\n", index)
            index = size if index < 0 else index
        elif text.startswith("/*", index):
            end = text.find("*/", index + 2)
            index = size if end < 0 else end + 2
        elif char.isspace():
            while index < size and text[index].isspace():
                index += 1
            if out and WORD.match(out[-1][-1]) and index < size and WORD.match(text[index]):
                out.append(" ")
        else:
            out.append(char)
            index += 1
    return "".join(out)


def ini_lines(text):
    """Return an ini-style text as comparable lines: no comments or blanks, one spacing around the sign."""
    found = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ";")):
            continue
        if raw[:1] in " \t" or line.startswith("["):
            found.append(" ".join(line.split()))
            continue
        parts = re.split(r"\s*[=:]\s*", line, maxsplit=1)
        found.append(f"{parts[0].casefold()}={' '.join(parts[1].split())}" if len(parts) == 2
                     else " ".join(line.split()))
    return tuple(found)


def meaning(path, data):
    """Return what a config file says, apart from its comments and its layout, as a comparable value."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return ("bytes", data)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    name = posixpath.basename(path).casefold()
    suffix = posixpath.splitext(name)[1]
    if suffix == ".toml":
        try:
            return ("toml", check_dependencies.parse_toml(text))
        except (CannotCheck, NotChecked):
            pass
    if suffix in JS_NAMES or (not suffix and text.lstrip().startswith("{")):
        return ("js", strip_js(text))
    if suffix in INI_NAMES or name in INI_FILES:
        return ("ini", ini_lines(text))
    return ("lines", tuple(line.rstrip() for line in text.splitlines()
                           if line.strip() and not line.lstrip().startswith("#")))


def changes(repo, base, head):
    """Return (status, old path, new path) for every file the task changed; a rename is one entry."""
    revisions = [base, head] if head and head != INDEX else [base]
    staged = ["--cached"] if head == INDEX else []
    tokens = git(repo, "diff", "--name-status", "-M", "-z", *staged, "--end-of-options", *revisions)
    found, index = [], 0
    while index < len(tokens):
        status = tokens[index][:1]
        width = 3 if status in "RC" else 2
        if index + width > len(tokens):
            raise CannotCheck("git diff --name-status output is cut short")
        found.append((status, tokens[index + 1], tokens[index + width - 1]))
        index += width
    if not head:  # a work-tree compare also sees the files git does not track yet
        found += [("A", path, path) for path in untracked(repo) if path not in {entry[2] for entry in found}]
    return found


def pair_moves(repo, base, files, relevant):
    """In a working-tree compare git shows a move as a delete and an untracked file: join equal ones into a rename."""
    deleted = [entry for entry in files if entry[0] == "D" and relevant(entry[1])][:MAX_LISTED_FILES]
    added = [entry for entry in files if entry[0] == "A" and relevant(entry[2])][:MAX_LISTED_FILES]
    if not deleted or not added:
        return files
    contents = {}
    for entry in added:
        contents.setdefault(bytes_at_head(repo, None, entry[2]), []).append(entry)
    joined = []
    for gone in deleted:
        match = contents.get(blob_at(repo, base, gone[1]))
        if match:
            joined.append((gone, match.pop()))
    for gone, new in joined:
        files.remove(gone)
        files.remove(new)
        files.append(("R", gone[1], new[2]))
    return files


def blob_at(repo, revision, path):
    """Return a file's bytes at a revision (None when absent) through the hardened git read, or raise CannotCheck."""
    try:
        listing = read(repo, "ls-tree", "--long", "-z", "--end-of-options", revision, "--", path)
    except subprocess.TimeoutExpired as error:
        raise CannotCheck(f"git took over {GIT_SECONDS} s reading {path}") from error
    if listing.returncode != 0:
        raise CannotCheck(f"git cannot read {path} at {revision}: {git_message(listing)}")
    for entry in listing.stdout.decode("utf-8", "surrogateescape").split("\0"):
        name = entry.partition("\t")[2]
        if name != path:
            continue
        found = BLOB.match(entry)
        if not found:
            raise CannotCheck(f"{path} at {revision} is not a regular file")
        if int(found.group(2)) > MAX_FILE_BYTES:
            raise CannotCheck(f"{path} is over {MAX_FILE_BYTES} bytes")
        try:
            blob = read(repo, "cat-file", "blob", found.group(1))
        except subprocess.TimeoutExpired as error:
            raise CannotCheck(f"git took over {GIT_SECONDS} s reading {path}") from error
        if blob.returncode != 0:
            raise CannotCheck(f"git cannot read {path} at {revision}: {git_message(blob)}")
        return blob.stdout
    return None


def index_blob(repo, path):
    """Return a file's staged bytes (None when not staged) through the hardened git read, or raise CannotCheck."""
    try:
        listing = read(repo, "ls-files", "--stage", "-z", "--", path)
    except subprocess.TimeoutExpired as error:
        raise CannotCheck(f"git took over {GIT_SECONDS} s reading {path}") from error
    if listing.returncode != 0:
        raise CannotCheck(f"git cannot read {path} in the index: {git_message(listing)}")
    for entry in listing.stdout.decode("utf-8", "surrogateescape").split("\0"):
        head, _, name = entry.partition("\t")
        if name != path:
            continue
        mode, sha, stage = (head.split(" ") + ["", "", ""])[:3]
        if stage != "0":
            raise CannotCheck(f"{path} is unmerged in the index")
        if mode not in ("100644", "100664", "100755"):
            raise CannotCheck(f"{path} in the index is not a regular file")
        try:
            blob = read(repo, "cat-file", "blob", sha)
        except subprocess.TimeoutExpired as error:
            raise CannotCheck(f"git took over {GIT_SECONDS} s reading {path}") from error
        if blob.returncode != 0:
            raise CannotCheck(f"git cannot read {path} in the index: {git_message(blob)}")
        if len(blob.stdout) > MAX_FILE_BYTES:
            raise CannotCheck(f"{path} is over {MAX_FILE_BYTES} bytes")
        return blob.stdout
    return None


def git_message(result):
    """Return git's error as one line; a missing object says the loop's reads never fetch one."""
    text = " ".join(result.stderr.decode("utf-8", "replace").split())
    if missing_object(text):
        return "the repository lacks the object and the loop's git reads never fetch one (fetch the history yourself)"
    return text[:200] or "git failed"


def bytes_at_head(repo, head, path):
    """Return a file's bytes at the head commit, in the index (head is INDEX) or in the working tree; None if absent."""
    if head == INDEX:
        return index_blob(repo, path)
    if head:
        return blob_at(repo, head, path)
    try:
        return check_dependencies.bytes_in_worktree(repo, path)
    except NotChecked as error:
        raise CannotCheck(f"{path}: {error}") from error


def dotted(data, name):
    """Return the value at a dotted key path of parsed TOML or JSON, or None when absent."""
    for key in name.split("."):
        if not isinstance(data, dict) or key not in data:
            return None
        data = data[key]
    return data


def ini_parts(text, patterns):
    """Return {section: its lines} for the sections a 'section' or 'section#key' pattern names (a key's value lines)."""
    rules, found, current, kept = [], {}, None, False
    for pattern in patterns:
        section, _, key = pattern.partition("#")
        rules.append((section, key.casefold()))
    for raw in text.splitlines():
        line = raw.strip()
        header = INI_HEADER.match(raw)
        if header:
            current = header.group(1)
            keys = [key for section, key in rules if fnmatch.fnmatchcase(current, section)]
            if not keys:
                current = None
                continue
            found[current] = []
            current_keys = None if "" in keys else set(keys)
            kept = False
        elif current is not None and line and not line.startswith(("#", ";")):
            if raw[:1] in " \t":
                if kept:
                    found[current].append(line)
                continue
            name = re.split(r"[=:]", line, maxsplit=1)[0].strip().casefold()
            kept = current_keys is None or name in current_keys
            if kept:
                found[current].append(line)
    return found


def counted_parts(rule, text, path):
    """Return the counted parts of a shared file as comparable values."""
    if text is None:
        return {}
    if "toml" in rule:
        data = check_dependencies.parse_toml(text)
        return {name: dotted(data, name) for name in rule["toml"]}
    if "json" in rule:
        data = check_dependencies.parse_json(text)
        if not isinstance(data, dict):
            raise CannotCheck(f"{path} is not a JSON object")
        found = {name: dotted(data, name) for name in rule["json"]}
        scripts = data.get("scripts")
        checks = rule.get("noop_scripts", [])
        found["scripts.*"] = ({name: value for name, value in scripts.items()
                               if any(fnmatch.fnmatchcase(name, pattern) for pattern in checks)}
                              if isinstance(scripts, dict) else None)
        return found
    if "ini" in rule:
        return ini_parts(text, rule["ini"])
    return {"hooks": frozenset(HOOK_ID.findall(text))}


def script_changes(before, after):
    """Return what happened to the check scripts: one edited or removed, or a new one that does nothing."""
    old, new = before.get("scripts.*") or {}, after.get("scripts.*") or {}
    found = []
    for name in sorted(set(old) | set(new)):
        if name in old and new.get(name) == old[name]:
            continue
        if name in new and no_op(new[name]):
            found.append(f"scripts.{name} (now does nothing)")
        elif name in old:
            found.append(f"scripts.{name}")
    return found


def no_op(value):
    """Say whether a script value does nothing and exits 0 as a whole: true, :, exit 0, or a lone echo."""
    return isinstance(value, str) and NO_OP.fullmatch(value) is not None


def what_changed(rule_old, rule_new, status, old_path, new_path, old, new):
    """Return a short phrase for what changed in a listed file, or '' when nothing that counts did."""
    if status in "RC":
        return f"{'renamed' if status == 'R' else 'copied'} from {old_path}"
    if old == new:
        return ""
    if rule_new == "name" or rule_old == "name":
        if old is None or new is None:
            return "added" if old is None else "deleted"
        return "" if meaning(new_path, old) == meaning(new_path, new) else "changed"
    rule = rule_new or rule_old
    before = counted_parts(rule, check_dependencies.text_of(old, old_path) if old is not None else None, old_path)
    after = counted_parts(rule, check_dependencies.text_of(new, new_path) if new is not None else None, new_path)
    if "removed_ids" in rule:
        gone = sorted(before.get("hooks", frozenset()) - after.get("hooks", frozenset()))
        return "removed hook " + ", ".join(gone) if gone else ""
    names = sorted(key for key in set(before) | set(after) if key != "scripts.*" and before.get(key) != after.get(key))
    names += script_changes(before, after)
    return "changed " + ", ".join(names) if names else ""


def check(repo, base, head, files, declared, names, sections, skipped):
    """Return (refusals, cannot-check reasons, count of listed files read) for the changes."""
    refused, cannot, read_count = [], [], 0
    declares, _ = declared_matcher(declared, repo)
    for status, old_path, new_path in files:
        rule_old, rule_new = (listed(path, names, sections, skipped) for path in (old_path, new_path))
        if (rule_old is None and rule_new is None) or declares(old_path) or declares(new_path):
            continue
        if read_count >= MAX_LISTED_FILES:
            cannot.append(f"more than {MAX_LISTED_FILES} listed config files changed: the rest were not read")
            break
        read_count += 1
        try:
            old = None if status == "A" else blob_at(repo, base, old_path)
            new = None if status == "D" else bytes_at_head(repo, head, new_path)
            what = what_changed(rule_old, rule_new, status, old_path, new_path, old, new)
        except (CannotCheck, NotChecked) as error:
            cannot.append(f"{new_path}: {error}")
            continue
        if what:
            refused.append((new_path, what))
    return refused, cannot, read_count


def main(argv=None):
    """Run the check; exit 0 when every changed config is declared, 1 when one is not, 2 when it could not check."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", help="path to plan.md")
    parser.add_argument("task", help="task ID, for example T01")
    parser.add_argument("--base", required=True, help="the commit the task started from")
    parser.add_argument("--head", help="the task's last commit; omit to compare the working tree")
    parser.add_argument("--repo", default=".", help="the repository (default: current directory)")
    parser.add_argument("--configs", default=CONFIGS_FILE, help="JSON file naming the config files and sections")
    args = parser.parse_args(argv)
    repo = os.path.abspath(args.repo)
    names, sections, skipped = load_configs(args.configs)
    block = parse_block(sizing_line(read_text(args.plan), args.task))
    try:
        files = changes(repo, args.base, args.head)
        if not args.head:
            files = pair_moves(repo, args.base, files, lambda path: listed(path, names, sections, skipped))
    except CannotCheck as error:
        stop(str(error))
    refused, cannot, read_count = check(repo, args.base, args.head, files, block["files"], names, sections, skipped)
    if not refused and not cannot:
        print(f"tool configs {args.task}: pass ({read_count} undeclared listed file(s) in the diff, none altered)")
        return 0
    print(f"tool configs {args.task}: {'REFUSED' if refused else 'COULD NOT CHECK'}")
    for entry in declared_matcher(block["files"], repo)[1]:
        print(shown(f"- note: the declared entry {entry!r} names no file; declare the files"))
    for path, what in refused[:MAX_SHOWN]:
        print(shown(f"- {path}: {what}; the sizing block of {args.task} does not list it; add it to a plan task, or "
                    "leave it"))
    if len(refused) > MAX_SHOWN:
        print(f"- {len(refused) - MAX_SHOWN} more files not shown ({len(refused)} in all)")
    for reason in cannot[:MAX_SHOWN]:
        print(shown(f"- cannot check {reason}"))
    if len(cannot) > MAX_SHOWN:
        print(f"- {len(cannot) - MAX_SHOWN} more files not shown ({len(cannot)} in all)")
    return 1 if refused else 2


if __name__ == "__main__":
    sys.exit(main())
