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
    except (ValueError, RecursionError):
        return True


def install_script(change):
    """Report an npm install-time script in a package.json, and a package.json that does not parse (not read)."""
    rules, found = data("install_scripts.json"), []
    for file in change:
        if file.new is None or os.path.basename(file.path) not in rules["manifest_names"]:
            continue
        try:
            scripts = json.loads(file.new.lstrip("﻿")).get("scripts", {})
        except (ValueError, AttributeError, RecursionError):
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
        try:
            for number, words in commands(file.path, split_lines(file.new), rules):
                for runner, args in calls(words, rules):
                    for spec in packages(runner, args):
                        if (runner["command"], spec) not in verdicts:
                            verdicts[runner["command"], spec] = reason(runner, spec, texts, unpinned, rules)
                    why = [verdicts[runner["command"], spec] for spec in packages(runner, args)
                           if verdicts[runner["command"], spec]]
                    if why:
                        rows.setdefault(number, []).extend(why)
        except NotRead:  # never silence: a file that could not be read is said so
            found.append(Finding("supply-chain/unpinned-run-once", file.path, 1,
                                 "the file is nested too deep to read, so its run-once commands were not checked",
                                 rules["level"], "not read"))
            continue
        lines = file.new and split_lines(file.new).split("\n")
        found += [finding("supply-chain/unpinned-run-once", file, number, "; ".join(why), lines[number - 1],
                          rules["level"]) for number, why in sorted(rows.items())]
    return found


def kind_of(path, rules, text=""):
    """Return which reader a path gets (yaml, shell, make, docker, json, ini, devcontainer), or None to skip it."""
    for kind in ("yaml", "shell", "make", "docker", "json", "ini", "devcontainer"):
        if any(fnmatch.fnmatchcase(path, glob) for glob in rules[f"{kind}_paths"]):
            return kind
    return "shell" if shebang_shell(path, text, rules) else None


def shebang_shell(path, text, rules):
    """Say whether a file with no extension starts with a shebang line that names a shell."""
    if "." in os.path.basename(path).lstrip(".") or not text.startswith("#!"):
        return False
    words = text[2:].split("\n", 1)[0].split()
    if words and words[0].rpartition("/")[2] == "env":
        words = [word for word in words[1:] if not word.startswith("-") and not re.match(rules["assignment"], word)]
    return bool(words) and words[0].rpartition("/")[2] in rules["shell_words"]


def commands(path, text, rules):
    """Yield (line number, words) of each command in a file's text, as its reader finds it."""
    kind = kind_of(path, rules, text)
    if kind == "json":
        yield from json_commands(text, rules)
    elif kind == "devcontainer":
        yield from devcontainer_commands(text, rules)
    elif kind:
        lines = {"yaml": yaml_lines, "shell": shell_lines, "make": make_lines, "docker": docker_lines,
                 "ini": ini_lines}[kind]
        yield from shell_commands(lines(text.split("\n"), rules), rules, kind == "shell")


def shell_lines(lines, rules):
    """Yield (number, text) of every line of a shell script."""
    yield from enumerate(lines, 1)


def ini_lines(lines, rules):
    """Yield (number, text) of each command under a commands key of a tox.ini: its value and its indented lines."""
    keyed = False
    for number, line in enumerate(lines, 1):
        stripped = line.strip()
        if not stripped or stripped[0] in "#;":
            continue
        if line[:1] not in (" ", "\t"):
            key, equals, stripped = stripped.partition("=")
            keyed = bool(equals) and key.strip() in rules["ini_command_keys"]
            stripped = stripped.strip()
        if keyed and stripped:
            yield number, re.sub(rules["ini_command_prefix"], "", stripped)
            if not stripped.endswith("\\"):
                yield number, None  # each line is its own command
    yield len(lines), None


def make_lines(lines, rules):
    """Yield (number, text) of each recipe of a Makefile or justfile (an indented line, or after `target: ;`)."""
    oneshell = any(re.match(r"\.ONESHELL\s*:", line) for line in lines)  # one shell for all lines of a recipe
    for number, line in enumerate(lines, 1):
        if line[:1] in ("\t", " ") and line.strip():
            yield number, line.strip().lstrip(rules["make_recipe_marks"])
            if not line.rstrip().endswith("\\") and not oneshell:
                yield number, None  # each recipe line is its own shell
        elif oneshell and not line.strip():
            continue
        elif oneshell and not (";" in line and ":" in line.partition(";")[0]):
            yield number, None  # a line that is no recipe ends the one shell
        elif ";" in line and ":" in line.partition(";")[0] and "=" not in line.partition(";")[0].replace("==", ""):
            yield number, line.partition(";")[2].strip().lstrip(rules["make_recipe_marks"])
            yield number, None


def escape_char(lines):
    """Return the line-continuation character of a Dockerfile: `# escape=` in its first lines, else a backslash."""
    for line in lines:
        found = re.match(r"#\s*([A-Za-z]+)\s*=\s*(\S+)\s*$", line)
        if not found:
            break
        if found.group(1).lower() == "escape" and found.group(2) in ("`", "\\"):
            return found.group(2)
    return "\\"


def docker_lines(lines, rules):
    """Yield (number, text) of each RUN, CMD or ENTRYPOINT instruction: its text, continued lines and heredoc body."""
    going, ending, escape = False, None, escape_char(lines)

    def fold(text):
        """Return the text with a trailing backtick continuation written as the backslash the shell reader joins."""
        return text if escape == "\\" or not text.rstrip().endswith(escape) else text.rstrip()[:-1] + " \\"

    for number, line in enumerate(lines, 1):
        if ending is not None:
            yield number, line
            if line.strip() == ending:
                ending = None
                yield number, None
            continue
        if going:
            yield number, fold(line)
        else:
            words = line.split()
            if not words or words[0].upper() not in rules["docker_instructions"]:
                continue
            first = next((at for at, word in enumerate(words[1:], 1) if not word.startswith("--")), len(words))
            line = exec_form(" ".join(words[first:]))  # RUN --mount=... and the other flags are passed over
            yield number, fold(line)
        ending = heredoc_word(line, line.find("<<"), rules)
        going = line.rstrip().endswith(escape)
        if not going and ending is None:
            yield number, None


def heredoc_word(text, index, rules):
    """Return the end word of a heredoc that starts at index (<<WORD, <<-WORD, << 'WORD'), else None."""
    if index < 0 or not text.startswith("<<", index) or text.startswith("<<<", index):
        return None
    rest = text[index + 2:index + 202].lstrip("-").split()
    word = rest[0].strip("'\"\\") if rest else ""
    return word if re.match(rules["heredoc_word"], word) else None


def exec_form(text):
    """Return a Dockerfile exec-form JSON list as shell words joined by spaces, else the text."""
    if text.lstrip().startswith("["):
        try:
            items = json.loads(text)
        except (ValueError, RecursionError):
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
        item = stripped[:1] == "-" and stripped[1:2] in (" ", "\t")
        body = stripped[1:].lstrip(" \t") if item else stripped
        if depth is not None and (not stripped.strip() or indent > depth or listed and indent == depth and item):
            yield number, unquote(body.strip()) if listed and item else line
            if listed and item:
                yield number, None  # each list item is its own command text
            continue
        if depth is not None:
            depth = None
            yield number, None
        key, colon, value = body.partition(":")
        if not colon or key.strip("\"'") not in rules["yaml_command_keys"] or value[:1] not in ("", " ", "\t"):
            continue
        value = value.strip()
        if not value or value[0] in "|>":
            depth, listed = indent + len(stripped) - len(body), not value
        elif not value.startswith(rules["comment"]):
            yield number, unquote(value)
            yield number, None
    yield len(lines), None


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


class NotRead(Exception):
    """A file's text is nested past the interpreter's limit, so its commands could not be read."""


class Pairs(list):
    """A JSON object kept as its (key, value) pairs, so a repeated key is not lost."""


def json_commands(text, rules):
    """Yield (line number, words) of each command in the json_command_keys values of a package.json."""
    try:
        top = json.loads(text.lstrip("﻿"), object_pairs_hook=Pairs)
    except RecursionError:  # a text nested past the interpreter's limit is not read, and the caller says so
        raise NotRead from None
    except ValueError:
        return
    if not isinstance(top, Pairs):
        return
    place(top, iter(key_offsets(text)))
    breaks = [at for at, char in enumerate(text) if char == "\n"]
    for (name, table), _ in zip(top, top.offsets):
        if name not in rules["json_command_keys"] or not isinstance(table, Pairs):
            continue
        for (_, command), spot in zip(table, table.offsets):
            number = bisect.bisect_left(breaks, spot) + 1 if spot is not None else 1
            for each in command if isinstance(command, list) else [command]:
                if isinstance(each, str):
                    for _, words in shell_commands([(number, each)], rules):
                        yield number, words


def jsonc(text):
    """Return a JSON-with-comments text as JSON of the same length: comments and trailing commas become spaces."""
    out, index, quoted, comma = list(text), 0, False, None
    while index < len(text):
        char = text[index]
        if quoted:
            if char == "\\":
                index += 1  # the escaped character is part of the string
            elif char == '"':
                quoted = False
        elif char == '"':
            quoted, comma = True, None
        elif text.startswith(("//", "/*"), index):
            end = text.find("\n" if text[index + 1] == "/" else "*/", index)
            end = len(text) if end < 0 else end + (0 if text[index + 1] == "/" else 2)
            out[index:end] = [" " if each != "\n" else each for each in text[index:end]]
            index = end - 1
        elif char == ",":
            comma = index
        elif char in "}]" and comma is not None:
            out[comma] = " "
            comma = None
        elif not char.isspace():
            comma = None
        index += 1
    return "".join(out)


def devcontainer_commands(text, rules):
    """Yield (line number, words) of each command in the lifecycle keys of a devcontainer.json (comments allowed)."""
    try:
        text = jsonc(text.lstrip("\ufeff"))
        top = json.loads(text, object_pairs_hook=Pairs)
    except RecursionError:
        raise NotRead from None
    except ValueError:
        return
    if not isinstance(top, Pairs):
        return
    place(top, iter(key_offsets(text)))
    breaks = [at for at, char in enumerate(text) if char == "\n"]
    for (name, value), spot in zip(top, top.offsets):
        if name in rules["devcontainer_command_keys"]:
            named = [(each, where) for (_, each), where in zip(value, value.offsets)] if isinstance(value, Pairs) else []
            for command, where in named or [(value, spot)]:  # a string, a list of words, or an object of those
                if not isinstance(command, (str, list)):
                    continue
                number = bisect.bisect_left(breaks, where) + 1 if where is not None else 1
                if isinstance(command, list):  # the exec form: the words of one command, no shell
                    if command and all(isinstance(word, str) for word in command):
                        yield number, command
                else:
                    for _, words in shell_commands([(number, command)], rules):
                        yield number, words


def key_offsets(text):
    """Yield the offset of every object key of a JSON text, in file order (one pass)."""
    string, index = re.compile(r'"(?:[^"\\]|\\.)*"'), text.find('"')
    while index >= 0:
        found = string.match(text, index)
        if not found:
            return
        after = found.end()
        while after < len(text) and text[after] in " \t\r\n":
            after += 1
        if text[after:after + 1] == ":":
            yield index
        index = text.find('"', found.end())


def place(root, offsets):
    """Give every object its keys' offsets (.offsets), walking in file order: a key, then its value (no recursion)."""
    frames = []

    def enter(node):
        if isinstance(node, Pairs):
            node.offsets = []
            frames.append((node, iter(node)))
        elif isinstance(node, list):
            frames.append((None, iter(node)))

    enter(root)
    while frames:
        owner, items = frames[-1]
        item = next(items, frames)
        if item is frames:
            frames.pop()
            continue
        if owner is not None:
            owner.offsets.append(next(offsets, None))
            item = item[1]
        enter(item)


def shell_commands(lines, rules, exact=False):
    """Yield (line number, words) of each command in numbered lines; a line of None ends a command text."""
    lines = [*lines, (0, None)]
    cuts = [at for at, (_, line) in enumerate(lines) if line is None]
    keyed = {}

    def end_of(at, word, dash):
        """Return the index of the line that ends the heredoc opened at line at, or None when none does."""
        mode = "strip" if not exact else "tabs" if dash else "line"  # a script's end word is exact
        if mode not in keyed:
            keyed[mode] = {}
            for place, (_, line) in enumerate(lines):
                if line is not None:
                    key = line.strip() if mode == "strip" else line.lstrip("\t") if mode == "tabs" else line
                    keyed[mode].setdefault(key, []).append(place)
        spots = keyed[mode].get(word, ())
        found = bisect.bisect_right(spots, at)
        return spots[found] if found < len(spots) and spots[found] < cuts[bisect.bisect_right(cuts, at)] else None

    pending, start, at = "", 0, 0
    while at < len(lines):
        number, line = lines[at]
        at += 1
        if line is None:
            text, pending = pending, ""
            if not text:
                continue
        else:
            if not pending:
                start = number
            if line.rstrip().endswith("\\") and (len(line.rstrip()) - len(line.rstrip().rstrip("\\"))) % 2:
                pending += line.rstrip()[:-1] + "\n"
                continue
            text, pending = pending + line, ""
        found, ending = split_commands(text, rules)
        breaks = [spot for spot, char in enumerate(text) if char == "\n"] if "\n" in text else []
        for offset, words in found:
            yield start + bisect.bisect_left(breaks, offset), words
        if ending and line is not None:  # a heredoc with no end word is not one: its lines were commands after all
            stop = end_of(at - 1, *ending)
            at = at if stop is None else stop + 1


def split_commands(text, rules):
    """Return ([(offset, words)], (end word, dash) of a heredoc or None): a text's commands, split once, left to right."""
    ops = sorted(rules["operators"], key=len, reverse=True)
    starts = {op[0] for op in ops}
    found, words, word, quote, frames, started, at, ending, index = [], [], [], None, [], False, 0, None, 0
    piped = False

    def close():
        nonlocal word, started
        if started or word:
            words.append("".join(word))
        word, started = [], False

    def cut(position):
        nonlocal words, at, ending, piped
        close()
        if words:
            found.append((at, words))
            if piped and reads_shell(words, rules):
                ending = None  # `cat <<EOF | sh`: the body is a script
        words, at, piped = [], position, False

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
        elif quote is None and (text.startswith("$((", index) or text.startswith("((", index) and not (words or word)):
            end = text.find("))", index)
            end = len(text) if end < 0 else end + 2
            begin()
            word.append("$((...))")  # arithmetic: its << and >> are shifts, not redirections
            started, index = True, end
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
        elif text.startswith("<<<", index):
            cut(index + 3)  # a here-string: one word of input, not a heredoc
            index += 3
            continue
        elif char == "<" and heredoc_word(text, index, rules) is not None:
            end_word = heredoc_word(text, index, rules)
            close()
            ending = None if reads_shell(words, rules) else (end_word, text[index + 2:index + 3] == "-")
            index = text.find(end_word, index) + len(end_word)
            index += 1 if text[index:index + 1] in "'\"" else 0
            continue
        else:
            op = char in starts and next((op for op in ops if text.startswith(op, index)), None)
            if op:
                cut(index + len(op))
                piped = op in ("|", "|&") and ending is not None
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


def past_prefixes(words, rules):
    """Return the index of the first word of a command that is not a VAR=value or a prefix word with its options."""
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
    return index


def reads_shell(words, rules):
    """Say whether a command's input is read as a script: no command, a shell, or a container or remote run of one."""
    here = words[:64]  # a shell or container word further in than that is not looked for: it keeps this constant time
    here = here[past_prefixes(here, rules):]
    first = here[0].rpartition("/")[2] if here else ""
    if not first or first in rules["shell_words"]:
        return True
    for host in rules["shell_hosts"]:
        parts = host.split()
        if here[:len(parts)] == parts:
            return any(word.rpartition("/")[2] in rules["shell_words"] for word in here[len(parts):])
    return False


def after_command(here, runner):
    """Return the words after a runner's command (`uv --quiet tool run` too) when the words start it, else None."""
    parts = runner["command"].split()
    if not here or here[0].rpartition("/")[2] != parts[0]:
        return None
    index = 1
    while len(parts) > 1 and index < len(here) and here[index].startswith("-"):
        name = here[index].partition("=")[0]  # a global option of the tool, before its subcommand
        if name not in runner.get("global_options", []) + runner.get("global_value_options", []):
            return None
        index += 2 if name in runner.get("global_value_options", []) and "=" not in here[index] else 1
    if here[index:index + len(parts) - 1] != parts[1:]:
        return None
    return here[index + len(parts) - 1:]


def calls(words, rules, depth=0):
    """Yield (runner, words after it) when a command's words, past assignments and prefix words, start a runner."""
    here = words[past_prefixes(words, rules):]
    if here and here[0].startswith("$(...)") and len(here[0]) > 6:
        here = [here[0][6:], *here[1:]]  # make's $(Q)npx: a variable that expands to nothing or @
    for runner in rules["runners"]:
        args = after_command(here, runner)
        if args is not None:
            yield runner, args
            return
    if not here or depth >= 3:
        return
    name = here[0].rpartition("/")[2]
    if name in rules["shell_words"]:
        script = next((here[at + 1] for at in range(1, len(here) - 1)
                       if here[at].startswith("-") and not here[at].startswith("--") and "c" in here[at]), None)
        for _, inner in split_commands(script, rules)[0] if script else ():
            yield from calls(inner, rules, depth + 1)
        return
    wrapper = next((len(each.split()) for each in rules["wrappers"] if here[:len(each.split())] == each.split()), 0)
    for at in range(wrapper, len(here) if wrapper else 0):
        if any(here[at].rpartition("/")[2] == runner["command"].split()[0] for runner in rules["runners"]):
            yield from calls(here[at:], rules, depth + 1)
            return
        if " " in here[at]:
            for _, inner in split_commands(here[at], rules)[0]:
                yield from calls(inner, rules, depth + 1)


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
        if token.startswith("-") and name not in (runner["package_options"] + runner["extra_options"]
                                                  + runner["value_options"] + runner.get("flag_options", [])):
            if not equals:
                return []  # an option this check does not know may take a value: read no package rather than a wrong one
            index += 1
            continue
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
    except (ValueError, RecursionError):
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
    if name in {runner["command"].split()[0] for runner in rules["runners"]}:
        return ""  # `npm exec -- npx pkg`: the command is another runner, not a package
    if not version and installed(name, [(base, text) for base, text in texts if base in runner["installed_by"]], rules):
        return ""
    return f"{runner['command']} runs {name} " + ("with @latest" if version else "with no version")
