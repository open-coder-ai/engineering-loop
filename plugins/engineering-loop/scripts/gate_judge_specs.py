"""The specs-repo rules of the loop gate's judge."""
from gate_judge_specs_files import JudgeSpecsFiles
from gate_judge_specs_names import (  # noqa: F401
    EXCLUDING, PYTHON_STRING, PYTHON_WRITE, SLUG, held_state_files, state_parent,
)
from gate_judge_specs_runs import JudgeSpecsRuns
from gate_judge_specs_shell import JudgeSpecsShell
from gate_judge_specs_words import JudgeSpecsWords


class JudgeSpecs(JudgeSpecsRuns, JudgeSpecsFiles, JudgeSpecsWords, JudgeSpecsShell):
    """The specs-repo rules of the loop gate's judge."""
