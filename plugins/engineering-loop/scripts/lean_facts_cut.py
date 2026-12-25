"""Take out of a test file what cannot load without the change, so that its other tests can run there."""
import os
import re

import lean_facts_red as red

SCRIPT = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts")
# where a compiler says its errors are, and what opens a declaration at a line's start
PLACES = {".go": re.compile(r"(?m)^(?:vet: )?(?:\./)?([\w./-]+\.go):(\d+):\d+: (.*)$"),
          ".rs": re.compile(r"(?m)^\s*--> ([\w./\\-]+\.rs):(\d+):\d+()$")}
OPENS = {".go": re.compile(r"(?:func|type|var|const|import)\b"),
         ".rs": re.compile(r"(?:pub\b|async\b|unsafe\b|fn|use|mod|struct|enum|impl|trait|const|static|type)\b")}
CLOSES = re.compile(r"[\])};,]+\s*$")
UNUSED = "imported and not used"
NO_EXPORT = re.compile(r"does not provide an export named '(\w+)'")
NO_MODULE = re.compile(r"""(?:Cannot find module|Failed to resolve import) ['"]([^'"]+)['"]""")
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
    for where, line, said in PLACES[kind].findall(err):
        where, at = where.replace("\\", "/"), int(line) - 1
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


def script(source, err):
    """Return a script test file without the names or modules it could not import, or None when it says none."""
    lost, gone = set(NO_EXPORT.findall(err)), NO_MODULE.findall(err)

    def statement(found):
        if any(is_module(found.group(3) or found.group(5), module, os.path.isabs(module)) for module in gone):
            return ""
        if not lost or found.group(1) is None:
            return found.group(0)
        said = found.group(1)
        inside = re.search(r"\{([^}]*)\}", said)
        if inside:
            kept = [one for one in inside.group(1).split(",") if one.split(" as ")[0].strip() not in lost]
            said = said[:inside.start()] + "{" + ",".join(kept) + "}" + said[inside.end():]
        if "default" in lost:
            said = re.sub(r"^\s*\w+\s*,?\s*", "", said)
        return found.group(0).replace(found.group(1), said, 1) if said.strip() else ""

    text = IMPORT.sub(statement, source)
    for module in gone:
        text = re.sub(rf"""\brequire\(\s*(['"]){re.escape(module)}\1\s*\)""", "({})", text)
    return text if text != source else None


def without(file, files, err, wanted, chain):
    """Return (the files' texts to try next, whether the named test itself cannot load), or (None, False).

    `files`: {path: text} of what loads together with the test file; `wanted`: the names a Python file misses."""
    kind = os.path.splitext(file)[1]
    if kind in PLACES:
        return by_place(files, err, kind, chain[0].split("/")[0] if kind == ".go" else chain[-1])
    text = script(files[file], err) if kind in SCRIPT else red.without_imports(files[file], wanted) if (
        kind == ".py" and wanted) else None
    return ({**files, file: text} if text else None), False
