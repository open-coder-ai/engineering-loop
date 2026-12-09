"""The specs-repo rules of the loop gate's judge."""
import gate_folders
import gate_gitargs
import gate_layout2
import gate_project_names
import gate_records
import gate_trust
import loop_paths
import os
import person_step
import re
import shlex
import tarfile
import zipfile
from gate_base import (
    BRANCH, COMMIT_LONG_VALUES, COMMIT_VALUES, EXPANSION, GITWORD, Named, PR_LINK, SCRIPT_DEPTH, SPECS_FILES,
    STATE_FILES, STATE_REFUSAL, UNREADABLE, git, head_branch, names,
)
from gate_shell import split_heredocs
from gate_gitrefs import base_ref_file, git_folder_file
from gate_gitrepo import (
    copy_sources, directory_sources, hooks_folders, judges, known, local_remotes, name_in_use, nearest_folder,
    operands, outside_run, plain_name, read_script, short_flags, specs_projects, state_file, watching, work_roots,
)


SED_WRITES = (re.compile(r"(?<![A-Za-z])w\s+([^\s;}]+)"), re.compile(r"/[0-9gIiMmpe]*w\s+([^\s;}]+)"))


HOLDS = ("refs", "packed-refs", "HEAD", "shallow", os.path.join("info", "grafts"))


def holds_refs(name):
    """Say whether an archive entry is a ref file, packed-refs, HEAD, shallow or info/grafts at a git folder's top."""
    parts = [part for part in re.split(r"[\\/]+", name) if part not in ("", ".")]
    return bool(parts) and (parts[0] in ("refs", "packed-refs", "HEAD", "shallow") or parts[:2] == ["info", "grafts"])


def tar_words(args):
    """Return (whether tar extracts, the archive it reads, the folder it puts files in) from its words, as git-style
    bundles read them: -xf a -C d, xf a, --extract --file=a --directory d."""
    extracts, archive, dest, index = False, None, ".", 0
    while index < len(args):
        token = args[index]
        value = args[index + 1] if index + 1 < len(args) else None
        if token in ("--extract", "--get"):
            extracts = True
        elif token in ("--file", "--directory"):
            archive, dest, index = (value, dest, index + 1) if token == "--file" else (archive, value, index + 1)
        elif token.startswith(("--file=", "--directory=")):
            name, _, text = token.partition("=")
            archive, dest = (text, dest) if name == "--file" else (archive, text)
        elif not token.startswith("--") and (token.startswith("-") or index == 0 and token.isalpha()):
            for letter in token.lstrip("-"):
                if letter == "x":
                    extracts = True
                elif letter in "fC" and index + 1 < len(args):
                    index += 1
                    archive, dest = (args[index], dest) if letter == "f" else (archive, args[index])
        index += 1
    return extracts, archive, dest


def names_refs(path):
    """Say whether a path to copy is itself what holds refs: it is named, or sits in a folder named, refs, packed-refs,
    HEAD, shallow, info, grafts or alternates."""
    parts = {part.casefold() for part in re.split(r"[\\/]+", path) if part}
    return bool(parts & {"refs", "packed-refs", "head", "shallow", "info", "grafts", "alternates"})


def extraction(program, args, folder):
    """Return (the folder tar, unzip or ditto puts files in, the entry names it brings: None for one it cannot read),
    or None for a command that extracts nothing. An archive is read here (tar, zip) up to MAX_ARCHIVE; a folder ditto
    copies is judged by what it holds."""
    archive, dest = None, "."
    if program in ("tar", "bsdtar"):
        extracts, archive, dest = tar_words(args)
        if not extracts:
            return None
    elif program == "unzip":
        taken = {index + 1 for index, token in enumerate(args) if token == "-d"}
        operands = [token for index, token in enumerate(args) if not token.startswith("-") and index not in taken]
        archive = operands[0] if operands else None
        dest = next((args[i + 1] for i, token in enumerate(args[:-1]) if token == "-d"), ".")
    elif program == "ditto":
        operands = [token for token in args if not token.startswith("-")]
        if len(operands) < 2:
            return None
        archive, dest = operands[-2], operands[-1]
        source = os.path.join(folder, os.path.expanduser(archive))
        if os.path.isdir(source):
            return dest, [name for name in HOLDS if os.path.exists(os.path.join(source, name))]
    else:
        return None
    path = os.path.join(folder, os.path.expanduser(archive)) if archive else None
    try:
        if path is None or os.path.getsize(path) > MAX_ARCHIVE:
            return dest, [None]
        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as opened:
                return dest, opened.namelist()[:MAX_ENTRIES]
        with tarfile.open(path, "r:*") as opened:
            return dest, opened.getnames()[:MAX_ENTRIES]
    except (OSError, tarfile.TarError, zipfile.BadZipFile, EOFError, ValueError):
        return dest, [None]


BASE_REF_REFUSAL = ("{how} on {path}: git keeps the base branch's ref there (the default branch, a remote's copy of "
                    "it, its HEAD, or packed-refs), and a write moves the base the tests lock is read against. Only "
                    "git commands the gate judges, and a person, move it.")


MAX_ARCHIVE, MAX_ENTRIES = 64 * 1024 * 1024, 100000


SLUG = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*/(?!\.+$)[A-Za-z0-9_.-]+$")


EXCLUDING = re.compile(r"^:(?:[!^]|\(exclude\))")


PYTHON_WRITE = re.compile(r"""open\s*\([^)]*,\s*(?:mode\s*=\s*)?['"][rbt]*[wax+][^'"]*['"]"""
                          r"""|\bwrite_(?:text|bytes)\s*\("""
                          r"""|\.write\s*\(|\bjson\.dump\s*\(|\b(?:unlink|remove|rename|replace|truncate|rmtree|"""
                          r"""copyfile|copy|move)\s*\(""")


PYTHON_STRING = re.compile(r"""['"]([^'"\n]*[/\\][^'"\n]*)['"]""")


class JudgeSpecs:
    """The specs-repo rules of the loop gate's judge."""

    def specs_runs(self, where, any_branch=False):
        """Return (specs repo, project folder, run folder) for each loop run whose specs repo is the one at where.

        With any_branch, a known repo off a loop branch (a project branch, the default one, a detached HEAD) counts
        too, with no run folder, and a project folder the loop cannot read or that names another repo still counts.
        """
        top = loop_paths.production_root(where)
        if top is None:
            return []
        try:
            saved = loop_paths.load()["projects"].values()
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            saved = []
        roots = {entry.get("root") for entry in saved if isinstance(entry, dict) and entry.get("specs")
                 and os.path.realpath(str(entry["specs"])) == top}
        roots.add(loop_paths.production_root(self.start or where))
        roots.add(loop_paths.production_root(os.environ.get("CLAUDE_PROJECT_DIR") or self.start or where))
        session = loop_paths.production_root(os.environ["CLAUDE_PROJECT_DIR"]) \
            if os.path.isdir(os.environ.get("CLAUDE_PROJECT_DIR") or "") else None
        runs = []
        for root in sorted(root for root in roots if root and root != top):
            branch = BRANCH.match(head_branch(root))
            paths = None
            checkout = gate_layout2.checkout_feature(root)  # a feature's work checkout is that feature's, on any branch
            for read in ((loop_paths.resolve,) if branch else ()) + ((loop_paths.locate,) if any_branch or checkout
                                                                      else ()):
                try:
                    paths = (read(root) if read is loop_paths.resolve else read(root, owners=False)) \
                        if known(root) else None
                    break
                except (loop_paths.NotSet, OSError, ValueError, KeyError, TypeError):
                    paths = None
            if paths and os.path.realpath(paths["specs"]) == top:
                folder = os.path.realpath(paths["folder"])
                if paths.get("layout") == 2 and checkout:
                    if session and root != session:
                        if not any_branch:
                            continue  # another feature's checkout: the call is judged by the session's own checkout
                        branch = None
                    else:
                        branch = Named(checkout)
                elif paths.get("layout") == 2 and branch and session and root != session:
                    if not any_branch:
                        continue
                    branch = None
                if not branch and not any_branch:
                    continue
                runs.append((top, folder, self.run_folder(paths, branch.group(1)) if branch else None))
        return runs

    def specs_rules(self, word, args, where):
        """Return the findings for staging or committing in the specs repo of a loop run: only the run's own folder."""
        runs = self.specs_runs(where)
        if not runs:
            return []
        top = loop_paths.production_root(where)
        owned = [run for _, project, run in runs if run and gate_layout2.is_layout2(project)]
        found = self.shared_index(word, args, where, owned) + self.specs_allowed(word, args, where, owned)
        if word not in ("add", "commit", "rm", "mv"):
            return found
        if any(token.startswith("--pathspec-from-file") for token in args):
            return found + [f"{UNREADABLE} (a specs repo command takes its paths from a file during a run)."]
        if word == "commit":
            paths = operands(args, COMMIT_VALUES, COMMIT_LONG_VALUES)
            staged = not paths or "--include" in args or "i" in short_flags(args)
            listed = []
            if staged:
                listed = names(git(top, "diff", "--cached", "--name-only", "--no-renames", "-z", check=False))
            if "--all" in args or "a" in short_flags(args):
                listed += names(git(top, "diff", "--name-only", "--no-renames", "-z", check=False))
            chosen = [os.path.join(top, name) for name in listed]
        else:
            paths = operands(args, "", ("--pathspec-from-file", "--chmod"))
            if word == "add" and not paths and gate_gitargs.given(word, args, "all", "update"):
                paths = [top]
            chosen = []
        for token in paths:
            if EXCLUDING.match(token):
                continue
            base = top if token.startswith(":/") else where
            chosen.append(os.path.join(base, re.sub(r"^:(?:/|\(top\))", "", os.path.expanduser(token))))
        for specs, project, run in runs:
            hidden = os.path.join(run, ".run")
            relative = gate_trust.relative(hidden, specs).replace(os.sep, "/")
            for path in dict.fromkeys(os.path.realpath(path) for path in chosen):
                found += outside_run(path, specs, project, run)
                if word == "add" and path == run and os.path.isdir(hidden) and git(
                        top, "check-ignore", "-q", "--", relative + "/x", check=False) is None:
                    found.append(f"specs repo: {relative}/ holds working files, which are never committed. Name the "
                                 "files to stage: spec.md, plan.md, tests-lock.json, verify.md, run-summary.md.")
        return found

    def session_roots(self):
        """Return the real tops of the repos the session works in: those of the folder it started in, each folder the
        line visits and the project folder of the host, with a linked worktree's main repo; read once."""
        if self.roots_seen is None:
            places = (self.start, *self.visited, os.environ.get("CLAUDE_PROJECT_DIR"))
            self.roots_seen = {root for place in places if place and os.path.isdir(place)
                               for root in work_roots(place) if watching(root)}
        return self.roots_seen

    def origins(self):
        """Return {the real path of a folder a remote of a session repo names, that repo's top}, read once."""
        if self.origin_paths is None:
            self.origin_paths = {}
            for top in sorted(self.session_roots()):
                if top not in self.remotes:
                    self.remotes[top] = local_remotes(top)
                self.origin_paths.update({path: top for path in self.remotes[top] if path != top})
        return self.origin_paths

    def base_file(self, place, how, above):
        """Return the name of the base ref file a write to a resolved path reaches, else None: in a session repo's git
        folder (gate_gitrefs.base_ref_file), and in a local-path origin, whose refs sit beside its HEAD."""
        folders = above if above is not None else how not in ("touch", "mkdir", "mkfifo", "mknod", "chmod")
        into = how in ("cp", "rsync", "install", "ln", "dd")  # a copy into the git folder: judged by its sources
        ref = git_folder_file(place)
        if ref and os.path.realpath(ref[0]) in self.session_roots() and base_ref_file(
                ref[1], ref[0], folders, into):
            return ref[1]
        for origin, top in self.origins().items():
            if place != origin and not place.startswith(origin + os.sep):
                continue
            inner = os.path.relpath(place, origin).split(os.sep)
            inner = inner if inner[0] == ".git" else [".git", *(part for part in inner if part != ".")]
            if base_ref_file("/".join(inner), top, folders, into):
                return os.path.relpath(place, os.path.dirname(origin))
        return None

    def protected(self, where):
        """Say whether a folder is a session repo, a local-path origin, or a folder in one's git folder."""
        real = os.path.realpath(where)
        return real in self.session_roots() or bool(self.inside_git(where)) or any(
            real == path or real.startswith(path + os.sep) for path in self.origins())

    def edit_targets(self, program, args, folder):
        """Return the refusal for sed's w command or s///w flag, sponge, ed, ex or vi(m) writing a file the loop guards:
        the file sed names after w, and the files the others are given."""
        if program == "sed":
            targets = [match for token in args if not token.startswith("-") for pattern in SED_WRITES
                       for match in pattern.findall(token)]
        elif program in ("sponge", "ed", "ex", "vi", "vim", "nvim", "view", "rvim"):
            targets = [token for token in args if not token.startswith(("-", "+"))]
        else:
            return []
        return list(dict.fromkeys(self.specs_files(targets, folder, f"{program} writes it") + self.gitfile_writes(
            program, [], folder, targets))) if targets else []

    def git_roots(self):
        """Return the real paths of the git folder of each session repo and of each local-path origin."""
        return {*(os.path.join(root, ".git") for root in self.session_roots()), *self.origins()}

    def inside_git(self, where):
        """Return the top of the session repo whose git folder (or a folder in it) a command runs in, else None."""
        found = git_folder_file(os.path.realpath(where))
        return found[0] if found and os.path.realpath(found[0]) in self.session_roots() else None

    def gitfile_writes(self, program, args, folder, paths):
        """Return the refusal for a write of a file named .git (a gitfile): git then runs on the folder it names, which
        may be a session repo's git folder or a local-path origin, and the loop judges neither by the folder git is
        run in. A copy of a folder (a repo, `cp -r build .git/`) and a .git folder that exists are not it."""
        if program in ("chmod", "rm", "unlink") or any(
                os.path.isdir(source) for source in (copy_sources(program, args, folder) if args else [])):
            return []
        found = []
        for token in paths:
            place = os.path.abspath(os.path.join(folder, os.path.expanduser(token)))
            if os.path.basename(place).casefold() == ".git" and not os.path.isdir(place):
                found.append(f"{program} writes {token}, a gitfile: git then runs on the git folder it names, which "
                             "the loop judges only when it is written as the folder to run in. Use git worktree add.")
        return found[:1]

    def copied_refs(self, program, args, folder, paths):
        """Return the refusal for a recursive copy or rsync into the git folder of a session repo or into a local-path
        origin from a folder that holds refs, packed-refs, HEAD, shallow or info/grafts, which it then overwrites."""
        brought = [source for source in directory_sources(program, args, folder)
                   if any(os.path.exists(os.path.join(source, name)) for name in HOLDS)]
        brought += [source for source in copy_sources(program, args, folder) if names_refs(source)]
        return [BASE_REF_REFUSAL.format(how=program, path=token) for token in paths if brought
                and os.path.realpath(os.path.join(folder, token)).rstrip(os.sep) in self.git_roots()][:1]

    def extracted_refs(self, program, args, folder):
        """Return the refusal for tar, unzip or ditto putting files into the git folder of a session repo or into a
        local-path origin when what they bring holds ref files (copied_refs), or an archive the gate cannot read."""
        found = extraction(program, args, folder)
        if not found:
            return []
        dest, names = found
        place = os.path.realpath(os.path.join(folder, os.path.expanduser(dest))).rstrip(os.sep)
        held = [name for name in names if name is None or holds_refs(name)]
        return [BASE_REF_REFUSAL.format(how=program, path=dest)] if held and (
            place in self.git_roots() or self.base_file(place, program, True)) else []

    def specs_files(self, paths, folder, how="a shell write", above=None):
        """Return the refusal for a write to a run's engineering-loop.md or .production-key, or to its state files.

        A path counts under its own name and under the name of the file it resolves to (a symbolic link), by case,
        and with trailing dots and spaces dropped; an existing file that is a hard link to a state file counts too.
        """
        found = []
        for token in paths:
            token = plain_name(token)
            path = os.path.realpath(os.path.join(folder, token))
            where = nearest_folder(folder, token)
            for place in dict.fromkeys((os.path.abspath(os.path.join(folder, token)), path)):
                ref = gate_records.ref_file(place, above=how in ("rm", "mv") if above is None else above)
                if ref and self.project_mode(ref[0]):
                    found += gate_project_names.refusal(f"{how} on {ref[1]}, where git keeps its refs")
                    break
                held = self.base_file(place, how, above)
                if held:
                    found.append(BASE_REF_REFUSAL.format(how=how, path=held))
                    break
            runs = self.specs_runs(where, any_branch=True)
            for place in dict.fromkeys((os.path.abspath(os.path.join(folder, token)), path)):
                found += gate_layout2.grant_refusal(place, how)
                found += gate_layout2.specs_git_refusal(place, gate_folders.known_specs(), how)
                found += gate_layout2.account_refusal(place, how)
            found += name_in_use(path, [project for _, project, _ in runs] + specs_projects(path))
            for name in dict.fromkeys((os.path.basename(token).casefold(), os.path.basename(path).casefold())):
                if name in SPECS_FILES:
                    if any(os.path.dirname(os.path.dirname(path)) == specs or gate_layout2.split_settings(path, project)
                           for specs, project, run in runs if run):
                        found.append(f"specs repo: {name} of a project is not changed during a run.")
                elif name == "repos.json" and os.path.dirname(path) == os.path.realpath(loop_paths.home()):
                    found.append(f"loop settings: repos.json holds the person's links from production repos to specs "
                                 f"repos; loop_paths.py set writes it, an agent never does ({how}).")
                elif name == loop_paths.LOCAL_REMOTES and os.path.dirname(path) == os.path.realpath(loop_paths.home()):
                    found.append(f"loop settings: {name} lists the local paths git may use as a remote (its hooks run "
                                 f"on this machine); the driver writes it, an agent never does ({how}).")
                elif name == loop_paths.CHECKOUT_RECORD \
                        and os.path.dirname(path) == os.path.realpath(loop_paths.home()):
                    found.append(f"loop settings: {name} lists the verify checkouts the driver made (git runs in them "
                                 f"as the person); verify_checkout.py writes it, an agent never does ({how}).")
                elif name == gate_records.SANDBOXES and os.path.dirname(path) == os.path.realpath(loop_paths.home()):
                    found.append(f"loop settings: {name} is the record of the sandboxes the person's own dry-run "
                                 f"command made; dry_run.py writes it, an agent never does ({how}).")
                elif name.removesuffix(".lock") == gate_records.SEEN \
                        and os.path.dirname(path) == os.path.realpath(loop_paths.home()):
                    found.append(f"loop settings: {name} holds the hook's own counts of the calls it saw: the plugin's "
                                 f"hook writes it, and a write by a command or a file tool is refused ({how}).")
                elif os.path.dirname(path) == os.path.realpath(os.path.join(loop_paths.home(), gate_records.SEEN_DIR)):
                    found.append(f"loop settings: {gate_records.SEEN_DIR}/ marks the repos whose git settings the gate "
                                 f"has read, so a deleted baseline is not a first sight; no session writes it ({how}).")
                elif name.removesuffix(".lock") == gate_records.BASELINE \
                        and os.path.dirname(path) == os.path.realpath(loop_paths.home()):
                    found.append(f"loop settings: {name} holds the protected git settings the gate first saw in each "
                                 f"repo; only a person's accept-config step writes it, no session does ({how}).")
                elif name in person_step.GRANT_NAMES \
                        and os.path.dirname(path) == os.path.realpath(loop_paths.home()):
                    found.append(f"loop settings: {name} is the grant a person gives at the app's permission prompt "
                                 f"for their own step; only the plugin's hook writes it, no session does ({how}).")
                elif name.endswith((*gate_records.RECORDS, gate_records.MARK)):
                    if gate_records.home_record(path, loop_paths.home()):
                        refusal = STATE_REFUSAL.format(name=name, how=how)
                        found.append(refusal.replace("specs repo: ", "driver record: ", 1))
                elif name in (*STATE_FILES, "item.json", "run-log.jsonl"):
                    if any(state_file(path, project, name) for _, project, _ in runs):
                        found.append(STATE_REFUSAL.format(name=name, how=how))
            found += [line for _, project, run in runs for place in dict.fromkeys((os.path.abspath(
                os.path.join(folder, token)), path)) for line in gate_layout2.own_folder(place, project, run, how)]
            if not found:
                try:
                    stat = os.stat(path)
                    linked = stat.st_nlink > 1 and (stat.st_dev, stat.st_ino) in self.protected_ids(where)
                except OSError:
                    linked = False
                if linked:
                    found.append(STATE_REFUSAL.format(name=os.path.basename(token), how=how))
        state = (*STATE_FILES, *SPECS_FILES, "item.json", "run-log.jsonl")
        found += gate_trust.unreadable_links(paths, how, state)
        return list(dict.fromkeys(found))

    def inline_writes(self, text, folder):
        """Return the refusal for an interpreter command (its words, heredocs and what is piped in) writing a guarded
        file."""
        literals = gate_trust.written_words(text)
        how = "an interpreter's code writes it"
        reached = [path for path in (os.path.realpath(os.path.join(folder, literal)) for literal in literals)
                   if path != os.sep and gate_trust.in_plugin(path, above=True)]
        return list(dict.fromkeys(self.specs_files(literals, folder, how) + self.gitfile_writes(
                                      "an interpreter", [], folder, literals)
                                  + gate_trust.protected(literals, folder, how, known, hooks_folders)
                                  + gate_trust.plugin_refusal(reached, folder, how)))

    def words_reach(self, program, args, folder):
        """Return the refusal for a cp, mv, ln, install, rsync or rm whose words reach a run's own files.

        No option grammar: every word, option value and glob match (gate_folders.words_of, named) that is a folder
        above a run's file, or the file itself, counts as writing it; so does a glob whose literal start can reach one,
        and any file name among the words put in any folder among them; brace words are expanded first, and a word a
        substitution builds counts from its literal start, as a glob does. A copy (cp, ln, install, rsync without a
        --remove or --del option) only reads a file its plain operands name before the last one that holds no $ or
        backtick. A glob or built word is matched against every run the settings know, not only its nearest folder.
        A run's files are looked up where the loop keeps them, never by walking a folder.
        """
        expanded = [word for arg in args for word in gate_folders.braces(arg)]
        built = {word: gate_folders.glob_start(word, folder, gate_folders.BUILT)
                 for word in gate_folders.words_of(expanded) if EXPANSION.search(word)}
        words = [word for word in gate_folders.words_of(expanded) if not EXPANSION.search(word)]
        places = [nearest_folder(folder, os.path.expanduser(word)) for word in words]
        places += [nearest_folder(folder, start) for start in built.values() if start]
        if built or any(gate_folders.GLOB.search(word) for word in words):
            places += gate_folders.known_specs()
        files = list(dict.fromkeys(path for where in dict.fromkeys(places)
                                   for _, project, run in self.specs_runs(where, any_branch=True)
                                   for path in gate_folders.run_files(project, run)))
        plain = [word for word in expanded if word[:1] != "-"]
        plain = plain[:max((index for index, word in enumerate(plain) if not EXPANSION.search(word)), default=0) + 1]
        copies = program in ("cp", "ln", "install") or program == "rsync" and not any(
            word.startswith(("--remove", "--del")) for word in args)
        hits = []
        for word in words + list(built):
            read_only = copies and word in plain[:-1]
            for path in gate_folders.named(word, folder) if word not in built else []:
                real = os.path.normcase(os.path.realpath(path))
                hits += [file for file in gate_folders.reaches(path, files) if not (read_only and file == real)]
            start = built[word] if word in built else gate_folders.glob_start(word, folder)
            hits += gate_folders.starts(start or "\0", files) if not read_only else []
        found = self.specs_files(list(dict.fromkeys(hits)), folder, program) if hits else []
        folders = [path for word in words for path in gate_folders.named(word, folder) if os.path.isdir(path)]
        names = {os.path.basename(word.rstrip("/\\")) for word in words}
        landed = [os.path.join(place, name) for place in folders for name in names
                  if name.rstrip(" .").casefold() in (*STATE_FILES, *SPECS_FILES, "item.json", "run-log.jsonl")]
        return list(dict.fromkeys(found + (self.specs_files(landed, folder, program) if landed else [])))

    def python_state(self, code, folder):
        """Return the refusal for python -c code that writes a state file by a path with a folder (best effort)."""
        if not PYTHON_WRITE.search(code):
            return []
        literals = [text for text in PYTHON_STRING.findall(code)
                    if re.split(r"[/\\]", text)[-1].rstrip(" .").casefold()
                    in (*STATE_FILES, "item.json", "run-log.jsonl", gate_records.SANDBOXES, loop_paths.LOCAL_REMOTES,
                           loop_paths.CHECKOUT_RECORD, gate_records.SEEN, gate_records.BASELINE, gate_records.SEEN_DIR)
                    or text.rstrip(" .").casefold().endswith((*gate_records.RECORDS, gate_records.MARK))
                    or person_step.GRANT_DIR in text]
        return self.specs_files(literals, folder, "python -c opens it for writing")

    @staticmethod
    def lookup(folder, reference, repo):
        """Return what gh may be asked about a pull request, or None when the command's own text may not be sent.

        Only a bare number, or a URL of the folder's own origin (its host, owner and name), is asked about, and -R may
        name only OWNER/NAME: the hook runs before any permission decision, so other text never reaches gh.
        """
        if repo is not None and not SLUG.fullmatch(repo):
            return None
        if reference is None or re.fullmatch(r"[0-9]+", reference):
            return reference or ""
        link = PR_LINK.match(reference)
        root = loop_paths.production_root(folder)
        if link and root and "/".join(link.groups()[:3]).lower() == loop_paths.project_key(root):
            return reference
        return None

    def stdin_shell(self, folder, text, source, depth=0, hops=0):
        """Return the findings for a shell fed from stdin: a file named as its input is read, else git or gh refuses.

        Where the loop judges, a shell fed anything else than one file it reads (< f, or cat f straight into it) or a
        heredoc is refused: another program's output, a here-string, a file the same command writes.
        """
        line = next((line for line in source.splitlines() if text.strip() and text.strip() in line), source)
        named = re.findall(r"(?<![<\d(])<\s*([^\s;|&<>()]+)", line) or re.findall(
            r"\bcat\s+([^\s;|&<>()]+)\s*\|\s*(?:\S*/)?(?:ba|da|z|k)?sh\b", line)
        single = len(named) == 1 and not EXPANSION.search(named[0])
        if judges(folder) and not re.search(r"(?<!<)<<-?(?!<)", line) and (
                not single or self.written(os.path.basename(named[0]), source, always=True)):
            return [f"{UNREADABLE} (a shell reads its commands from a pipe, a here-string or a file it writes)."]
        if single:
            path = os.path.join(folder, os.path.expanduser(named[0]))
            if os.path.isfile(path):
                return self.script(("shell", named[0]), text, folder, depth, hops, source)
        if GITWORD.search(line) or GITWORD.search("\n".join(split_heredocs(source)[1])):
            return self.unreadable(folder, "a shell reads its commands from a pipe or a heredoc")
        return []

    @staticmethod
    def literal_written(name, source):
        """Return the text a command writes to a file with one printf or echo of literal words only, else None."""
        target = re.escape(name)
        writers = re.findall(rf"(?:>>?|\btee\b|\b(?:cp|mv|ln|dd|install|rsync)\b)[^;&|\n]*{target}", source)
        found = re.findall(rf"(?:^|[;&|(\n]\s*)(printf|echo)((?:\s+(?:'[^']*'|\"[^\"$`\\]*\"|[\w./:@%+,=-]+))+)"
                           rf"\s*>\s*['\"]?(?:\S*/)?{target}['\"]?(?=[\s;&|)]|$)", source)
        if len(writers) != 1 or len(found) != 1:
            return None
        program, words = found[0][0], shlex.split(found[0][1])
        if program == "echo":
            return None if words[:1] and words[0].startswith("-") else " ".join(words)
        if not words or "%" in words[0] or len(words) > 1:
            return None
        return words[0].replace("\\n", "\n").replace("\\t", "\t")

    @staticmethod
    def written(name, source, always=False):
        """Say whether a command text writes a file of that name (and, unless always, says git or gh): not read yet."""
        target = re.escape(name)
        writes = rf"(?:>>?|\btee\b(?:\s+-\w+)*|\b(?:cp|mv)\b\s+\S+|\bln\b(?:\s+-\w+)*\s+\S+)\s*['\"]?\S*{target}"
        return bool((always or GITWORD.search(source)) and re.search(writes, source))

    def script(self, script, text, folder, depth, hops, source):
        """Return the findings for a shell script a command runs: judge its text, or refuse what cannot be read."""
        kind, word = script
        if kind == "stdin":
            return self.stdin_shell(folder, text, source, depth, hops)
        if EXPANSION.search(word):
            named = GITWORD.search(source if depth == 0 else word)
            return self.unreadable(folder, f"{word} is a script named by a variable") if named else []
        path = os.path.join(folder, os.path.expanduser(word))
        name = os.path.basename(path)
        if not name:
            return []
        state, body, mentions = read_script(path, kind)
        if state == "none":
            return []
        if self.written(name, source, always=judges(folder)):
            literal = self.literal_written(name, source)
            refusal = [f"{UNREADABLE} ({name} is written and run by one command)."] if judges(folder) else []
            if literal is None or depth >= SCRIPT_DEPTH:
                return refusal
            named = refusal if GITWORD.search(source) else []
            return list(dict.fromkeys(named + self.run(literal, folder, depth + 1, hops)))
        mentions = mentions or bool(GITWORD.search(name))
        if state == "missing" or (state == "unread" and not mentions):
            return []
        if state == "unread":
            return self.unreadable(folder, f"{name} is too big, outside its folder or not readable, and names git")
        if depth >= SCRIPT_DEPTH:
            deep = f"{name} is nested more than {SCRIPT_DEPTH} scripts deep"
            return self.unreadable(folder, deep) if mentions else []
        lines = [line for line in body.splitlines() if not line.lstrip().startswith("#")]
        return self.run("\n".join(lines), folder, depth + 1, hops)
