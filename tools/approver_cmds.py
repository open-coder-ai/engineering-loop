"""The test approver's rules for one command's words: git, gh, curl, and the commands that write files."""
import os
import re


Problem = tuple  # (rule name, why)
REF_API = re.compile(r"\b(?:delete(?:Ref|Repository)|update(?:Ref|Refs))\b")
FORCE_FIELD = re.compile(r"\bforce\b[\"']?\s*[=:]\s*[\"']?true", re.I)
TEXT_FLAGS = {"--title", "-t", "--body", "-b", "--notes", "--subject", "--description"}
UNKNOWN = re.compile(r"[$`]")
DELETE_METHOD = re.compile(r"^(?:-X|--method|--request)?=?DELETE$", re.I)


def positionals(words, valued=()):
    """Return the words that are not options (an option in `valued` takes the word after it)."""
    found, skip = [], False
    for word in words:
        if skip:
            skip = False
        elif word in valued:
            skip = True
        elif word == "--" or not word.startswith("-") or word == "-":
            found.append(word)
    return found


def short_flags(words):
    """Return the letters of every short-option cluster in the words (`-uf` gives u and f)."""
    return {c for w in words if re.match(r"^-[A-Za-z]+$", w) for c in w[1:]}


def delete_method(words):
    """Return True when the words ask for an HTTP DELETE (-X DELETE, --method=DELETE, -XDELETE)."""
    for index, word in enumerate(words):
        if DELETE_METHOD.match(word) or (word in ("-X", "--method", "--request") and index + 1 < len(words)
                                         and words[index + 1].upper() == "DELETE"):
            return True
        if word.lower().startswith(("--method=", "--request=")) and word.split("=", 1)[1].upper() == "DELETE":
            return True
    return False


def abbrev(word, longs, minimum=3):
    """Return True when a word is a long option of the list, or a prefix of one (git accepts unique prefixes)."""
    head = word.split("=", 1)[0]
    return head.startswith("--") and len(head) >= minimum and any(name.startswith(head) for name in longs)


def api_rules(text):
    """Return a Problem for a request to the GitHub API that moves or deletes a ref, or a repository."""
    found = REF_API.search(text)
    if found:
        return ("delete" if found.group(0).startswith("delete") else "force-push"), f"{found.group(0)} is refused"
    if FORCE_FIELD.search(text):
        return "force-push", "a forced ref update is refused"
    if "git/refs" in text and re.search(r"(?i)(?:-X|--method|--request)[ =]?(?:PATCH|PUT)\b", text):
        return "force-push", "changing a ref through the API is refused"
    return None


def gh_repo_word(word, cfg, create=False):
    """Return a Problem when a gh repository argument is not a listed repository."""
    word = re.sub(r"^(?:https?://)?github\.com/", "", word.strip("/"))
    if "/" in word:
        owner, name = word.split("/", 1)
        ok = cfg.repo_allowed(owner, name.split("/")[0])
    else:
        ok = word.lower() in cfg.names
    return None if ok else ("repo-not-listed", f"{word} is not a repository this test was started with")


def gh_rules(words, cfg):
    """Return a Problem for a gh command line, or None."""
    rest = words[1:]
    skip = False
    for word in rest:  # a word only known at run time can name anything; commit-like text (--title, --body) is data
        if skip:
            skip = False
        elif rest[:1] != ["api"] and word in TEXT_FLAGS:
            skip = True
        elif UNKNOWN.search(word) and not (rest[:1] != ["api"] and word.startswith(("--title=", "--body="))):
            return "unanalyzable", "gh has a word only known at run time ($ or a backtick), so it cannot be judged"
    for index, word in enumerate(rest):  # a file gh would send to GitHub must be inside the test root
        path = (rest[index + 1] if index + 1 < len(rest) else "") if word in ("--body-file", "-F") else (
            word.split("=", 1)[1] if word.startswith("--body-file=") else (
                word.split("=@", 1)[1] if "=@" in word and not word.startswith("-") else ""))
        if path and path != "-" and "=" not in path[:1] and cfg.writable(path):
            return "credentials", f"gh would send {path!r}, which is outside the test root, to GitHub"
    if rest[:1] == ["api"]:
        if "--input" in rest or any(w.startswith("--input=") for w in rest):
            return "unanalyzable", "gh api --input reads a request body from a file, which is not judged"
        if "graphql" in rest and any(w.startswith("@") or "=@" in w for w in rest):
            return "unanalyzable", "a GraphQL query read from a file is not judged"
    if delete_method(rest) and "api" in rest[:1]:
        return "delete", "a gh api DELETE is refused"
    pos = positionals(rest, {"-R", "--repo", "-X", "--method", "-f", "-F", "-H", "--header", "-q", "--jq", "-t",
                             "--template", "--input", "--hostname", "-b", "--body", "-t", "--title"})
    for index, word in enumerate(rest):
        if re.match(r"^-R.", word):  # -Revil/prod and -R=evil/prod
            bad = gh_repo_word(word[2:].lstrip("="), cfg)
            if bad:
                return bad
        elif word in ("-R", "--repo") and index + 1 < len(rest):
            bad = gh_repo_word(rest[index + 1], cfg)
            if bad:
                return bad
        elif word.startswith("--repo="):
            bad = gh_repo_word(word[7:], cfg)
            if bad:
                return bad
    if pos[:2] == ["auth", "status"] and ("t" in short_flags(rest) or any(abbrev(w, ("--show-token",)) for w in rest)):
        return "credentials", "gh auth status with a token flag prints the token"
    if pos[:2] == ["repo", "delete"]:
        return "delete", "deleting a repository is refused"
    if pos[:2] in (["pr", "merge"], ["pr", "close"]) and (
            "d" in short_flags(rest) or any(abbrev(w, ("--delete-branch",), 4) for w in rest)):
        return "delete", "deleting a branch is refused"
    if pos[:1] in (["alias"], ["extension"], ["config"]):
        return "unanalyzable", f"gh {pos[0]} changes what a later gh command does, so it cannot be judged"
    if pos[:1] == ["api"] and "graphql" in pos[1:2] and re.search(r"(?i)\bmutation\b", " ".join(rest)):
        return "unanalyzable", "a GraphQL mutation can name a repository by node id, which is not matched to the list"
    if pos[:1] == ["repo"] and len(pos) > 2:
        return gh_repo_word(pos[2], cfg)
    if pos[:1] == ["api"] and len(pos) > 1:
        endpoint = pos[1].strip("/")
        if ".." in endpoint.split("/"):
            return "repo-not-listed", "an API path with a .. segment cannot be read"
        if re.match(r"^(?:user|orgs/[^/]+)/repos$", endpoint):
            names = [w.split("=", 1)[1] for w in rest if w.startswith("name=")]
            names += [rest[i + 1].split("=", 1)[1] for i, w in enumerate(rest[:-1])
                      if w in ("-f", "-F") and rest[i + 1].startswith("name=")]
            if not names or any(n.lower() not in cfg.names for n in names):
                return "repo-not-listed", "creating a repository is allowed only for the names this test was given"
    return None


def http_rules(words, cfg):
    """Return a Problem for a curl or wget line, or None."""
    if any(UNKNOWN.search(w) for w in words[1:]):
        return "unanalyzable", "curl or wget has a word only known at run time ($ or a backtick)"
    if delete_method(words[1:]):
        return "delete", "an HTTP DELETE is refused"
    if any("graphql" in w for w in words) and any(w.startswith("@") or "=@" in w for w in words[1:]):
        return "unanalyzable", "a GraphQL body read from a file is not judged"
    wget = os.path.basename(words[0]) == "wget"
    for word in words[1:]:  # a config file or command the tool reads cannot be judged
        if (wget and re.match(r"^(?:-e|--execute)", word)) or (not wget and (
                re.match(r"^-K", word) or abbrev(word, ("--config",), 4))):
            return "unanalyzable", "a wget -e command or a curl config file is not judged"
    values = {"-o", "--output", "-D", "--dump-header", "-c", "--cookie-jar", "--trace", "--trace-ascii", "--stderr",
              "--output-dir", "--libcurl", "-P", "--directory-prefix"} if not wget else {
        "-O", "--output-document", "-o", "--output-file", "-a", "--append-output", "-P", "--directory-prefix",
        "--save-cookies", "--save-headers"}
    for index, word in enumerate(words[1:], 1):
        head, equal, value = word.partition("=")
        if head in values:
            value = value if equal else (words[index + 1] if index + 1 < len(words) else "")
        elif re.match(r"^-[a-zA-Z]", word) and word[:2] in values and len(word) > 2 and not word.startswith("--"):
            value = word[2:]
        else:
            continue
        why = cfg.writable(value) if value else None
        if why:
            return "write-outside-root", f"{os.path.basename(words[0])}: {why}"
    return None
