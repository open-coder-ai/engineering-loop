"""The Judge class of the gate: one shell command judged by the gate's judge modules (H5 split of loop_gate.py)."""



from gate_judge_core import JudgeCore
from gate_judge_git import JudgeGit
from gate_judge_specs import JudgeSpecs, held_state_files, state_parent  # noqa: F401
from gate_judge_gh import JudgeGh
from gate_judge_l2 import JudgeL2


class Judge(JudgeCore, JudgeGit, JudgeSpecs, JudgeGh, JudgeL2):
    """Judge one shell command text: every commit, pull request and merge in it, and every part it cannot read."""
