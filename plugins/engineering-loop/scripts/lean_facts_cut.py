"""Take out of a test file what cannot load without the change, so that its other tests can run there."""
import os
import re

import lean_facts_red as red

SCRIPT = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts")
# where a compiler says an error is (a warning says the same of a place), and what opens a declaration
PLACES = {".go": re.compile(r"(?m)^(?:vet: )?(?:\.[/\\])?(?P<file>[\w./\\-]+\.go):(?P<line>\d+):\d+: (?P<said>.*)$"),
          ".rs": re.compile(r"(?m)^error(?:\[\w+\])?: (?P<said>.*)\n"
                            r"\s*--> (?P<file>[\w./\\-]+\.rs):(?P<line>\d+):\d+$")}
OPENS = {".go": re.compile(r"(?:func|type|var|const|import)\b"),
         ".rs": re.compile(r"(?:pub\b|async\b|unsafe\b|fn|use|mod|struct|enum|impl|trait|const|static|type)\b")}
CLOSES = re.compile(r"[\])};,]+\s*$")
UNUSED = "imported and not used"
NO_EXPORT = re.compile(r"""[mM]odule '"?([^'"]+)"?' (?:does not provide an export named|has no exported member"""
                       r"""(?: named)?) '(\w+)'""")
NO_MODULE = re.compile(r"""(?:Cannot find module|Failed to resolve import) ['"]([^'"]+)['"]""")
NO_FILE = re.compile(r"(?:cannot load such file -- |Failed opening required ')([^\s']+)")
LOADS = re.compile(r"\s*(?:require|require_relative|require_once|include|include_once|load)\b")
IMPORT = re.compile(r"""(?m)^[ \t]*import\s+(?:type\s+)?([^'";]*?)\s*\bfrom\s*(['"])([^'"\n]+)\2[ \t]*;?|"""
                    r"""^[ \t]*import\s*(['"])([^'"\n]+)\4[ \t]*;?""")


def span(lines, at, kind):
    """Return (first, last) of the declaration that holds a line, or None."""
    first = next((n for n in range(at, -1, -1) if OPENS[kind].match(lines[n])), None)
    if first is None:
        return None
    last = first
    if lines[first].rstrip().endswith(("{", "(", ",", "[")):
        last = next((n for n in range(first + 1, len(lines)) if CLOSES.match(lines[n])), first)
    while first and kind == ".rs" and lines[first - 1].startswith("#["):
        first -= 1
    return (first, last) if first <= at <= last else None


def by_place(files, err, kind, test):
    """Return ({path: text without the declarations a compiler's errors stand in} or None for no such one, whether
    the named test is one).

    `files`: {path: text}; `test`: the function the point names, which is never taken out."""
    texts, own, cut = {path: text.splitlines() for path, text in files.items()}, False, False
    for found in PLACES[kind].finditer(err):
        where, at, said = found["file"].replace("\\", "/"), int(found["line"]) - 1, found["said"]
        path = next((one for one in texts if f"/{one}".endswith(f"/{where}") or where.endswith("/" + one)), "")
        lines = texts.get(path, [])
        if at >= len(lines) or not lines[at].strip():
            continue
        if UNUSED in said:
            lines[at], cut = "", True
            continue
        held = span(lines, at, kind)
        if held is None:
            continue
        text = "\n".join(lines[held[0]:held[1] + 1])
        if re.search(rf"(?m)^(?:pub\s+|async\s+)*(?:func|fn)\s+{re.escape(test)}\b", text):
            own = True
        elif not re.search(rf"\b(?:func|fn)\s+{re.escape(test)}\b", text):
            lines[held[0]:held[1] + 1], cut = uses(lines[held[0]:held[1] + 1], err), True
    return {path: "\n".join(lines) + "\n" for path, lines in texts.items()} if cut else None, own


def uses(lines, err):
    """Return as many lines as were given: empty, or a Rust `use` without the names the compiler did not find."""
    if not lines[0].startswith("use ") or "{" not in lines[0]:
        return [""] * len(lines)
    lost = {name for found in re.findall(r"unresolved imports? ([^\n]*)", err) for name in re.findall(r"(\w+)`", found)}
    text = " ".join(lines)
    kept = re.sub(r"\b(?:%s)\b(?:\s+as\s+\w+)?\s*,?" % "|".join(map(re.escape, lost)), "", text) if lost else ""
    return [kept if kept != text else "", *[""] * (len(lines) - 1)]


def is_module(spelled, module, named):
    """Say whether an import names the module a runner could not find: as it is written, or by its place."""
    if spelled == module:
        return True
    return named and spelled.startswith(".") and red.stem(spelled) == red.stem(module)


def bound(said):
    """Return {name in the module: name in the file} of what stands between `import` and `from`."""
    inside, found = re.search(r"\{([^}]*)\}", said), {}
    outside = said[:inside.start()] + said[inside.end():] if inside else said
    for one in inside.group(1).split(",") if inside else []:
        words = red.WORD.findall(re.sub(r"^\s*type\s", "", one))
        found.update({words[0]: words[-1]} if words else {})
    for one in filter(None, map(str.strip, outside.split(","))):
        found["default" if "*" not in one else "*"] = red.WORD.findall(one)[-1]
    return found


def script(file, source, err):
    """Return a script test file in which the names and modules it could not import are undefined, or None when the
    error says none."""
    lost, gone = NO_EXPORT.findall(err), NO_MODULE.findall(err)
    typed = ": any" if file.endswith((".ts", ".tsx", ".mts", ".cts")) else ""

    def statement(found):
        if found.group(1) is None:
            return "" if any(is_module(found.group(5), one, os.path.isabs(one)) for one in gone) else found.group(0)
        names, whole = bound(found.group(1)), any(
            is_module(found.group(3), one, os.path.isabs(one)) for one in gone)
        kept = {} if whole else {name: here for name, here in names.items() if (found.group(3), name) not in lost}
        if len(kept) == len(names):
            return found.group(0)
        away = "".join(f"const {here}{typed} = undefined; " for name, here in names.items() if name not in kept)
        outer = {"default": "", "*": "* as "}
        said = [outer[name] + here for name, here in kept.items() if name in outer]
        inner = [name if name == here else f"{name} as {here}" for name, here in kept.items() if name not in outer]
        said += ["{" + ", ".join(inner) + "}"] if inner else []
        mark = found.group(2)
        return (f"import {', '.join(said)} from {mark}{found.group(3)}{mark}; " if said else "") + away

    text = IMPORT.sub(statement, source)
    for module in gone:
        text = re.sub(rf"""\brequire\(\s*(['"]){re.escape(module)}\1\s*\)""", "({})", text)
    return text if text != source else None


def loaded(source, err):
    """Return a Ruby or PHP test file without the lines that load a file which is not there, or None for no such."""
    gone = {red.stem(found) for found in NO_FILE.findall(err)}
    lines = source.splitlines(keepends=True)
    kept = [line for line in lines if not (LOADS.match(line) and gone & set(re.findall(r"[\w-]+", line)))]
    return "".join(kept) if len(kept) < len(lines) else None


def without(file, files, err, wanted, chain):
    """Return (the files' texts to try next, whether the named test itself cannot load), or (None, False).

    `files`: {path: text} of what loads together with the test file; `wanted`: the names a Python file misses."""
    kind = os.path.splitext(file)[1]
    if kind in PLACES:
        return by_place(files, err, kind, chain[0].split("/")[0] if kind == ".go" else chain[-1])
    text = script(file, files[file], err) if kind in SCRIPT else loaded(files[file], err) if (
        kind in (".rb", ".php")) else red.without_imports(files[file], wanted) if kind == ".py" and wanted else None
    return ({**files, file: text} if text else None), False
