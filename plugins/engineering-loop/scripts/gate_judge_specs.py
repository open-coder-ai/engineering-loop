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
from gate_base import (
    BRANCH, COMMIT_LONG_VALUES, COMMIT_VALUES, EXPANSION, GITWORD, Named, PR_LINK, SCRIPT_DEPTH, SPECS_FILES,
    STATE_FILES, STATE_REFUSAL, UNREADABLE, git, head_branch, names,
)
from gate_shell import split_heredocs
from gate_gitrepo import (
    folder_projects, folder_record_error, hooks_folders, judges, known, name_in_use, nearest_folder, operands,
    outside_run, plain_name, read_script, short_flags, specs_projects, state_file,
)


SLUG = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*/(?!\.+$)[A-Za-z0-9_.-]+$")


EXCLUDING = re.compile(r"^:(?:[!^]|\(exclude\))")


PYTHON_WRITE = re.compile(r"""open\s*\([^)]*,\s*(?:mode\s*=\s*)?['"][rbt]*[wax+][^'"]*['"]"""
                          r"""|\bwrite_(?:text|bytes)\s*\("""
                          r"""|\.write\s*\(|\bjson\.dump\s*\(|\b(?:unlink|remove|rename|replace|truncate|rmtree|"""
                          r"""copyfile|copy|move)\s*\(""")


PYTHON_STRING = re.compile(r"""['"]([^'"\n]*[/\\][^'"\n]*)['"]""")


def state_parent(path):
    """Say whether a path is in a project/ folder or in a numbered spec folder, where the loop keeps its state files."""
    folder = os.path.basename(os.path.dirname(path)).casefold()
    return folder == "project" or bool(loop_paths.SPEC_FOLDER.match(folder))


def held_state_files(top):
    """Return the real paths of the state files in project/ and numbered spec folders at or below a folder, looked for
    three folders down at most."""
    found = []
    for place, folders, names in os.walk(top):
        if place[len(top):].count(os.sep) >= 3:
            folders[:] = []
        found += [os.path.normcase(os.path.realpath(os.path.join(place, name))) for name in names
                  if name in (*STATE_FILES, "item.json") and state_parent(os.path.join(place, name))]
        if len(found) > 200:
            break
    return found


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

    def state_runs(self, where):
        """Return specs_runs(where, any_branch=True), or, in a recorded folder-mode project (it has no specs repo), the
        folders that may hold state files as (folder, folder, None): state files are judged there as in git mode."""
        return self.specs_runs(where, any_branch=True) or [(top, top, None) for top in folder_projects(where)]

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
            runs = self.state_runs(where)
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
                elif name == loop_paths.FOLDER_MODE and os.path.dirname(path) == os.path.realpath(loop_paths.home()):
                    found.append(f"loop settings: {name} holds the folders chosen for folder mode and the specs folder "
                                 f"each names; loop_paths.py set --folder writes it, an agent never does ({how}).")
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
                elif gate_records.ledger_file(path, gate_folders.known_specs()):
                    found.append(f"retro ledger: {name} records the retro's proposals; retro_counts.py adds proposed "
                                 f"entries and a person sets applied or rejected, so an agent never edits it ({how}).")
                elif name == gate_records.ACCEPT_RECORD \
                        and os.path.dirname(path) == os.path.realpath(loop_paths.home()):
                    found.append(f"loop settings: {name} holds the close-review rows a person accepted; only a "
                                 f"person's close_review.py accept-finding writes it, no session does ({how}).")
                elif name == gate_records.LEDGER_RECORD \
                        and os.path.dirname(path) == os.path.realpath(loop_paths.home()):
                    found.append(f"loop settings: {name} holds what retro_counts.py last wrote to each retro ledger, "
                                 f"so a changed ledger is seen; only that script writes it, no session does ({how}).")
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
                    elif name in (*STATE_FILES, "item.json") and state_parent(path) and folder_record_error():
                        found.append(f"{folder_record_error()} ({how} on {name})")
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
        return list(dict.fromkeys(self.specs_files(literals, folder, how)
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
                                   for _, project, run in self.state_runs(where)
                                   for path in gate_folders.run_files(project, run)))
        if folder_record_error():  # no recorded folder can be told: a folder that holds a state file is one
            files += [file for word in words for path in gate_folders.named(word, folder) if os.path.isdir(path)
                      for file in held_state_files(path)]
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
                    in (*STATE_FILES, *gate_records.LEDGERS, gate_records.LEDGER_RECORD,
                           gate_records.ACCEPT_RECORD, "item.json", "run-log.jsonl",
                           gate_records.SANDBOXES,
                           loop_paths.LOCAL_REMOTES, loop_paths.CHECKOUT_RECORD, gate_records.SEEN,
                           gate_records.BASELINE, gate_records.SEEN_DIR)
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
