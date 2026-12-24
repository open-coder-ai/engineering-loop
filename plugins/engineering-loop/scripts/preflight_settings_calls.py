"""Reading for preflight_settings: front matter, the committed files a setting can run, the calls not followed."""
import posixpath
import re


PROJECT = re.compile(r"\$\{?CLAUDE_PROJECT_DIR\}?|%CLAUDE_PROJECT_DIR%")
BREAKS = re.compile(r"[\s;&|<>()=,:`{}]+")
STATEMENTS = re.compile(r"[;&|\n()`]+")
SCRIPT = re.compile(r"\.(sh|bash|zsh|py|js|mjs|cjs|ts|rb|pl|php|ps1|bat|cmd)$", re.IGNORECASE)
SYSTEM = ("/bin/", "/usr/", "/dev/", "/opt/homebrew/bin/")  # programs of the machine, not of the repository


def front_matter(data):
    """Return {top-level key: value text} of a Markdown file's front matter, read by line (no YAML library)."""
    lines = data.decode("utf-8-sig", "replace").splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    block = []
    for line in lines[1:]:
        if line.strip() == "---":
            break
        if line.strip() and not line.lstrip().startswith("#"):
            block.append(line)
    indent = min((len(line) - len(line.lstrip()) for line in block), default=0)
    if block and block[0].lstrip().startswith("{"):
        return {"hooks": " ".join(block)}  # a flow mapping is not read by line: shown whole, and asked about
    found = {}
    for line in block:
        key = re.match(r"""["']?([A-Za-z_-]+)["']?\s*:(.*)""", line[indent:])
        if key:
            found[key.group(1)] = key.group(2).strip().strip("\"'")
    return found


def joined(value, skip):
    """Return every string a settings value holds, a command and its arguments as one; `skip` names keys not read."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [text for part in value for text in joined(part, skip)]
    if not isinstance(value, dict):
        return []
    rest = {key: part for key, part in value.items() if key not in skip}
    if isinstance(rest.get("command"), str) and isinstance(rest.get("args"), list):
        rest["command"] = " ".join([rest["command"], *(str(word) for word in rest.pop("args"))])
    return [text for part in rest.values() for text in joined(part, skip)]


def unfollowable(word, first):
    """Say whether a word that names no committed file still names something that is run: a variable or a glob in a
    path or as the program, a script outside the repository or not committed, a program by an outside path."""
    if "://" in word or word.startswith(SYSTEM):
        return False
    script = bool(SCRIPT.search(word))
    if any(sign in word for sign in "$*?["):
        return "/" in word or script or (first and word.startswith("$"))
    outside = word.startswith(("/", "~", "../"))
    return script or (first and outside)


def calls(text, tracked, bases):
    """Return (committed files one text names, words naming something run that cannot be followed).

    Paths are tried from each base folder and from every folder the text moves to with `cd`. Best-effort: the text is
    split into words, not parsed as a shell would."""
    plain = PROJECT.sub(".", text.replace("\\\n", " ")).replace('"', "").replace("'", "")
    folders = {name.rsplit("/", count)[0] for name in tracked for count in range(1, name.count("/") + 1)}
    found = [name for name in tracked if " " in name and name in plain]
    unknown, bases = [], list(bases)
    for statement in STATEMENTS.split(plain):
        words = [word for word in BREAKS.split(statement.replace("${", "$").replace("}", "")) if word]
        if words[:1] == ["cd"] and len(words) > 1:
            bases.append(posixpath.normpath(posixpath.join(bases[-1], words[1])))
            continue
        for index, word in enumerate(words):
            paths = [posixpath.normpath(posixpath.join(base, word)) for base in bases]
            named = [path for path in paths if path in tracked]
            found += named
            if named or word.startswith("-"):
                continue
            folder = "/" in word and any(path in folders for path in paths)
            if folder or unfollowable(word, index == 0):
                unknown.append(word)
    return found, unknown


def beside(path, tracked):
    """Return the committed files under the .claude folder of this file that are not Markdown; [] outside one."""
    parts = path.split("/")
    folded = [part.casefold() for part in parts]
    if ".claude" not in folded:
        return []
    prefix = "/".join(parts[:folded.index(".claude") + 1]) + "/"
    return [name for name in tracked if name.startswith(prefix) and not name.casefold().endswith(".md")]
