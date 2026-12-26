"""The core of the loop gate's judge of one shell command text: JudgeCore is built from the gate_judge_core_* mixins."""
import gate_elsewhere_line
from gate_base import SCRIPT_DEPTH  # noqa: F401
from gate_judge_core_hidden import JudgeCoreHidden
from gate_judge_core_item import JudgeCoreItem
from gate_judge_core_names import (  # noqa: F401
    DEFAULT_REF, HOOK_CALL_REFUSAL, LINK_REFUSAL, WRAPPER_REFUSAL, HIDDEN_PUSH, REF_WRITERS, AFTER_SWITCH, FILTERS,
    WRITERS, EDITORS, READ_BY_WORDS,
)
from gate_judge_core_roots import JudgeCoreRoots
from gate_judge_core_run import JudgeCoreRun
from gate_judge_core_simple import JudgeCoreSimple
from gate_judge_core_texts import (  # noqa: F401
    ENV_REFUSAL, PREFLIGHT_REPO_REFUSAL, STDIN_CONFIG_REFUSAL, STDIN_GIT_REFUSAL,
)


class JudgeCore(JudgeCoreRun, JudgeCoreHidden, JudgeCoreRoots, JudgeCoreSimple, JudgeCoreItem):
    """The core of the loop gate's judge of one shell command text."""

    def __init__(self):
        """Keep what gh already said about each pull request, the aliases a command defines, and a lost folder."""
        self.heads = {}
        self.git_aliases, self.gh_aliases = {}, {}
        self.lost = False
        self.start = None
        self.roots, self.swept = {}, {}
        self.switched, self.worktree, self.started = {}, None, set()
        self.moved = {}  # the branch a repo without a link was moved to by this command (gate_elsewhere)
        self.line = gate_elsewhere_line.Line()  # the branches and folders this command makes before it pushes
        self.addressed = False
        self.source, self.unseen_files, self.feeds = None, [], False
        self.shadowed = False  # the outer command shadows a name: no substitution in a script it runs is read
        self.modes = {}  # whether a folder's repo has a project (project_mode)
        self.project = {}  # the project branch rule's State of each folder, read once (gate_project_wire)
        self.steps = []  # (script, words, folder) of each person's step the command runs (person_step)
        self.session = None  # the checkout of a layout-2 feature session ("" when this is none), read once
        self.visited = set()  # every folder the line's commands run in (the start, each cd's folder)

