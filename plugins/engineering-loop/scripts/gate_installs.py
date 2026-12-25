"""The packages an install command names, and the refusal for one that nothing names: the plan and the manifests,
or in a lean run the person's words, the manifests and the tool its test or lint command runs."""
import os
import re
import shlex

from gate_base import CannotCheck, EXPANSION, git, loop_branch, read, spec_folder, specs_paths
from gate_gitrepo import nearest_folder
from gate_shell import subcommand

REFUSAL = ("install: {name} is named by neither the plan nor a manifest of this repository, and its install scripts "
           "would run before anyone reads it; name it in backticks in the task's Do line of the plan, or a person "
           "installs it.")

LEAN_REFUSAL = ("install: {name} is named by neither the person's request, a manifest of this repository nor its test "
                "or lint command, and installing it runs a stranger's code before anybody reads it. Do not install "
                "it. No person is needed: a check that needs it is not run, the tool not being on this machine; go on "
                "with the run and name the package in your last message (the person may install it, or ask for it "
                "with `lean_step.py next <name> --wish`).")
CHECKS = ("Unit tests", "Integration tests", "End-to-end tests", "Lint / format / type check")
FETCHERS = ("npx", "bunx", "uvx", "pipx", "uv", "poetry", "pnpm", "yarn", "npm")  # each runs the tool named after it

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


def lean_spec(folder):
    """Return the spec folder of the lean run whose loop branch is checked out here, or ""."""
    import gate_rules_lean  # here: it loads the lean run's modules, needed only on such a branch
    name = loop_branch(folder)
    spec = spec_folder(specs_paths(folder), name) if name else None
    return spec if gate_rules_lean.lean_run(spec) else ""


def tools_run(command):
    """Return the programs a test or lint command runs: each part's first word, and what a runner or -m names."""
    found = set()
    for part in re.split(r"&&|\|\||[;|]", command.strip("` ")):
        try:
            tokens = shlex.split(part)
        except ValueError:
            continue
        words = [token for token in tokens if not re.match(r"\w+=", token)]
        if not words:
            continue
        program = os.path.basename(words[0])
        found.add(program)
        if "-m" in words[1:-1]:
            found.add(words[words.index("-m") + 1])
        elif program in FETCHERS:
            rest = [word for word in words[1:] if word not in ("run", "exec", "dlx", "tool") and word[:1] != "-"]
            found.update(rest[:1])
    return found


def lean_named(spec, folder):
    """Return the words of the person's request, and the tools the settings' test and lint commands run."""
    import check_settings
    import lean_asked
    import lean_record
    points = lean_record.points_path(spec)
    said = lean_asked.request_words(os.path.dirname(points), read(points) or "")
    path = specs_paths(folder).get("settings") or ""
    text = (read(path) or "") if path else ""
    tools = set().union(*(tools_run(check_settings.line_of(text, label) or "") for label in CHECKS))
    return said, tools


def lean_refusal(spec, top, folder, names):
    """Return the refusal for the first package a lean run may not install, else []."""
    import check_new_dependencies
    left = check_new_dependencies.unnamed(top, "", names)
    if not left:
        return []
    said, tools = lean_named(spec, folder)

    def plain(text):
        return re.sub(r"[-_.]+", "-", text.lower())

    def held(name):
        return name in tools or re.search(rf"(?<![\w@/-]){re.escape(plain(name))}(?![\w/]|-\w)", plain(said))

    return [LEAN_REFUSAL.format(name=name) for name in [one for one in left if not held(one)][:1]]


def refusal(names, folder):
    """Return the refusal for the first of these packages that nothing names, else []."""
    import check_new_dependencies  # here: its readers are not needed until something is installed by name
    folder = nearest_folder(folder, ".")  # a folder the same line creates is judged as the one it is made in
    top = (git(folder, "rev-parse", "--show-toplevel", check=False) or "").strip() or folder
    try:
        plan = plan_text(folder)
    except (CannotCheck, OSError, ValueError):
        plan = ""
    if not plan:  # a lean run has no plan; off both, there is nothing to name a package in: installs are not judged
        spec = lean_spec(folder)
        return lean_refusal(spec, top, folder, names) if spec else []
    return [REFUSAL.format(name=name) for name in check_new_dependencies.unnamed(top, plan, names)[:1]]
