"""The git rules of the loop gate's judge: the class is built from the mixins of gate_judge_git_rules, _home and _push."""
from gate_judge_git_home import JudgeGitHome
from gate_judge_git_push import JudgeGitPush
from gate_judge_git_rules import JudgeGitRules
from gate_judge_git_names import (  # noqa: F401
    PERMISSION_PROGRAMS, HOME_PERMISSION_REFUSAL, HOME_GIT_REFUSAL, LINK_TO_REFUSAL, PUSH_CONFIG, FETCH_CONFIG,
    FETCH_CONFIG_REFUSAL, forged_fetch, PUSH_CONFIG_REFUSAL, BOUNDARY_KEY, UNRESOLVED_REFUSAL, CONFIG_UNREAD_REFUSAL,
    CONFIG_ENV_REFUSAL, CONFIG_SCOPE_ENV, CONFIG_IFS_REFUSAL, SUBCOMMAND_REFUSAL, NOT_RESOLVED_REFUSAL,
    SETTINGS_REFUSAL,
)


class JudgeGit(JudgeGitRules, JudgeGitHome, JudgeGitPush):
    """The git rules of the loop gate's judge."""
