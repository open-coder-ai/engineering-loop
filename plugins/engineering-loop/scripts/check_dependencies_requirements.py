"""Read the distribution names of requirements files, and where a requirement comes from."""
import re
from urllib.parse import urlsplit

from check_dependencies_names import CannotCheck, note_section


def without_comment(line):
    """Return a requirements-style line without a comment introduced by whitespace then '#'."""
    line = line.strip()
    if line.startswith("#"):
        return ""
    return re.split(r"\s#", line, maxsplit=1)[0].strip()


def logical_lines(text):
    """Return requirement lines with backslash continuations joined."""
    lines, held = [], ""
    for raw in text.splitlines():
        line = raw.strip()
        if line.endswith("\\"):
            held += line[:-1] + " "
            continue
        lines.append(held + line)
        held = ""
    if held:
        lines.append(held)
    return lines


def requirement_name(text):
    """Return the distribution name of one PEP 508-ish requirement, or raise CannotCheck."""
    text = text.strip()
    direct = re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]+\])?\s*@\s*\S+", text)
    if direct:
        return direct.group(1)
    egg = re.search(r"[#&]egg=([A-Za-z0-9][A-Za-z0-9._-]*)", text)
    if "://" in text or text.startswith(("git+", "hg+", "svn+", "bzr+")):
        if egg:
            return egg.group(1)
        raise CannotCheck(f"requirement has no usable package name: {text[:80]}")
    found = re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]+\])?\s*(?=$|[<>=!~;@\s])", text)
    if not found:
        raise CannotCheck(f"requirement is not parseable: {text[:80]}")
    return found.group(1)


def url_identity(url):
    """Return where a URL or VCS reference points, without its version: host and repo for a VCS, host for a file."""
    vcs = re.match(r"(?:git|hg|svn|bzr)\+", url)
    parts = urlsplit(url[vcs.end():] if vcs else url)
    host = parts.netloc.rpartition("@")[2].casefold()
    if not vcs:
        return host or parts.path
    path = re.sub(r"(?:\.git)?/?(?:@[^/]*)?$", "", parts.path)
    return f"{host}{path}"


def direct_requirement(text):
    """Return where a requirement comes from when it is a URL, VCS or direct reference, else None for the index."""
    text = text.strip()
    if not re.search(r"@\s*\S|://|^(?:git|hg|svn|bzr)\+", text):
        return None
    direct = re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]*(?:\[[^\]]+\])?\s*@\s*(\S+)", text)
    return url_identity(direct.group(1) if direct else text.split()[0].split("#")[0])


def table_source(spec):
    """Return where a Cargo or poetry dependency table comes from (git or URL host, path, registry), else None."""
    if isinstance(spec, list):
        return "|".join(sorted({found for found in map(table_source, spec) if found})) or None
    if not isinstance(spec, dict):
        return None
    for key in ("git", "url"):
        if key in spec:
            return url_identity("git+" + str(spec[key]) if key == "git" else str(spec[key]))
    if "path" in spec:
        return "path"
    for key in ("registry", "source"):
        if key in spec:
            return f"{key}:{spec[key]}"
    return None


def local_requirement(line):
    """Return whether a requirement line is a local path rather than a distribution name."""
    return (line in (".", "..") or bool(re.match(r"^\.\.?\[[^\]]+\](?:\s|$)", line))
            or line.startswith(("./", "../", "/", "~/")) or bool(re.match(r"[A-Za-z]:[\\/]", line)))


def unnamed_requirement_shape(line):
    """Return whether a valid requirements shape need not carry an inline distribution name."""
    lower = line.casefold()
    return ("://" in line or line.startswith(("git+", "hg+", "svn+", "bzr+")) or "${" in line
            or bool(re.search(r"\.(?:whl|zip|tar\.gz|tar\.bz2|tar\.xz)(?:[#?].*)?$", lower)))


SOURCE_OPTION = re.compile(
    r"^(?:-[ifc]|--(?:index-url|extra-index-url|find-links|trusted-host|constraint|no-index)(?![A-Za-z-]))")


def parse_requirements(text, notes=None, path="requirements.txt", sources=None):
    """Return the distribution names of a requirements*.txt file."""
    found = set()
    for line in logical_lines(text):
        line = without_comment(line)
        if not line:
            continue
        include = re.match(r"^(?:-r\s*|--requirement(?:\s+|=)).+$", line)
        if include:
            note_section(notes, path, f"included requirements {line}")
            continue
        if SOURCE_OPTION.match(line):
            note_section(notes, path, f"package source option {line[:80]}")
            continue
        editable = re.match(r"^(?:-e\s*|--editable(?:\s+|=))(.+)$", line)
        requirement = editable.group(1).strip() if editable else line
        if local_requirement(requirement):
            note_section(notes, path, f"local requirement {line}")
            continue
        if requirement.startswith("-") and not editable:
            continue
        try:
            found.add(requirement_name(requirement))
            if sources is not None:
                sources[requirement_name(requirement)] = direct_requirement(requirement)
        except CannotCheck:
            if notes is None or not unnamed_requirement_shape(requirement):
                raise
            note_section(notes, path, f"requirement line {line[:80]}")
    return found
