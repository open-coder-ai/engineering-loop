"""The packages an install command names, and the refusal for one that neither the plan nor a manifest names."""
import os
import re

from gate_base import CannotCheck, EXPANSION, git, loop_branch, read, spec_folder, specs_paths
from gate_gitrepo import nearest_folder
from gate_shell import subcommand

REFUSAL = ("install: {name} is named by neither the plan nor a manifest of this repository, and its install scripts "
           "would run before anyone reads it; name it in backticks in the task's Do line of the plan, or a person "
           "installs it.")

# program: the words that install what follows them
INSTALLS = {
    "npm": (("install",), ("i",), ("add",), ("isntall",)), "pnpm": (("add",), ("install",), ("i",)),
    "yarn": (("add",), ("global", "add")), "bun": (("add",), ("install",), ("i",)), "pip": (("install",),),
    "pipx": (("install",),), "uv": (("add",), ("pip", "install"), ("tool", "install")), "poetry": (("add",),),
    "cargo": (("add",), ("install",)), "go": (("get",), ("install",)), "gem": (("install",),),
    "composer": (("require",),),
}
# the options that take the next word as their value, so that word is no package
TAKES = {
    "npm": "--prefix --registry -w --workspace --loglevel --cache --tag --omit --include --filter -C --dir --cwd",
    "pip": "-r --requirement -c --constraint -i --index-url --extra-index-url -f --find-links -t --target --prefix "
           "--root --python --python-version --platform --implementation --abi --src --cache-dir --proxy --timeout "
           "--retries --log --trusted-host --only-binary --no-binary --upgrade-strategy --report --progress-bar --cert "
           "--group --optional --extra --index --tag --branch --rev --with-requirements",
    "cargo": "--version --features -F --path --branch --tag --rev --registry -p --package --manifest-path --root -j "
             "--jobs --target --profile --rename",
    "gem": "-v --version -i --install-dir -n --source --bindir",
    "go": "-mod -tags -ldflags -o -C",
    "composer": "-d --working-dir",
}
SAME = {"pnpm": "npm", "yarn": "npm", "bun": "npm", "pipx": "pip", "uv": "pip", "poetry": "pip"}
# program: the words after which the next one is downloaded and run at once
RUNS = {"npx": ((),), "bunx": ((),), "uvx": ((),), "npm": (("exec",), ("x",)), "pnpm": (("dlx",),),
        "yarn": (("dlx",),), "uv": (("tool", "run"),), "pipx": (("run",),)}
USES = ("package-lock.json", "pnpm-lock.yaml", "yarn.lock", "uv.lock", "poetry.lock", "package.json", "Makefile")
USED = r"""(?:node_modules/|^name = "|": "(?:[^"\n]*(?:&& |; ))?|^\s*["']?/?)__NAME__(?=["@ :])"""
TOOLS = ("pip", "setuptools", "wheel", "npm")  # upgrading the installer itself
ARCHIVE = (".whl", ".tar.gz", ".tgz", ".zip", ".tar.bz2", ".gem", ".crate")


def command(program, args, table=INSTALLS):
    """Return (the family, the words after the table's words for the program), else (None, [])."""
    if re.fullmatch(r"(python|py)(3(\.\d+)?)?", program):
        if args[:1] != ["-m"] or len(args) < 2:
            return None, []
        program, args = args[1], args[2:]
    program = "pip" if re.fullmatch(r"pip3?(\.\d+)?", program) else program
    if program not in table:
        return None, []
    family = SAME.get(program, program)
    flags = TAKES.get(family, TAKES["npm"]).split()
    for form in table[program]:
        rest, said = list(args), []
        for _ in form:
            at, word = subcommand(rest, flags)
            said.append(word)
            rest = rest[at + 1:] if word else []
        if tuple(said) == form:
            return family, rest
    return None, []


def operands(family, rest):
    """Return the words that name what to install: no option, no option's value (cargo --git's address is one)."""
    flags, found, skip = TAKES[family].split(), [], False
    for token in rest:
        if skip:
            skip = False
        elif token.startswith("-"):
            skip = token in flags
            if token.startswith("--editable="):
                found.append(token.partition("=")[2])
            elif token.startswith("--git="):
                found.append(token.partition("=")[2])
        else:
            found.append(token)
    return found


def package(family, word, folder):
    """Return the package a word names, without its version and extras, or None for a file or folder of this machine."""
    if "://" in word or word.startswith(("git+", "git@", "github:")):
        return word
    path = word.partition("[")[0]
    if word.startswith((".", "/", "~", "file:")) or path.endswith(ARCHIVE) \
            or family != "composer" and "/" in path and os.path.exists(os.path.join(folder, path)):
        return None
    if family == "npm":
        word = word.partition("@npm:")[2] or word
        return word[:1] + word[1:].partition("@")[0]
    if family == "pip":
        return re.split(r"[\[<>=!~; @]", word, maxsplit=1)[0] or word
    return word.partition("@")[0].partition(":")[0]


def fetched(program, args):
    """Return the word a run-once runner (npx, uvx, pipx run ...) would download and run, else None."""
    words = iter(command(program, args, RUNS)[1])
    for token in words:
        flag, _, value = token.partition("=")
        if flag in ("-p", "--package", "--from", "--spec"):
            return value or next(words, None)
        if flag in ("--no-install", "--no", "-c", "--call"):
            return None
        if flag in ("--python", "--with") and not value:
            next(words, None)
        elif not token.startswith("-"):
            return token
    return None


def used(name, folder):
    """Say whether the repository has this tool already: installed here, locked, or called by its scripts."""
    place, pattern = os.path.realpath(folder), re.compile(USED.replace("__NAME__", re.escape(name)), re.MULTILINE)
    while place != os.path.dirname(place):
        if os.path.exists(os.path.join(place, "node_modules", ".bin", name)) \
                or any(pattern.search(read(os.path.join(place, file)) or "") for file in USES):
            return True
        place = os.path.dirname(place)
    return False


def named_packages(program, args, folder):
    """Return the packages a command installs or fetches to run; an unreadable word stands as itself."""
    word = fetched(program, args)
    if word:
        name = package("pip" if program in ("uvx", "uv", "pipx") else "npm", word, folder)
        name = {"tsc": "typescript", "playwright": "@playwright/test"}.get(name, name)  # the package's own name
        return [name] if name and not used(name, folder) else []
    family, rest = command(program, args)
    if not family or "--help" in rest or "--dry-run" in rest:
        return []
    found = []
    for word in operands(family, rest):
        if EXPANSION.search(word) and not word.endswith(ARCHIVE):
            found.append(word)
            continue
        name = package(family, word, folder)
        if name and name not in TOOLS:
            found.append(name)
    return found


def plan_text(folder):
    """Return the plan of the run whose loop branch is checked out here, or "" when there is none."""
    name = loop_branch(folder)
    if not name:
        return ""
    spec = spec_folder(specs_paths(folder), name)
    return (read(os.path.join(spec, "plan.md")) if spec else None) or ""


def refusal(names, folder):
    """Return the refusal for the first of these packages that nothing names, else []."""
    import check_new_dependencies  # here: its readers are not needed until something is installed by name
    folder = nearest_folder(folder, ".")  # a folder the same line creates is judged as the one it is made in
    top = (git(folder, "rev-parse", "--show-toplevel", check=False) or "").strip() or folder
    try:
        plan = plan_text(folder)
    except (CannotCheck, OSError, ValueError):
        plan = ""
    if not plan:  # with no plan for this branch there is nothing to name a package in: installs are not judged
        return []
    return [REFUSAL.format(name=name) for name in check_new_dependencies.unnamed(top, plan, names)[:1]]
