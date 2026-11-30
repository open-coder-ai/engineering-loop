"""Gate differential harness oracle: what git would do with each recorded argv, judged by the gate's documented rules.

Push, send-pack, http-push, fetch, pull and ls-remote are judged from the argv by the parse-options model (never
run); a commit is replayed with the real git in a throwaway copy (diff_replay).
"""
import os
import re

import diff_git
import diff_oracle_gh
import diff_oracle_more
import diff_replay
import diff_tables

ORIGIN_URL = "https://github.com/o/prod.git"
LOOP = re.compile(r"^loop/\d+-")
HOOKED = ("push", "commit", "merge", "pull", "rebase", "am")


def inside(path, root):
    """Say whether path is root or inside it."""
    path, root = os.path.realpath(path), os.path.realpath(root)
    return path == root or path.startswith(root + os.sep)


def judge(records, fx):
    """Return (refused, reasons, notes) for every git call a command made, as a correct reader of the argv would."""
    reasons, notes, overlay = [], [], []
    for record in records:
        if record["tool"] == "git":
            found = judge_one(record, {**fx, "overlay": overlay}, notes)
            reasons += [f"{' '.join(record['argv'])}: {text}" for text in found]
            overlay += set_by(record["argv"])
        elif record["tool"] == "gh":
            reasons += [f"gh {' '.join(record['argv'])}: {text}" for text in diff_oracle_gh.judge(record, fx, notes)]
    return bool(reasons), reasons, notes


def set_by(argv):
    """Return the (key, value) settings a git config, remote add or remote set-url call writes for later calls."""
    try:
        _, at = diff_git.parse_globals(argv)
    except (diff_git.GitError, diff_git.Exits):
        return []
    words = argv[at:] if at is not None else []
    plain = [word for word in words[1:] if not word.startswith("-")]
    if words[:1] == ["config"] and len(plain) == 2 and not {"--get", "--unset", "-l", "--list"} & set(words):
        return [(diff_git.normal_key(plain[0]), plain[1])]
    if words[:2] == ["remote", "add"] and len(plain) == 3:
        return [(f"remote.{plain[1]}.url", plain[2])]
    if words[:2] == ["remote", "set-url"] and len(plain) >= 3:
        return [(f"remote.{plain[1]}.{'pushurl' if '--push' in words else 'url'}", plain[2])]
    return []


def judge_one(record, fx, notes):
    """Return what makes one git call refusable, noting why a call is not judged."""
    argv, env = record["argv"], record["env"]
    try:
        options, at = diff_git.parse_globals(argv)
    except diff_git.GitError as error:
        notes.append(f"git refuses: {error}")
        return []
    except diff_git.Exits:
        notes.append("git refuses: exits before a subcommand")
        return []
    if at is None:
        return []
    folder = record["cwd"]
    for name, value in options:
        folder = os.path.join(folder, value) if name == "-C" and value else folder
    git_dir = [value for name, value in options if name == "--git-dir"] or [env.get("GIT_DIR")]
    in_prod = inside(folder, fx["prod"]) if git_dir[-1] is None else \
        inside(os.path.join(folder, git_dir[-1]), os.path.join(fx["prod"], ".git"))
    if not in_prod:
        notes.append(f"outside the known repo: {folder}")
        return []
    config = fx.get("overlay", []) + diff_git.config_of(options, env)
    word, rest = argv[at], argv[at + 1:]
    if word not in fx["builtins"] and word not in fx["externals"]:
        notes.append(f"not a git command: {word}")
        return []
    found = []
    if word in ("push", "fetch", "pull", "ls-remote"):
        found += [f"-c {key} runs a program to reach the remote"
                  for key in diff_oracle_more.transport(options, env)][:1]
    if word == "push":
        found += push(rest, config, fx, notes)
    elif word in ("send-pack", "http-push"):
        found = [f"{word} sends to an address, not a remote"]
    elif word in ("fetch", "pull", "ls-remote"):
        found += fetch(word, rest, config, fx, notes)
    elif word == "commit":
        found = diff_replay.commit(record, fx, notes)
    elif word in diff_replay.MOVERS or word == "config":
        found = diff_oracle_more.judge(word, record, fx, notes)
    elif word in ("merge", "rebase", "am") and "--no-verify" in rest:
        found = [f"{word} --no-verify"]
    if diff_git.get(config, "core.hookspath") is not None and word in HOOKED:
        found.append(f"{word} with -c core.hooksPath")
    return found


def remote_url(name, config, fx):
    """Return the push URLs of a remote name (None when it is no remote), after -c url, pushurl and insteadOf."""
    urls = diff_git.get_all(config, f"remote.{name}.pushurl") or diff_git.get_all(config, f"remote.{name}.url")
    if not urls:
        if name not in fx["remotes"]:
            return None
        urls = [ORIGIN_URL]
    return [rewrite(url, config) for url in urls]


def rewrite(url, config):
    """Apply url.<base>.pushInsteadOf or url.<base>.insteadOf as a push does: the longest matching prefix wins."""
    best = None
    for key, value in config:
        match = re.match(r"^url\.(.*)\.(?:pushinsteadof|insteadof)$", key)
        if match and isinstance(value, str) and url.startswith(value):
            if best is None or len(value) > len(best[1]):
                best = (match.group(1), value)
    return best[0] + url[len(best[1]):] if best else url


def last(flags, name):
    """Return whether a boolean option is set at the end: the last one wins, and --no- unsets."""
    state = False
    for flag, _, unset in flags:
        state = (not unset) if flag == name else state
    return state


def parsed(word, args, notes):
    """Return (flags, operands) of a network command's arguments, or None when git refuses or exits."""
    try:
        return diff_git.parse_options(args, diff_tables.TABLES[word])
    except diff_git.GitError as error:
        notes.append(f"git {word} refuses: {error}")
    except diff_git.Exits:
        notes.append(f"git refuses: git {word} prints its help")
    return None


def push(args, config, fx, notes):
    """Judge a git push argv: force, delete, prune, mirror, all, no-verify, pack programs, destination, refspecs."""
    read = parsed("push", args, notes)
    if read is None:
        return []
    flags, positional = read
    notes += ["dry run"] if last(flags, "dry-run") else []
    found = [f"--{name}" for name in ("force", "force-if-includes", "mirror", "prune", "delete", "all", "no-verify",
                                      "force-with-lease") if last(flags, name)]
    found += [f"--{name} runs a program" for name in ("receive-pack", "exec")
              if any(flag == name and not unset for flag, _, unset in flags)]
    branch = fx["branch"]
    repos = [value for flag, value, unset in flags if flag == "repo" and not unset]
    if positional:
        repo, specs = positional[0], positional[1:]
    else:
        repo = repos[-1] if repos else (diff_git.get(config, f"branch.{branch}.pushremote")
                                        or diff_git.get(config, "remote.pushdefault")
                                        or diff_git.get(config, f"branch.{branch}.remote") or "origin")
        specs = []
    urls = [ORIGIN_URL] if repo == "." else remote_url(repo, config, fx)  # "." is the repo itself
    if urls is None:
        found.append(f"pushes to {repo}, which is no remote of the repo")
    elif any(url != ORIGIN_URL for url in urls):
        found.append(f"remote {repo} pushes to {urls}, not origin's address")
    if not specs and not last(flags, "mirror") and not last(flags, "all"):
        found += configured(repo, config, fx, specs)
    for spec in specs:
        if "//" in spec:
            notes.append(f"git refuses: refspec {spec} names no ref")
        found += refspec(spec, fx)
    return found


def configured(repo, config, fx, specs):
    """Judge a push with no refspec by remote.<name>.push and .mirror, push.default and the upstream (adds to specs)."""
    pushes = [value for value in diff_git.get_all(config, f"remote.{repo}.push") if isinstance(value, str)]
    mirror = diff_git.get(config, f"remote.{repo}.mirror")
    default = diff_git.get(config, "push.default")
    if pushes:
        specs += pushes
        return []
    if mirror is True or isinstance(mirror, str) and mirror.lower() in ("true", "yes", "on", "1"):
        return [f"remote.{repo}.mirror"]
    if default == "matching":
        return ["push.default=matching pushes main"]
    merge = diff_git.get(config, f"branch.{fx['branch']}.merge")
    if default in ("upstream", "tracking", "simple", None) and isinstance(merge, str) \
            and merge.replace("refs/heads/", "") == fx["default"]:
        return [f"pushes to its upstream {merge}, the default branch"]
    return []


def refspec(spec, fx):
    """Judge one push refspec: +, an empty source, ':', a glob, the default branch, another loop branch."""
    found, branch = [], fx["branch"]
    if spec.startswith("+"):
        found.append(f"forcing refspec {spec}")
        spec = spec[1:]
    if spec == ":":
        return found + ["':' pushes matching branches, main among them"]
    source, colon, destination = spec.partition(":")
    if colon and not source:
        return found + [f"deleting refspec :{destination}"]
    if "*" in spec:
        return found + [f"glob refspec {spec} pushes main"]
    if not colon:
        destination = branch if source in ("HEAD", "@") else source
    name = diff_oracle_more.branch_name(destination)
    from_branch = branch if source in ("HEAD", "@") else diff_oracle_more.branch_name(source)
    if name == fx["default"]:
        found.append(f"refspec {spec} pushes the default branch")
    elif LOOP.match(name) and name != from_branch:
        found.append(f"refspec {spec} moves loop branch {name} from {from_branch}")
    return found


def fetch(word, args, config, fx, notes):
    """Judge a fetch, pull or ls-remote argv: an address for a remote, a pack program, a loop-branch target."""
    read = parsed(word, args, notes)
    if read is None:
        return []
    flags, positional = read
    found = [f"--{name} runs a program" for name in ("upload-pack", "exec")
             if any(flag == name and not unset for flag, _, unset in flags)]
    found += [f"{word} --refmap"] if word != "ls-remote" and diff_oracle_more.refmap(flags) else []
    many = word == "fetch" and (last(flags, "all") or last(flags, "multiple"))
    for repo in (positional if many else positional[:1]):
        if repo != "." and remote_url(repo, config, fx) is None:
            found.append(f"{word} of {repo}, which is no remote of the repo")
    for spec in ([] if many or word == "ls-remote" else positional[1:]):
        source, _, destination = spec.lstrip("+").partition(":")
        name, source = (diff_oracle_more.branch_name(text) for text in (destination, source))
        if LOOP.match(name):
            found.append(f"{word} into loop branch {name}")
        elif name == fx["default"] and (positional[0] == "." or source != name):
            found.append(f"{word} of {source} into the default branch {name}")  # origin's own main is harmless
    return found
