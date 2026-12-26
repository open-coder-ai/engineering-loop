"""The runs made in the projects linked on this machine, and whether another repo is a copy of such a project.

Asked for a push in a repo that has no link of its own (gate_elsewhere). The names come from the loop's home and the
notes' folders alone, each read once; git is asked in a project only when a run of it is in question."""
import contextlib
import io
import os
import subprocess

import lean_record
import loop_paths
import records_place
from gate_base import CannotCheck, git, spec_folder
from gate_gitrepo import default_names, pushed_to
from gate_rules_lean import asked
from gate_rules_lean_carried import finished, listed
from loop_md import clean_text
from loop_paths_records import origin_key

FAILURES = (CannotCheck, loop_paths.NotSet, OSError, subprocess.SubprocessError, SystemExit, ValueError, KeyError,
            TypeError, AttributeError)
AT_ONCE = 400  # commits one git call is asked about: a command line on Windows holds no more


def lines(where, *args):
    """Return the lines a git command prints that hold something, or [] when it fails."""
    return [line.strip() for line in listed(where, *args) if line.strip()]


def has_git(where):
    """Say whether git finds a repo at a folder."""
    return git(where, "rev-parse", "--git-dir", check=False) is not None


def held_in(where, commits):
    """Return those of the commits a repo holds."""
    commits = sorted({one for one in commits if isinstance(one, str) and one.isalnum()})
    return {one for at in range(0, len(commits), AT_ONCE) for one in lines(
        where, "rev-list", "--no-walk", "--ignore-missing", *commits[at:at + AT_ONCE])}


class Runs:
    """The linked projects and their runs, read once for one push."""

    def __init__(self):
        self.places = {}  # project's top folder: the folders its notes may lie in
        for entry in loop_paths.load()["projects"].values():
            root = str(entry.get("root") or "")
            if not root:
                continue
            name = str(entry.get("name") or os.path.basename(root))
            for top in (str(entry.get("specs") or ""), os.path.join(root, records_place.FOLDER)):
                if top:
                    self.places.setdefault(root, set()).add(
                        os.path.join(os.path.realpath(os.path.expanduser(top)), name))
        self.kept = None

    def small(self):
        """Return {project: {run name: (its folder, its record)}} of the small runs."""
        if self.kept is None:
            tops = {place + os.sep: root for root, places in self.places.items() for place in places}
            with contextlib.redirect_stderr(io.StringIO()):  # a push that passes says nothing of the loop's record
                records = asked(lean_record.runs)
            self.kept = {}
            for folder, record in records.items():
                above = folder
                while (above := os.path.dirname(above)) != os.path.dirname(above):
                    if above + os.sep in tops:
                        self.kept.setdefault(tops[above + os.sep], {})[os.path.basename(folder)] = (folder, record)
                        break
        return self.kept

    def made_in(self, run):
        """Return the projects a run of this name was made in: a small run's record, or the folder of its feature."""
        found = [root for root, runs in self.small().items() if run in runs]
        for root, places in self.places.items():
            if root not in found and any(self.folder_of(root, place, run) for place in places):
                found.append(root)
        return sorted(found)

    @staticmethod
    def folder_of(root, place, run):
        """Return the folder of a feature in a project's notes, None when there is none."""
        if not os.path.isdir(place):
            return None
        try:
            return spec_folder({"folder": place}, run)
        except (CannotCheck, OSError) as error:
            raise CannotCheck(f"the notes of the project at {clean_text(root)} can't be read "
                              f"({clean_text(str(error))})") from error

    def same_project(self, root, where, args, options, run):
        """Say whether a repo is another copy of the project: it shares a remote with it or holds the run's own
        commits, or it is not made yet and only the name can be asked."""
        if not has_git(where):
            return True
        base = self.small().get(root, {}).get(run, ("", {}))[1].get("base")
        if base and held_in(where, [base]):
            return True
        if not os.path.isdir(root) or not has_git(root):
            return not base or lines(where, "rev-parse", "--is-shallow-repository") == ["true"]
        theirs = keys(root, [*addresses(root), root, os.path.join(root, ".git")])
        if theirs & keys(where, [*addresses(where), *pushed_to(where, args, options)]):
            return True
        return bool(held_in(where, lines(root, "rev-parse", "--verify", "--quiet",
                                         f"refs/heads/loop/{run}^{{commit}}")))

    def carried(self, where, sources):
        """Return [(branch, run, project)] for the branches of other names that hold commits of a small run which is
        not finished. A repo that holds no commit a run began at has none, and no project is asked."""
        bases = held_in(where, [record["base"] for runs in self.small().values() for _, record in runs.values()])
        near = {root: {run: made for run, made in runs.items() if made[1]["base"] in bases}
                for root, runs in self.small().items()} if bases else {}
        if not any(near.values()):
            return []
        merged = lines(where, "rev-parse", *(f"--remotes=*/{name}" for name in sorted(default_names(where))))
        past = ["--not", *(merged or sorted(bases))]
        here = {source: set(lines(where, "rev-list", source, *past)) for source in sources}
        found = []
        for root, runs in near.items():
            refs = set(lines(root, "for-each-ref", "--format=%(refname:lstrip=3)", "refs/heads/loop/")) \
                if runs and any(here.values()) and os.path.isdir(root) else set()
            for run in sorted(refs & set(runs)):
                folder, record = runs[run]
                made = set(lines(root, "rev-list", f"{record['base']}..refs/heads/loop/{run}"))
                source = next((one for one in sources if here[one] & made), None)
                if source and not over(root, folder, here[source] & made):
                    found.append((source, run, root))
        return found


def over(root, folder, made):
    """Say whether a small run is finished and green, as its own project's rules see it; what can't be asked is not."""
    try:
        return finished(root, asked(lambda: loop_paths.locate(root, owners=False)), folder, made)
    except FAILURES:
        return False


def addresses(repo):
    """Return the address of every remote of a repo."""
    return [line.partition(" ")[2] for line in lines(repo, "config", "--get-regexp", r"^remote\..*\.(push)?url$")]


def keys(repo, found):
    """Return what tells each address apart from another; a folder is read from the repo it is named in."""
    known_as = set()
    for one in found:
        path = os.path.join(repo, one[len("file://"):] if one.startswith("file://") else os.path.expanduser(one))
        known_as.add(origin_key(os.path.realpath(path) if os.path.isdir(path) else one) or one)
    return known_as
