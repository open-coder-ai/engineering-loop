"""The git settings and environment variables whose value is a command git (or a program it starts) runs.

Such a value is a script the gate does not read, so wherever the config rules judge a folder, setting one is refused
whatever its value: by `git -c`, `--config-env`, GIT_CONFIG_COUNT/KEY_n, a `git config` write in any form, or, for the
environment forms, a `VAR=` prefix, `env VAR=…` or an assignment or `export`. The one exception: an editor or pager
given exactly `true`, `:` or `cat`, or nothing, which runs nothing of the agent's (`git -c core.editor=true rebase
--continue`, `GIT_EDITOR=true git commit --amend --no-edit`); and core.fsmonitor given a boolean, which is git's own
daemon, not a command.
"""
import re

# Checked against `git help --config` (git 2.43); beyond the review's list it adds core.alternateRefsCommand,
# gpg.ssh.defaultKeyCommand, gc.recentObjectsHook, guitool.*.cmd, man.*.cmd, help.browser, instaweb.browser and the
# tool paths git runs (browser.*.path, difftool.*.path, mergetool.*.path). ssh.variant names how core.sshCommand is
# called, not a command, and is kept: refusing it costs nothing.
COMMAND_KEYS = re.compile(
    r"^(?:core\.(?:fsmonitor|pager|editor|sshcommand|askpass|gitproxy|hookspath|alternaterefscommand)|pager\..+|"
    r"sequence\.editor|diff\.external|diff\..+\.(?:command|textconv)|merge\..+\.driver|"
    r"filter\..+\.(?:clean|smudge|process)|ssh\.variant|credential(?:\..+)?\.helper|gpg(?:\..+)?\.program|"
    r"gpg\.ssh\.defaultkeycommand|interactive\.difffilter|uploadpack\.packobjectshook|"
    r"remote\..+\.(?:uploadpack|receivepack)|(?:diff|merge)tool\..+\.(?:cmd|path)|(?:web|help|instaweb)\.browser|"
    r"browser\..+\.(?:cmd|path)|sendemail\..+|guitool\..+\.cmd|man\..+\.cmd|gc\.recentobjectshook)$", re.IGNORECASE)
ALIAS = re.compile(r"^alias\..+$", re.IGNORECASE)
COMMAND_ENV = ("GIT_EDITOR", "GIT_SEQUENCE_EDITOR", "GIT_PAGER", "PAGER", "EDITOR", "VISUAL", "GIT_SSH",
               "GIT_SSH_COMMAND", "GIT_EXTERNAL_DIFF", "GIT_ASKPASS", "SSH_ASKPASS", "GIT_PROXY_COMMAND")
# The editors and pagers that may be given a value that runs nothing: exactly one of INERT.
QUIET_KEYS = re.compile(r"^(?:core\.(?:editor|pager)|pager\..+|sequence\.editor)$", re.IGNORECASE)
QUIET_ENV = ("GIT_EDITOR", "GIT_SEQUENCE_EDITOR", "GIT_PAGER", "PAGER", "EDITOR", "VISUAL")
INERT = ("", "true", ":", "cat")
BOOLEAN = ("true", "false", "yes", "no", "on", "off", "1", "0", "")
KEY_REFUSAL = ("git setting {key} names a command git runs, a script the gate does not read: where the loop judges "
               "git's settings an agent does not set it (an editor or pager may be true, : or cat).")
ENV_REFUSAL = ("{name} names a command git or a program runs, a script the gate does not read: where the loop judges "
               "git's settings an agent does not set it (an editor or pager may be true, : or cat).")


def runs(key, value):
    """Say whether setting a git config key to this value (None when unknown) names a command git runs."""
    if ALIAS.match(key):
        return value is None or value.lstrip().startswith("!")
    if not COMMAND_KEYS.match(key):
        return False
    if key.lower() == "core.fsmonitor" and value is not None and value.strip().lower() in BOOLEAN:
        return False  # a boolean is git's own daemon, not a command
    return not (QUIET_KEYS.match(key) and value is not None and value.strip() in INERT)


def key_refusal(key, value):
    """Return the refusal for setting a git config key to this value, else None."""
    return KEY_REFUSAL.format(key=key) if runs(key, value) else None


def env_refusal(name, value):
    """Return the refusal for setting an environment variable that names a command, else None."""
    return ENV_REFUSAL.format(name=name) if name in COMMAND_ENV and not quiet(name, value) else None


def setting_refusals(pairs):
    """Return the refusals for git's own options: -c key=value (no "=" is true) and --config-env key=VAR."""
    found = []
    for flag, setting in pairs:
        key, equals, value = setting.partition("=")
        if flag == "-c":
            found.append(key_refusal(key, value if equals else "true"))
        elif flag == "--config-env":
            found.append(key_refusal(key, None))
    return [item for item in found if item]


def quiet(name, value):
    """Say whether an environment variable names an editor or pager that runs nothing (true, :, cat or empty)."""
    return name in QUIET_ENV and value is not None and value.strip() in INERT
