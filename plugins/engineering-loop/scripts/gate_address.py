"""Name the addresses a git push sends to, as git resolves them under the command's own settings."""
import re

# Keys that change where a push goes: a remote's address, a rewrite of addresses, or the remote a bare push picks.
ADDRESS_KEY = re.compile(r"^(?:remote\..+\.(?:url|pushurl)|url\..+\.(?:insteadof|pushinsteadof)|remote\.pushdefault|"
                         r"branch\..+\.(?:pushremote|remote))$", re.IGNORECASE)
MOVED = ("git push to {address}: the command's own settings ({how}) send the push to an address none of the repo's "
         "remotes has. Push to a remote the repo has, without a setting that moves it.")
SET_EARLIER = ("git push after a git config or git remote in the same command that changes where pushes go "
               "(remote.*.url or pushurl, url.*.insteadOf, a push remote, git remote add, set-url or rename): run "
               "that change on its own, which a person reviews, and push in a command of its own.")
SENT = ("git {word} sends commits to the address it names, never to one of the repo's remotes by name, so the gate "
        "cannot tie it to the repo: use git push to a remote the repo has.")


def addresses(git, folder, names, given):
    """Return the push addresses of remote names under the -c words given; a name that is no remote is itself."""
    found = []
    for name in names:
        listed = git(folder, *given, "remote", "get-url", "--push", "--all", name, check=False) or ""
        found += [line.strip() for line in listed.splitlines() if line.strip()] or [name]
    return list(dict.fromkeys(found))


def picked(git, folder, given, branch):
    """Return the remote a push that names none sends to: the branch's push remote, the push default, its remote."""
    keys = ([f"branch.{branch}.pushRemote"] if branch else []) + ["remote.pushDefault"]
    keys += [f"branch.{branch}.remote"] if branch else []
    for key in keys:
        value = (git(folder, *given, "config", "--get", key, check=False) or "").strip()
        if value:
            return value
    return "origin"


def moved(git, folder, names, options, branch):
    """Return the refusals for a push whose -c settings send it to an address none of the repo's remotes has."""
    pairs = [(flag, value) for flag, value in options if flag == "-c"]
    keys = [value.partition("=")[0] for _, value in pairs if ADDRESS_KEY.match(value.partition("=")[0])]
    if not keys:
        return []
    given = [word for _, value in pairs for word in ("-c", value)]
    remotes = (git(folder, "remote", check=False) or "").split()
    own = set(addresses(git, folder, remotes, []))
    sent = addresses(git, folder, names or [picked(git, folder, given, branch)], given)
    how = "-c " + ", -c ".join(dict.fromkeys(keys))
    return [MOVED.format(address=address, how=how) for address in sent
            if address not in own and address not in names]


def sets_address(word, args, config_keys):
    """Say whether a git config or git remote command changes where a later push in the same command goes."""
    if word == "remote":
        return any(token in ("add", "set-url", "rename") for token in args[:2])
    return word == "config" and bool(config_keys) and bool(ADDRESS_KEY.match(config_keys[0]))
