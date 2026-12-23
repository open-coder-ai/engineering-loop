"""The layout of a skill: SKILL.md, and references/ read at a step. A file that is read later is only as good as the
sentence in SKILL.md that sends the agent to it, and it cannot use ${CLAUDE_SKILL_DIR}: that is filled in SKILL.md alone.
"""
import glob
import os
import re
import shutil
import tempfile
import unittest
import helpers  # noqa: F401  (sets the suite's own HOME and git config)

PLUGIN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "plugins", "engineering-loop")
SKILLS = os.path.join(PLUGIN, "skills")
SHIPPED = frozenset(os.listdir(os.path.join(PLUGIN, "scripts")))
SKILL_BYTES, REFERENCE_BYTES, GATE_PART_BYTES, CONTENTS_OVER_LINES = 12000, 12000, 40000, 100
DEFINITION = ("`[plugin scripts path]` is `${CLAUDE_SKILL_DIR}/../../scripts`; write it out in full in every command, "
              "with the script's path in double quotes.")
# (the reference, the file it names): why naming it sends nobody on to a second file for the same step
ALLOWED_SEND_ON = {
    ("setup/references/settings.md", "models.md"): "says where the rule on the line stands; writing the file needs no read",
}
# files that may hold the variable's name, never a path built on it: why
ALLOWED_VARIABLE_NAME = {"rules/gate-layers.md": "says which variables the gate fills; it gives no command"}
# skills still over the size limit, not yet split; a name that no longer is over it fails the test below
NOT_YET_SPLIT = {"build", "idea-to-pr", "import-spec", "project-lead", "rules", "ship", "verify"}

GATE = re.compile(r"\b(before|if|when)\b", re.IGNORECASE)
HINT = re.compile(r"\bsee also\b|\bfor details\b|\bmore in\b", re.IGNORECASE)
CONTENTS = re.compile(r"^(#{1,3} +|\*\*)?Contents\b", re.MULTILINE)
CALL = re.compile(r"(?:\bpython3?|(?<![\w.])\.\.\.)\s+(?:-B\s+)?(?!\[plugin scripts path\]/\w+\.py)"
                  r"(?:[\"']?\[[^\]\n]*\])?[\"']?[^\s`\"']*?\b(\w+\.py)")


def read(path):
    """Return a file's text with line endings read as LF."""
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def sentences(text):
    """Return the sentences of a Markdown text, a list item, heading or table row never joined to the one before."""
    found = []
    for block in re.split(r"\n\s*\n|\n(?=\s*(?:[-*|#]|\d+[a-z]?\. ))", text):
        found += re.split(r"(?<=[.!?])\s+", " ".join(block.split()))
    return found


def gated(index, name):
    """Say whether a text sends to references/<name> at a step (before, if, when) or in a table row."""
    target = re.compile(r"(?<![\w-])references/" + re.escape(name) + r"(?![\w-])")
    return any(target.search(part) and not HINT.search(part) and (part.startswith("|") or GATE.search(part))
               for part in sentences(index))


def problems(root, not_yet_split=frozenset()):
    """Return what is wrong with the layout of the skills under root, one line each."""
    found = []
    every = {os.path.relpath(path, root).replace(os.sep, "/"): read(path)
             for path in glob.glob(os.path.join(root, "**", "*.md"), recursive=True)}
    references = {name for name in every if "/references/" in name}
    beside_rules = {name for name in every if re.fullmatch(r"rules/[^/]+\.md", name)} - {"rules/SKILL.md"}
    targets = {name.rsplit("/", 1)[1] for name in references | beside_rules}
    for name, text in sorted(every.items()):
        skill, base = name.split("/")[0], name.rsplit("/", 1)[1]
        size = len(text.encode("utf-8"))
        if base == "SKILL.md" and size > SKILL_BYTES and skill not in not_yet_split:
            found.append(f"{name}: {size} bytes, over {SKILL_BYTES}")
        if base != "SKILL.md" and name.split("/")[1] != "agents":
            if "${CLAUDE_SKILL_DIR}/" in text or "${CLAUDE_PLUGIN_ROOT}/" in text:
                found.append(f"{name}: a path variable is not filled in a file read later")
            elif re.search(r"CLAUDE_(SKILL_DIR|PLUGIN_ROOT)", text) and name not in ALLOWED_VARIABLE_NAME:
                found.append(f"{name}: names a path variable")
        if name in references | beside_rules:
            found += [f"{name}: {script} is not run as `python [plugin scripts path]/{script}`"
                      for script in CALL.findall(text) if script in SHIPPED]
        if name not in references:
            continue
        gate_part = skill == "rules" and base.startswith("gate-")
        index = every.get("rules/gate-layers.md" if gate_part else f"{skill}/SKILL.md", "")
        if not gated(index, base):
            found.append(f"{name}: no sentence with before, if or when, and no table row, sends to it")
        limit = GATE_PART_BYTES if gate_part else REFERENCE_BYTES
        if size > limit:
            found.append(f"{name}: {size} bytes, over {limit}")
        if len(text.splitlines()) > CONTENTS_OVER_LINES and not CONTENTS.search("\n".join(text.splitlines()[:20])):
            found.append(f"{name}: over {CONTENTS_OVER_LINES} lines and no contents list on top")
        for other in sorted(targets - {base}):
            if re.search(r"(?<![\w-])" + re.escape(other) + r"(?![\w-])", text) and (name, other) not in ALLOWED_SEND_ON:
                found.append(f"{name}: sends on to {other}")
    for skill in sorted({name.split("/")[0] for name in references}):
        count = " ".join(every.get(f"{skill}/SKILL.md", "").split()).count(DEFINITION)
        if count != 1:
            found.append(f"{skill}/SKILL.md: says {count} times, not once, what [plugin scripts path] is")
    return found


class Attacks(unittest.TestCase):
    """Each way to break the layout is named; the sound folder is not."""

    INDEX = f"# S\n\n{DEFINITION}\n\n## Steps\n1. Before you fix, read `references/fix.md`.\n"
    FIX = "# Fix\nRun `python [plugin scripts path]/loop_paths.py show`.\n"

    def folder(self, **files):
        """Make a skills folder of one sound skill, with the given files added or replaced; return its problems."""
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, True)
        made = {"s/SKILL.md": self.INDEX, "s/references/fix.md": self.FIX}
        made.update({key.replace("__", "/").replace("_md", ".md"): value for key, value in files.items()})
        for name, text in made.items():
            path = os.path.join(root, *name.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
        return problems(root)

    def one(self, expected, **files):
        """Check that the files raise exactly one problem, and that it says what is expected."""
        found = self.folder(**files)
        self.assertEqual(len(found), 1, found)
        self.assertIn(expected, found[0])

    def index(self, step):
        """Return a SKILL.md whose only step is the given text."""
        return f"# S\n\n{DEFINITION}\n\n## Steps\n{step}\n"

    def test_the_sound_folder_has_no_problem_and_a_table_row_is_enough(self):
        self.assertEqual(self.folder(), [])
        self.assertEqual(self.folder(s__SKILL_md=self.index("| fix | `references/fix.md` |")), [])

    def test_a_reference_nothing_sends_to_at_a_step(self):
        for step in ("1. Fix it.", "1. The long form is in `references/fix.md`.",
                     "1. For details, if you like, read `references/fix.md`.", "1. See also `references/fix.md` when stuck.",
                     "1. Before you fix, think.\n2. Read `references/fix.md`.",
                     "1. Read `references/fix.md`. Then, if it fails, stop.",
                     "1. Before you fix, read `references/prefix.md` and `other/fix.md`."):
            with self.subTest(step):
                self.one("sends to it", s__SKILL_md=self.index(step))

    def test_a_reference_that_sends_on(self):
        step = self.index("1. Before you fix, read `references/fix.md`.\n2. Before you ship, read `references/ship.md`.")
        self.one("sends on to ship.md", s__SKILL_md=step, s__references__ship_md="# Ship\n",
                 s__references__fix_md=self.FIX + "Then read `ship.md`.\n")
        self.one("sends on to models.md", rules__models_md="# Models\n",
                 s__references__fix_md=self.FIX + "Then read `models.md`.\n")

    def test_the_sizes_and_the_contents_list(self):
        self.one("over 12000", s__SKILL_md=self.INDEX + "x" * 12000)
        self.one("over 12000", s__references__fix_md=self.FIX + "é" * 6000)
        self.one("no contents list", s__references__fix_md=self.FIX + "line\n" * 100)
        self.assertEqual(self.folder(s__references__fix_md="# Fix\n## Contents\n" + "line\n" * 100), [])
        self.one("no contents list", s__references__fix_md="# Fix\n" + "line\n" * 100 + "## Contents\n")

    def test_a_path_variable_in_a_file_read_later(self):
        self.one("path variable", s__references__fix_md='# Fix\n`cat "${CLAUDE_PLUGIN_ROOT}/x"`\n')
        self.one("path variable", s__references__fix_md="# Fix\n`${CLAUDE_SKILL_DIR}` is the folder.\n")
        self.one("path variable", rules__models_md='`python "${CLAUDE_SKILL_DIR}/../../scripts/x.py"`\n')
        self.one("path variable", s__finish_md='`python "${CLAUDE_SKILL_DIR}/../../scripts/x.py"`\n')

    def test_a_command_in_another_form(self):
        for call in ("python loop_paths.py show", 'python "[plugin scripts path]/../loop_paths.py" show',
                     '... loop_paths.py" show', "python3 scripts/loop_paths.py show", "python -B loop_paths.py show"):
            with self.subTest(call):
                self.one("is not run as", s__references__fix_md=f"# Fix\nRun `{call}`.\n")

    def test_what_the_placeholder_is_is_said_once(self):
        step = "1. Before you fix, read `references/fix.md`."
        self.one("0 times", s__SKILL_md=f"# S\n\n## Steps\n{step}\n")
        self.one("2 times", s__SKILL_md=self.index(step) + DEFINITION + "\n")
        self.one("0 times", s__SKILL_md=self.index(step).replace(", with the script's path in double quotes", ""))


class TheShippedSkills(unittest.TestCase):
    """The plugin's own skills keep the layout."""

    def test_the_layout(self):
        self.assertEqual(problems(SKILLS, NOT_YET_SPLIT), [])

    def test_no_name_stays_on_the_not_yet_split_list_once_its_skill_fits(self):
        fits = {skill for skill in NOT_YET_SPLIT
                if len(read(os.path.join(SKILLS, skill, "SKILL.md")).encode("utf-8")) <= SKILL_BYTES}
        self.assertEqual(fits, set())

    def test_every_allowance_is_still_used(self):
        for name, other in ALLOWED_SEND_ON:
            self.assertIn(other, read(os.path.join(SKILLS, name)), name)
        for name in ALLOWED_VARIABLE_NAME:
            self.assertIn("CLAUDE_SKILL_DIR", read(os.path.join(SKILLS, name)), name)


if __name__ == "__main__":
    unittest.main()
