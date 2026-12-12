"""Match a plan's declared file entries to paths for check_tool_configs.py."""
import os
import re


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
