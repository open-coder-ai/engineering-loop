"""Supply-chain checks: unpinned actions and run-once packages, install scripts, a lockfile without its manifest."""
import bisect
import fnmatch
import functools
import json
import os
import re

from guard_checks.base import Finding, data, finding, split_lines


def commented(prefix):
    """Say whether a line's text before a uses: key holds a YAML comment: a # after a space, outside quotes."""
    quote, index = None, 0
    while index < len(prefix):
        char = prefix[index]
        if quote == '"' and char == "\\" or quote == "'" and prefix[index:index + 2] == "''":
            index += 2  # an escape inside the quotes: \" in double quotes, '' in single ones
            continue
        if quote:
            quote = None if char == quote else quote
        elif char in "'\"" and prefix[:index].rstrip()[-1:] in ("", "{", "[", ",", ":", "-"):
            quote = char  # a quote opens a scalar only where one can start, not inside it's
        elif char == "#" and (index == 0 or prefix[index - 1] in " \t"):
            return True
        index += 1
    return False


def unpinned_action(change):
    """Report a uses: ref of a workflow or action file that is not a full commit SHA or an image digest."""
    rules, found = data("actions.json"), []
    uses = re.compile(rules["uses_key"], re.MULTILINE)
    explicit = re.compile(rules["explicit_key"], re.MULTILINE)
    sha, digest = re.compile(rules["sha"]), re.compile(rules["digest"])
    for file in change:
        if file.new is None or not any(fnmatch.fnmatchcase(file.path, glob) for glob in rules["paths"]):
            continue
        text = split_lines(file.new)
        for match in uses.finditer(text):
            value = match.group(1)
            start = text.rfind("\n", 0, match.start(1)) + 1
            if commented(text[start:match.start()]) or value.startswith("./"):
                continue
            docker = value.casefold().startswith("docker://")
            if ":" in value and not docker:
                continue  # a key on the next line, not a ref
            if docker:
                pinned = digest.match(value.partition("@")[2])
            else:
                pinned = "@" in value and sha.match(value.rpartition("@")[2])
            if not pinned:
                number = text.count("\n", 0, match.start(1)) + 1
                found.append(finding("supply-chain/unpinned-action", file, number,
                                     "a uses: ref is not a full commit SHA (an image: not a sha256 digest)",
                                     text.split("\n")[number - 1]))
        for match in explicit.finditer(text):
            number = text.count("\n", 0, match.start()) + 1
            found.append(finding("supply-chain/unpinned-action", file, number,
                                 "an explicit '? uses' key is not read; write 'uses: <ref>' with a full commit SHA",
                                 text.split("\n")[number - 1]))
    return found


def unparsable_manifest(file):
    """Say whether a file is a package.json (by name) whose new text does not parse as a JSON object."""
    if file.new is None or os.path.basename(file.path) not in data("install_scripts.json")["manifest_names"]:
        return False
    try:
        return not isinstance(json.loads(file.new.lstrip("\ufeff")), dict)
    except ValueError:
        return True


def install_script(change):
    """Report an npm install-time script in a package.json, and a package.json that does not parse (not read)."""
    rules, found = data("install_scripts.json"), []
    for file in change:
        if file.new is None or os.path.basename(file.path) not in rules["manifest_names"]:
            continue
        try:
            scripts = json.loads(file.new.lstrip("﻿")).get("scripts", {})
        except (ValueError, AttributeError):
            found.append(Finding("supply-chain/install-script", file.path, 1,
                                 "package.json does not parse as JSON, so its install scripts were not read",
                                 "warning", "unparsable"))
            continue
        for name, level in rules["script_levels"].items():
            if isinstance(scripts, dict) and name in scripts:
                number = next((n for n, line in enumerate(file.new.split("\n"), 1) if f'"{name}"' in line), 1)
                found.append(Finding("supply-chain/install-script", file.path, number,
                                     f"a package.json {name} script runs when the package is installed",
                                     level, f"{name}={scripts[name]}"))
    return found


def lockfile_without_manifest(change):
    """Report a lockfile that changed in a folder where none of its manifests changed (needs the whole change)."""
    pairs = data("lockfiles.json")["pairs"]
    touched = {file.path for file in change if file.kind != "unchanged"}
    found = []
    for file in change:
        manifests = pairs.get(os.path.basename(file.path))
        if not manifests or file.kind in ("deleted", "unchanged"):
            continue
        if file.new is not None and file.new == file.old:
            continue
        folder = os.path.dirname(file.path)
        if not any((f"{folder}/{name}" if folder else name) in touched for name in manifests):
            found.append(finding("supply-chain/lockfile-without-manifest", file, 0,
                                 f"the lockfile changed and none of {', '.join(manifests)} did", file.path))
    return found


def unpinned_run_once(change, installed=()):
    """Report an added command that runs a package once (npx, uvx, pipx run) with no version or @latest."""
    rules, found = data("run_once.json"), []
    texts = [(os.path.basename(file.path), file.new) for file in change if file.new is not None]
    texts += [(os.path.basename(path), text) for path, text in installed]
    unpinned, verdicts = re.compile(rules["unpinned_version"], re.IGNORECASE), {}
    for file in change:
        if file.new is None:
            continue
        rows = {}
        for number, words in commands(file.path, split_lines(file.new), rules):
            for runner, args in calls(words, rules):
                for spec in packages(runner, args):
                    if (runner["command"], spec) not in verdicts:
                        verdicts[runner["command"], spec] = reason(runner, spec, texts, unpinned, rules)
                why = [verdicts[runner["command"], spec] for spec in packages(runner, args)
                       if verdicts[runner["command"], spec]]
                if why:
                    rows.setdefault(number, []).extend(why)
        lines = file.new and split_lines(file.new).split("\n")
        found += [finding("supply-chain/unpinned-run-once", file, number, "; ".join(why), lines[number - 1],
                          rules["level"]) for number, why in sorted(rows.items())]
    return found


def kind_of(path, rules):
    """Return which reader a path gets (yaml, shell, make, docker, json), or None when the check skips it."""
    for kind in ("yaml", "shell", "make", "docker", "json"):
        if any(fnmatch.fnmatchcase(path, glob) for glob in rules[f"{kind}_paths"]):
            return kind
    return None


def commands(path, text, rules):
    """Yield (line number, words) of each command in a file's text, as its reader finds it."""
    kind = kind_of(path, rules)
    if kind == "json":
        yield from json_commands(text, rules)
    elif kind:
        lines = {"yaml": yaml_lines, "shell": shell_lines, "make": make_lines, "docker": docker_lines}[kind]
        yield from shell_commands(lines(text.split("\n"), rules), rules)


def shell_lines(lines, rules):
    """Yield (number, text) of every line of a shell script."""
    yield from enumerate(lines, 1)


def make_lines(lines, rules):
    """Yield (number, text) of each recipe line (indented) of a Makefile or justfile, its leading marks dropped."""
    for number, line in enumerate(lines, 1):
        if line[:1] in ("\t", " ") and line.strip():
            yield number, line.strip().lstrip(rules["make_recipe_marks"])


def docker_lines(lines, rules):
    """Yield (number, text) of the shell text of each RUN, CMD or ENTRYPOINT instruction and its continued lines."""
    going = False
    for number, line in enumerate(lines, 1):
        if going:
            yield number, line
        else:
            words = line.split()
            if not words or words[0].upper() not in rules["docker_instructions"]:
                continue
            words = words[1:]
            while words and words[0].startswith("--"):
                words.pop(0)  # RUN --mount=... and the other flags
            yield number, exec_form(" ".join(words))
        going = line.rstrip().endswith("\\")


def exec_form(text):
    """Return a Dockerfile exec-form JSON list as shell words joined by spaces, else the text."""
    if text.lstrip().startswith("["):
        try:
            items = json.loads(text)
        except ValueError:
            return text
        if isinstance(items, list) and all(isinstance(item, str) for item in items):
            return " ".join("'" + item.replace("'", "") + "'" for item in items)
    return text


def yaml_lines(lines, rules):
    """Yield (number, text) of the command text under a run: or script: key: an inline value, a block or a list."""
    depth, listed = None, False
    for number, line in enumerate(lines, 1):
        stripped = line.lstrip(" ")
        indent = len(line) - len(stripped)
        item = stripped[:2] == "- "
        if depth is not None and (not stripped.strip() or indent > depth or listed and indent == depth and item):
            yield number, unquote(stripped[2:].strip()) if listed and item else line
            continue
        depth = None
        body = stripped[2:] if item else stripped
        key, colon, value = body.partition(":")
        if not colon or key.strip("\"'") not in rules["yaml_command_keys"] or value[:1] not in ("", " ", "\t"):
            continue
        value = value.strip()
        if not value or value[0] in "|>":
            depth, listed = indent + (2 if item else 0), not value
        elif not value.startswith(rules["comment"]):
            yield number, unquote(value)


def unquote(value):
    """Return a YAML scalar's text: a whole double-quoted one decoded, a whole single-quoted one unescaped."""
    if len(value) > 1 and value[0] == value[-1] == '"':
        try:
            return json.loads(value)
        except ValueError:
            return value
    if len(value) > 1 and value[0] == value[-1] == "'":
        return value[1:-1].replace("''", "'")
    return value


def json_commands(text, rules):
    """Yield (line number, words) of each command in the json_command_keys values of a package.json."""
    try:
        manifest = json.loads(text.lstrip("﻿"))
    except ValueError:
        return
    if not isinstance(manifest, dict):
        return
    for key in rules["json_command_keys"]:
        table = manifest.get(key)
        if not isinstance(table, dict):
            continue
        at = max(text.find(json.dumps(key)), 0)
        number = text.count("\n", 0, at) + 1
        for name, value in table.items():
            spot = text.find(json.dumps(name, ensure_ascii=False), at)  # names come in file order: search on
            if spot >= 0:
                number, at = number + text.count("\n", at, spot), spot
            for command in value if isinstance(value, list) else [value]:
                if isinstance(command, str):
                    for _, words in shell_commands([(number, command)], rules):
                        yield number, words


def shell_commands(lines, rules):
    """Yield (line number, words) of each command in numbered shell lines: continued lines joined, heredocs skipped."""
    pending, start, ending = "", 0, None
    for number, line in lines:
        if ending is not None:
            ending = None if line.strip() == ending else ending
            continue
        if not pending:
            start = number
        if line.rstrip().endswith("\\") and (len(line.rstrip()) - len(line.rstrip().rstrip("\\"))) % 2:
            pending += line.rstrip()[:-1] + "\n"
            continue
        text, pending = pending + line, ""
        found, ending = split_commands(text, rules)
        breaks = [at for at, char in enumerate(text) if char == "\n"] if "\n" in text else []
        for offset, words in found:
            yield start + bisect.bisect_left(breaks, offset), words


def split_commands(text, rules):
    """Return ([(offset, words)], heredoc end word or None): the commands of a text, split once, left to right."""
    ops = sorted(rules["operators"], key=len, reverse=True)
    starts = {op[0] for op in ops}
    found, words, word, quote, frames, started, at, ending, index = [], [], [], None, [], False, 0, None, 0

    def close():
        nonlocal word, started
        if started or word:
            words.append("".join(word))
        word, started = [], False

    def cut(position):
        nonlocal words, at
        close()
        if words:
            found.append((at, words))
        words, at = [], position

    def begin():
        nonlocal at
        if not (words or word or started):
            at = index  # a command's line is the line of its first word

    while index < len(text):
        char = text[index]
        closes = frames and quote is None and (char == ")" and frames[-1][0] == "$(" or char == "`" == frames[-1][0])
        if quote == "'":
            end = text.find("'", index)
            end = len(text) if end < 0 else end
            word.append(text[index:end])  # a single-quoted run has no substitution: take it whole
            index, quote = end + 1, None
            continue
        elif closes:
            cut(index)
            _, quote, word, started, words, at = frames.pop()
            word.append("$(...)")  # the value of a substitution is not known
            started = True
        elif char == "`" or char == "$" and text[index + 1:index + 2] == "(":
            frames.append(("`" if char == "`" else "$(", quote, word, started, words, at))
            words, word, started, quote = [], [], False, None
            index += 1 if char == "`" else 2
            at = index
            continue
        elif quote == '"':
            quote = None if char == '"' else quote
            word.append("" if char == '"' else char)
        elif char in "'\"":
            begin()
            quote, started = char, True
        elif char == rules["comment"] and not (started or word):
            end = text.find("\n", index)
            index = len(text) if end < 0 else end
            continue
        elif text.startswith(rules["heredoc_start"], index) and not text.startswith("<<<", index):
            rest = text[index + 2:index + 202].lstrip("-").split()
            ending = rest[0].strip("'\"") if rest else None
            break
        else:
            op = char in starts and next((op for op in ops if text.startswith(op, index)), None)
            if op:
                cut(index + len(op))
                index += len(op)
                continue
            if char.isspace():
                close()
            else:
                begin()
                word.append(char)
        index += 1
    cut(len(text))
    return found, ending


def calls(words, rules):
    """Yield (runner, words after it) when a command's words, past assignments and prefix words, start a runner."""
    assignment, prefixes, index = re.compile(rules["assignment"]), rules["prefix_words"], 0
    while index < len(words):
        word = words[index]
        if assignment.match(word):
            index += 1
        elif word in prefixes:
            index += 1
            while index < len(words) and words[index].startswith("-"):
                index += 1
            index += prefixes[word]
        else:
            break
    here = words[index:]
    if here and here[0].startswith("$(...)") and len(here[0]) > 6:
        here = [here[0][6:], *here[1:]]  # make's $(Q)npx: a variable that expands to nothing or @
    for runner in rules["runners"]:
        parts = runner["command"].split()
        if here[:1] and here[0].rpartition("/")[2] == parts[0] and here[1:len(parts)] == parts[1:]:
            yield runner, here[len(parts):]


def packages(runner, tokens):
    """Return the package specs a runner's call names, or [] when it runs only what is installed."""
    specs, extra, index = [], [], 0
    while index < len(tokens):
        token = tokens[index]
        name, equals, value = token.partition("=")
        if token == "--":
            specs = specs or tokens[index + 1:index + 2]
            break
        if not token.startswith("-") or token == "-":
            specs = specs or [token]
            break
        if name in runner["local_options"]:
            return []
        if name in runner["package_options"] + runner["extra_options"] + runner["value_options"] and not equals:
            index += 1
            value = tokens[index] if index < len(tokens) else ""
        if name in runner["package_options"]:
            specs.append(value)
        elif name in runner["extra_options"]:
            extra.append(value)
        index += 1
    return specs + extra


def split_spec(spec, ecosystem, rules):
    """Return (name, version) of a package spec; the version is '' when the spec names none."""
    if ecosystem == "npm":
        at = spec.find("@", 1)
        return (spec, "") if at < 0 else (spec[:at], spec[at + 1:])
    found = re.search(rules["versions"][ecosystem]["separator"], spec)
    return (spec, "") if not found else (spec[:found.start()], spec[found.start():].lstrip("=<>~!@ "))


def installed(name, files, rules):
    """Say whether a lockfile or manifest holds the package name, or a package its bin name maps to."""
    names, keys = {name, *rules["bins"].get(name, [])}, tuple(rules["manifest_keys"])
    return any(names & names_in(base, text, tuple(rules["installed_names"].get(base, ())), keys)
               for base, text in files)


@functools.lru_cache(maxsize=64)
def names_in(base, text, patterns, keys):
    """Return the package names a lockfile (by its patterns) or a package.json (by its manifest keys) holds."""
    if patterns:
        return frozenset(found for pattern in patterns for found in re.findall(pattern, text))
    try:
        manifest = json.loads(text.lstrip("\ufeff"))
    except ValueError:
        return frozenset()
    if not isinstance(manifest, dict):
        return frozenset()
    return frozenset(name for key in keys if isinstance(manifest.get(key), dict) for name in manifest[key])


def reason(runner, spec, texts, unpinned, rules):
    """Return why a spec is unpinned, or '' when it is pinned, installed or not a registry name this check reads."""
    if not spec or any(mark in spec for mark in rules["unread_marks"]):
        return ""
    ecosystem = runner["ecosystem"]
    name, version = split_spec(spec, ecosystem, rules)
    if not re.match(rules["versions"][ecosystem]["name"], name, re.IGNORECASE) or not unpinned.match(version):
        return ""
    if not version and installed(name, [(base, text) for base, text in texts if base in runner["installed_by"]], rules):
        return ""
    return f"{runner['command']} runs {name} " + ("with @latest" if version else "with no version")
