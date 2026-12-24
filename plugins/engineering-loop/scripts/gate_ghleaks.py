"""The gh commands that send out for good: a public repository, gists, secrets, releases, workflows, a token."""
import re

from gate_base import EXPANSION, GH_VALUE_FLAGS, secret_paths
from gate_ghwords import api_method, api_path
from gate_shell import subcommand

PUBLIC = ("public repository: refused, because what is published cannot be taken back; a person makes a repository "
          "public (keep it private, and say in your report that it is ready to be opened).")
GIST = "gist: refused, because it sends text to an address of its own; a person creates or edits a gist."
SECRET = "repository secret: refused; a person sets or deletes a repository's secrets (name the one needed)."
RELEASE = ("release: refused; a person publishes the release, or writes `create release` under `Allowed without "
           "asking` in the loop's settings.")
WORKFLOW = "workflow: refused, because a workflow may deploy or publish; a person starts one by hand."
TOKEN = "token: refused, because printing it puts it in the session's record; a person reads the token."
SENT = "secret file: {name} holds secrets by its name; a person sends it, if it must be sent at all."

GIST_KINDS = ("create", "new", "edit")
SECRET_KINDS = ("set", "delete", "remove")
RELEASE_MADE = ("create", "new", "edit", "upload")
RELEASE_KINDS = (*RELEASE_MADE, "delete", "delete-asset")
REPO = r"^repos/[^/\s]+/[^/\s]+"
API_SECRET = re.compile(r"^(?:repos/[^/\s]+/[^/\s]+(?:/environments/[^/\s]+)?|orgs/[^/\s]+|user)"
                        r"(?:/(?:actions|dependabot|codespaces))?/secrets(?:[/?]|$)")
API_RELEASE = re.compile(REPO + r"/releases(?!/generate-notes)(?:[/?]|$)")
API_WORKFLOW = re.compile(REPO + r"/(?:actions/workflows/[^/\s]+/)?dispatches(?:[?]|$)")
API_NEW_REPO = re.compile(r"^(?:user|orgs/[^/\s]+)/repos(?:[?]|$)")
API_REPO = re.compile(REPO + r"/?(?:[?]|$)")
SETTING = re.compile(r"^- Allowed without asking:[ \t]*(?!\[)(.+)$", re.MULTILINE)


def allowed(folder):
    """Return what the loop's settings for this repository allow without asking, as lower-case phrases."""
    import loop_paths  # here: the gate imports this module while loop_paths is loading
    try:
        with open(loop_paths.resolve(folder)["settings"], encoding="utf-8") as handle:
            found = SETTING.search(handle.read())
    except (OSError, ValueError, KeyError, loop_paths.NotSet):
        return set()
    return {part.strip().lower() for part in re.split(r"[,;]", found.group(1))} if found else set()


def values(args, long, short=None):
    """Return every value the arguments give an option, joined or separate."""
    found = []
    for index, token in enumerate(args):
        flag, joined, value = token.partition("=")
        if flag in (long, short) and (joined or index + 1 < len(args)):
            found.append(value if joined else args[index + 1])
        elif short and token.startswith(short) and len(token) > 2:
            found.append(token[2:])
    return found


def sent(names):
    """Return the refusal for the first of these file names that holds secrets by its name, else []."""
    found = secret_paths([name for name in names if name])
    return [SENT.format(name=found[0])] if found else []


def command_refusal(word, after, folder):
    """Return the refusal for a gh command (word, then the words after it) that sends something out, else []."""
    at, kind = subcommand(after, GH_VALUE_FLAGS)
    args = after[at + 1:] if kind else []
    if word == "auth":
        shown = kind == "status" and any(re.match(r"^(--show-token|-[a-su-z]*t)", arg) for arg in args)
        return [TOKEN] if kind == "token" or "token" in after or shown else []
    if word == "gist":
        return [GIST] if kind in GIST_KINDS else []
    if word == "secret":
        return [SECRET] if kind in SECRET_KINDS else []
    if word == "workflow":
        return [WORKFLOW] if kind == "run" else []
    if word == "release":
        if kind not in RELEASE_KINDS or kind in RELEASE_MADE and "create release" in allowed(folder):
            return []
        return [RELEASE]
    if word == "repo" and kind in ("create", "new", "edit"):
        public = any(value.lower() == "public" or EXPANSION.search(value) for value in values(args, "--visibility"))
        return [PUBLIC] if public or "--public" in args else []
    if word == "pr" and kind in ("create", "new", "edit"):
        return sent(values(args, "--body-file", "-F"))
    return []


def fields(after):
    """Return (key, value) for every -f, -F, --field and --raw-field of a gh api command."""
    found = []
    for flag, short in (("--field", "-F"), ("--raw-field", "-f")):
        found += [value.partition("=")[::2] for value in values(after, flag, short)]
    return found


def api_files(after):
    """Return the refusal for a gh api command whose field or body is read from a secret-named file, else []."""
    return sent([value[1:] for _, value in fields(after) if value.startswith("@")] + values(after, "--input"))


def api_refusal(after, folder, blob):
    """Return the refusal for a gh api call (the words after "api") that sends something out, else []."""
    given, inputs = fields(after), values(after, "--input")
    if "createRepository" in blob and re.search(r"\bPUBLIC\b", blob):
        return [PUBLIC]
    method = api_method(after) or ("POST" if given or inputs else "GET")
    if method not in ("POST", "PUT", "PATCH", "DELETE"):
        return []
    said = {key: value.lower() for key, value in given}
    for path in map(api_path, after):
        if path.partition("?")[0].split("/")[0] == "gists":
            return [GIST]
        if API_SECRET.match(path):
            return [SECRET]
        if API_WORKFLOW.match(path):
            return [WORKFLOW]
        if API_RELEASE.match(path):
            made = method in ("POST", "PATCH") and "create release" in allowed(folder)
            return [] if made else [RELEASE]
        private = said.get("private") == "true" or said.get("visibility") in ("private", "internal")
        if API_NEW_REPO.match(path) and method == "POST" and not private:
            return [PUBLIC]
        opened = said.get("visibility") == "public" or said.get("private") == "false" or bool(inputs) \
            or any(EXPANSION.search(said.get(key, "")) for key in ("visibility", "private"))
        if API_REPO.match(path) and method == "PATCH" and opened:
            return [PUBLIC]
    return []


def refusal(word, after, folder, blob):
    """Return the refusal for a gh command or gh api call that sends something out for good, else []."""
    return api_refusal(after, folder, blob) if word == "api" else command_refusal(word, after, folder)
