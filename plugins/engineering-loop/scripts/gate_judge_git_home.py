"""The git rules of the loop gate's judge: the loop's home, links and hook files."""
import fnmatch
import gate_folders
import gate_layout2
import gate_has_project
import gate_person_settings
import gate_records
import gate_trust
import loop_paths
import records_place
import os
import re
from gate_base import EXPANSION, HOOKS_REFUSAL, STATE_REFUSAL, WRITE_VALUES
from gate_shell import drive_path, words
from gate_gitconfig import removes_exec
from gate_gitrepo import (
    directory_sources, hooks_folders, known, MODE_WORD, nearest_folder, operands, refusable, written_paths,
)
from gate_judge_git_names import (
    HOME_GIT_REFUSAL, HOME_PERMISSION_REFUSAL, LINK_TO_REFUSAL, PERMISSION_PROGRAMS, UNRESOLVED_REFUSAL,
)


ALTERNATES_REFUSAL = ("{how} writes .git/objects/info/alternates, the file that makes git read objects from other "
                      "folders. Only a person changes it.")


class JudgeGitHome:
    """The git rules of the loop gate's judge: the loop's home, links and hook files."""

    def linked_project(self, words, folder):
        """Say whether a loop_paths.py set would change the link of a repo that has a project: the repo the command
        runs in, or one a word of it names, looked at before the change, under every name its link is saved by."""
        if self.same_link(words, folder):
            return False
        places = [folder] + [os.path.join(folder, os.path.expanduser(value)) for word in words
                             for value in (word, word.partition("=")[2]) if value and not EXPANSION.search(value)]
        for place in dict.fromkeys(place for place in places if os.path.isdir(place)):
            root = loop_paths.production_root(place)
            if root and (self.project_mode(root) or gate_has_project.linked(root)):
                return True
        return False

    @staticmethod
    def same_link(words, folder):
        """Say whether a loop_paths.py set leaves a repo's link as it is: the specs folder its words give is the one
        every source names now (the session's variable, the saved entry, the saved default), the folder name is the
        one the repo is read by, and no saved default changes. A word the gate cannot read, or a repo with no link
        yet, is not the same."""
        given, index = {}, 0
        while index < len(words):
            name, joined, value = words[index].partition("=")
            index += 1
            if name in ("--specs", "--name", "--repo") and not joined and index < len(words):
                value, index = words[index], index + 1
            if name in ("--init", "set") and not joined:
                continue
            if name not in ("--specs", "--name", "--repo") or name in given or not value or EXPANSION.search(value):
                return False  # --default, a word said twice, or one the gate does not read
            given[name] = value
        try:
            now = loop_paths.locate(os.path.join(folder, os.path.expanduser(given.get("--repo", "."))), owners=False)
            specs = os.path.realpath(os.path.join(folder, os.path.expanduser(given["--specs"])))
            saved = loop_paths.load()
            entry = records_place.entry_of(saved, now["key"], now["production"])
            named = [os.environ.get(loop_paths.ENV_SPECS), entry.get("specs"), saved.get("default")]
            named = [os.path.realpath(os.path.expanduser(str(value))) for value in named if value]
        except (loop_paths.NotSet, OSError, ValueError, KeyError, TypeError, AttributeError):
            return False
        return all(path == specs for path in named) and given.get("--name", now["project"]) == now["project"]

    def home_git(self, rest, index, folder, where, word):
        """Return the refusal for a git command run in the loop's home, or on a path in it: -C, --git-dir,
        --work-tree, the folder the command runs in, or any word of it."""
        home = loop_paths.home()
        values = [value for token in rest for value in (token, token.partition("=")[2])
                  if value and not value.startswith("-") and not EXPANSION.search(value) and "\0" not in value]
        places = [where, folder] + [os.path.join(folder, drive_path(os.path.expanduser(value))) for value in values]
        own = self.feature_session()  # a feature session's own work checkout is a repository in the home's work folder
        place = next((place for place in dict.fromkeys(places) if gate_records.inside(place, home)
                      and not gate_records.in_specs(place, home, gate_folders.known_specs())
                      and not (own and gate_layout2.inside(os.path.realpath(place), os.path.realpath(own)))), None)
        return [HOME_GIT_REFUSAL.format(word=word or "", place=place)] if place else []

    def link_targets(self, args, folder):
        """Return the refusal for an ln whose target is the loop's home or a folder of the driver's records, a
        protected record, a project's folder in a specs repo (or a folder above it in that repo), or a file or
        folder git keeps its refs in: a link made and used in one line is not there when the line is judged.

        A target is read from the folder the command runs in and from the folder the link goes in, as a symbolic
        link's own text is."""
        given = [made for token in operands(args, *WRITE_VALUES["ln"]) for made in gate_folders.braces(token)]
        aimed = any(token.startswith(("-t", "--target-directory")) for token in args)
        targets = given if aimed or len(given) < 2 else given[:-1]
        last = os.path.join(folder, os.path.expanduser(given[-1])) if given else folder
        beside = last if os.path.isdir(last) else os.path.dirname(last)
        bases = [folder] if aimed or len(given) < 2 else [folder, beside]
        home, found = loop_paths.home(), []
        for token in targets:
            if EXPANSION.search(token):
                continue
            for path in dict.fromkeys(os.path.abspath(match) for base in bases
                                      for match in gate_folders.named(os.path.expanduser(token), base)):
                real = os.path.realpath(path)
                what = "the loop's home or a folder of the driver's records" \
                    if gate_records.record_folder(real, home) else "a project's folder in the specs repo" \
                    if gate_records.project_folder(real, gate_folders.known_specs()) else "a file the loop protects" \
                    if self.specs_files([path], folder, "ln", above=True) else None
                found += [LINK_TO_REFUSAL.format(name=token, what=what)] if what else []
        return list(dict.fromkeys(found))

    def home_permissions(self, program, args, folder):
        """Return the refusal for a permission change (chmod, chattr, chown, chgrp, setfacl) on the loop's home, a file
        directly in it, or the folders of its records (the marker folder, project-run): they are not made unreadable or
        immutable by a session, as they are not removed or moved. A work checkout kept below the home is not one.
        With -R the folders above the home count too."""
        home, found = os.path.realpath(loop_paths.home()), []
        recursive = any(token in ("-R", "-r", "--recursive") or re.fullmatch(r"-[A-Za-z]*[Rr][A-Za-z]*", token)
                        for token in args)
        for token in args:
            if token[:1] == "-" or program == "chmod" and MODE_WORD.fullmatch(token):
                continue
            for made in gate_folders.braces(os.path.expanduser(token)):
                if "ENGINEERING_LOOP_HOME" in made:
                    found.append(HOME_PERMISSION_REFUSAL.format(word=token, how=program))
                    continue
                if EXPANSION.search(made):
                    continue
                for match in dict.fromkeys([made, *gate_folders.named(made, folder)[1:]]):
                    path = os.path.realpath(os.path.join(folder, match))
                    # the home, a file directly in it, and the folders of its records; not a work checkout kept below it
                    records = [os.path.join(home, name) for name in (gate_records.SEEN_DIR, "project-run")]
                    held = path == home or os.path.dirname(path) == home and not os.path.isdir(path) \
                        or any(path == folder_ or path.startswith(folder_ + os.sep) for folder_ in records)
                    if held or recursive and home.startswith(path.rstrip(os.sep) + os.sep):
                        found.append(HOME_PERMISSION_REFUSAL.format(word=token, how=program))
        return list(dict.fromkeys(found))

    def home_globs(self, program, args, folder):
        """Return the refusal for a glob that can name a record of the loop's home by its name, whether or not the file
        is there now: the lock of the baseline exists only while it is written, so the disk cannot say what a glob
        matches; the pattern is matched against the names the home keeps."""
        home, found = os.path.realpath(loop_paths.home()), []
        names = (gate_records.BASELINE, gate_records.BASELINE + ".lock", gate_records.SEEN, gate_records.SEEN + ".lock",
                 gate_records.ACCEPT_RECORD, gate_records.SEEN_DIR)
        tokens = [token for token in args if token[:1] != "-"] if program in PERMISSION_PROGRAMS \
            else written_paths(program, args)  # written_paths knows the writers, not every permission program
        for token in tokens:
            for made in gate_folders.braces(os.path.expanduser(token)):
                base = os.path.basename(made.rstrip("/"))
                if not gate_folders.GLOB.search(base) or EXPANSION.search(made):
                    continue
                if os.path.realpath(os.path.join(folder, os.path.dirname(made))) == home \
                        and any(fnmatch.fnmatchcase(name, base) for name in names):
                    found.append(HOME_PERMISSION_REFUSAL.format(word=token, how=program))
        return found

    def hook_files(self, program, args, folder):
        """Return the refusals for a command that writes, removes or changes a protected file: the permission programs
        on the loop's home (home_permissions), a glob that can name a record of it (home_globs), and what
        hook_files_written finds for the others."""
        own = self.home_globs(program, args, folder)
        own += self.home_permissions(program, args, folder) if program in PERMISSION_PROGRAMS else []
        if program in PERMISSION_PROGRAMS and program != "chmod":
            return own
        return list(dict.fromkeys(own + self.hook_files_written(program, args, folder)))

    def alternates_written(self, program, paths, folder, how):
        """Return the refusal for a write to objects/info/alternates of a repo the loop judges: git reads objects from
        every folder it names, so a session that writes it brings another repo's objects (and its hooks' text) in."""
        if program in ("rm", "chmod"):
            return []
        for token in paths:
            path = os.path.realpath(os.path.join(folder, token))
            if os.path.basename(path) != "alternates":
                continue
            near = nearest_folder(folder, token)
            common = gate_trust.git_places(near)[1]
            if common and known(near) and gate_trust.folded(path) == gate_trust.folded(
                    os.path.join(common, "objects", "info", "alternates")):
                return [ALTERNATES_REFUSAL.format(how=how)]
        return []

    def hook_files_written(self, program, args, folder):
        """Return the refusal for a change to a file in the hooks folder of a repo the loop judges.

        Removing, moving or chmod -x, a copy, link, install, tee, truncate, dd of=, rsync or an in-place sed or perl
        onto it, a directory copy into the git folder that brings its own hooks folder, or a redirection into it. A
        run's engineering-loop.md and .production-key in the specs repo are not written either, nor the project's
        status.json, status.md, approval.json and tests-lock.json, a spec folder's item.json, tests-lock.json and
        .run/run-log.jsonl.
        """
        if program == "chmod" and not removes_exec(args):
            return []
        paths = [os.path.expanduser(made) for token in written_paths(program, args)
                 for made in gate_folders.braces(token)]  # as bash expands a brace word, before the paths are judged
        unresolved = [token for token in paths if EXPANSION.search(token) and not token.startswith("/dev/")]
        paths = [token for token in paths if not EXPANSION.search(token) and not token.startswith("/dev/")]
        paths += [match for token in paths if gate_folders.GLOB.search(token)
                  for match in gate_folders.named(token, folder)[1:]]  # what a glob among them names on disk now
        how = "a redirect" if program == "redirect" else program
        pending = [UNRESOLVED_REFUSAL.format(word=token, how=how) for token in unresolved[:1]
                   if program != "chmod" and self.protected_line(folder)]
        found = pending + self.specs_files(paths, folder, how) \
            + gate_trust.protected(paths, folder, how, known, hooks_folders) if program != "chmod" else []
        found += gate_person_settings.written(paths, folder, how, self.start) if program != "chmod" else []
        if program in ("cp", "mv", "ln", "install", "rsync", "rm"):
            found = list(dict.fromkeys(found + self.words_reach(program, args, folder)
                                       + gate_person_settings.folder_refusal(
                                           program, args, folder, self.start, self.source or "")))
        found += self.link_targets(args, folder) if program == "ln" else []
        found += self.alternates_written(program, paths, folder, how)
        if program in ("rm", "mv"):
            found += [STATE_REFUSAL.format(name=token, how=how).replace("specs repo: ", "driver record: ", 1)
                      for token in paths
                      if gate_records.holds_records(os.path.realpath(os.path.join(folder, token)), loop_paths.home())]
        in_git = ".git" in os.path.realpath(folder).split(os.sep)
        near = [nearest_folder(folder, token) for token in paths if in_git or re.search(r"hooks|\.git", token)]
        repos = {folder, *near}
        copied = directory_sources(program, args, folder)
        for repo in sorted(repos):
            if not refusable(repo):
                continue
            for hooks in hooks_folders(repo):
                for token in paths:
                    path = os.path.realpath(os.path.join(folder, token))
                    below = path == hooks or path.startswith(hooks + os.sep)
                    above = program in ("rm", "mv", "chmod") and hooks.startswith(path.rstrip(os.sep) + os.sep)
                    into = path == os.path.dirname(hooks) and any(
                        os.path.basename(source) == os.path.basename(hooks)
                        or os.path.isdir(os.path.join(source, os.path.basename(hooks))) for source in copied)
                    if below or above or into:
                        return found + [HOOKS_REFUSAL + f" ({program} {token})."]
        return found
