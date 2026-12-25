"""Judge a point's test where the runner names no test: run it alone by its name, else say only what its file shows."""
import re

import lean_facts_alone as single
import lean_facts_cut as cutting
import lean_facts_titles as titles
import lean_kinds as kinds
from lean_facts_old import Suite
from lean_facts_points import CUTS
from lean_facts_titles import ABSENT, UNCHANGED

WHOLE = "by its whole file: the runner names no single test"
PASSES = "passes without the change"


def spelled(text):
    """Return a text as a runner may write a title in it: every sign that is no word's as one."""
    return "_" + re.sub(r"[\W_]+", "_", text) + "_"


class Unread:
    """The runs of one take that were read by their exit code, for judging the tests a point names."""

    def __init__(self, evidence, copies, tree):
        """`evidence`: what the runs and the two trees say; `copies`: the clean copies; `tree`: the change's."""
        self.held, self.copies, self.tree = evidence, copies, tree
        self.runs = [run for run in evidence.now.runs if not run["read"]]
        self.guards, self.files, self.said = set(), {}, {}

    def one(self, name):
        """Return "" when the named test shows its point, else why it does not."""
        if name not in self.said:
            why = self.judged(name, *titles.parts(name))
            if why.endswith(PASSES):
                self.guards.add(name)
            self.said[name] = why
        if name in self.guards and self.held.only and self.held.asks:  # a test of what works was all that was asked
            self.held.notes[name] = kinds.ASKED
            return ""
        return self.said[name]

    def judged(self, name, file, chain):
        """Judge one test by a run of it alone, else by its file, which must hold it as a new or changed one."""
        source, old = self.held.texts(file), self.held.old_texts(file)
        if not source:
            return f"{name}: {ABSENT}"
        lacking = UNCHANGED if old == source else titles.absent(file, source, old, chain)
        why = self.alone(name, file, chain, lacking) if old != source or self.held.beside(file) else None
        if why is None:
            why = lacking or self.whole(file, chain)
            if not why:
                self.held.notes[name] = WHOLE
                self.files[name] = file
        return why and f"{name}: {why}"

    def alone(self, name, file, chain, lacking):
        """Judge a test run alone; None when the runner cannot do that, or does not say that it did.

        `lacking`: why the file's text does not say that the test is new; then the runner must."""
        for run in self.runs:
            made = single.command(run["line"], self.tree, name)
            every = single.counted(run["out"], made.count) if made else None
            if not made or not every and not made.exact:
                continue
            now = self.copies.run(self.tree, made.line, f"{name} alone on the change", one=True)
            ran = single.counted(now["out"], made.count)
            if ran == 0 and not titles.written(file, self.held.texts(file), chain):
                return ABSENT  # its title would fit a row of cases, and no row has it
            if not ran or ran > 1 and (not made.exact or ran == every) or now["end"] == "time":
                continue  # none, too many, or a name the command did not hand on
            if now["end"] != "pass" and run["end"] == "pass":
                continue  # red for something else, as a limit on coverage: every test together is green
            if now["end"] != "pass":
                return "it does not pass now"
            was = self.before(name, file, chain, made)
            if not single.counted(was["out"], made.count) or was["end"] == "time":
                continue  # its file did not load: that says nothing of this test
            if was["end"] == "pass":
                return PASSES
            if lacking == ABSENT and not titles.printed(was["out"], titles.last(file, chain)):
                continue  # the runner may have taken the name for a part of another test's
            if lacking:
                own = self.copies.run(self.held.before.plain(), made.line, f"{name} as it stood", one=True)
                if own["end"] != "pass" and single.counted(own["out"], made.count):
                    return UNCHANGED
            missing, broken, _ = self.held.judge(was["out"])
            return "" if missing else f"red without the change, but {broken}"
        return None

    def before(self, name, file, chain, made):
        """Return the run of one test alone without the change; what keeps its file from loading there is taken out."""
        texts, cut = {file: self.held.texts(file)}, None
        for _ in range(CUTS):
            was = self.copies.run(self.held.before.beside(file, cut), made.line, f"{name} alone without the change",
                                  one=True)
            missing, _, wanted = self.held.judge(was["out"])
            if single.counted(was["out"], made.count) or was["end"] == "time" or not missing:
                return was
            cut, _ = cutting.without(file, cut or texts, was["out"], wanted, chain)
            if not cut:
                return was
        return was

    def whole(self, file, chain):
        """Judge a file as a whole: it is green now, and red without the change for what the change brings."""
        held = self.held
        if any(run["end"] != "pass" for run in self.runs):
            return "the tests are not green now"
        if not held.green:
            return "the tests were not green before the change, so a red run shows nothing"
        before = Suite([run for run in held.before.alone(file).runs if not run["read"]])
        if before.silent():
            return f"not run without the change ({before.silent()})"
        out = "\n".join(run["out"] for run in before.runs)
        if all(run["end"] == "pass" for run in before.runs):
            return PASSES
        missing, broken, _ = held.judge(out)
        if not missing:
            return f"red without the change, but {broken}"
        title, red = titles.last(file, chain), spelled(out)
        beside = titles.others(file, held.texts(file), title)
        if spelled(title) not in red and any(spelled(one) in red for one in beside):
            return "the red run without the change names other tests of its file, not this one"
        return ""
