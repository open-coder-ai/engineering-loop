# A person's step

Part of the gate's text. The index by refusal is `gate-layers.md`.

- **A person's step taken without the person.** `check_backlog.py approve`, `quick_record.py full`, `loop_features.py ship`,
  `project_step.py reopen`, `loop_gate.py accept-config`,
  `close_review.py accept-finding`, `preflight_accept.py accept-check`, `dry_run.py clean --failed-too`, `onboard.py doctor --fix`, `folder_backend.py snapshot`, `specs_remote.py add` (the specs repo's first remote, at the address the prompt names; a remote added any other way there stays refused), and `project_run.py` `accept`, `amend` (also `amend --cancel`), `unpark`, `clear-session`, `resume --lift-stop`
  and `resume --approval HASH` (`person_step.STEPS`),
  run in an agent's shell only on a grant the plugin's hook writes when it sends that exact command to the app's
  permission prompt (`person_step.py`). A step is the plugin's own script, by its real path: another file with a
  step's name is a look-alike and is refused, and the prompt shows the script's full path. A grant is one file for each command line in `person-step-grants/` of the loop
  home, one live grant for each session (a session's earlier unused grant is deleted when it asks again, under a lock),
  and valid only for the session whose id the hook payload carried (`CLAUDE_CODE_SESSION_ID` in the step's shell,
  measured on Claude Code 2.1.337); a shell with no session id has no grant to use, and the old global grant file is no
  longer read. The steps read grants from `ENGINEERING_LOOP_HOME`, else from the account's home folder in the password
  database, never from `$HOME`, which a command can set. What the gate refuses, as far as it can read a command: a word
  that names the folder or a file in it (a glob that matches into it, a word built at run time that holds its name, a
  hard link to a grant), a write by the file tools, any command but a few that only look at names (`ls`, `cd`, `stat`,
  `du` and the like) that names the loop home or a folder above it, or runs in it (a search, an archive, a copy, a
  `find` piped to another program, `cd <home> && rg x`, a path fused to a flag such as `-o<path>`, a `file://` URL, an
  `@<path>` of curl), a glob with more than 20000 matches that starts in or above a guarded folder (never judged from
  some of its matches), and a command that sets, unsets or builds the name of `ENGINEERING_LOOP_HOME`, or sets `HOME`
  where a person's step is named, and a command that clears or sets `CLAUDECODE`, `AI_AGENT` or `CHOCK_AGENT_COMMIT`
  (`env -u`, `env -i`, `NAME=`, `unset`) and names a person's step script anywhere in its text, a `script -c` string
  included, as a text reading. The residuals, each held by the person's prompt and the account's file permissions
  only:
  - Still holds: code run from a script file is not read. A script the command writes through a heredoc is refused
    when it names a marker and does more to an environment than a plain read (`pop`, `del`, `clear`, `update`, `items`,
    `copy`, `dict(os.environ)`, `**os.environ`, an assignment, `env=`, `putenv`, `unsetenv`, `unset`, `env -`). Naming
    one in a list or a comment, and reading it, pass. A change made another way is not seen.
  - Still holds: a python, perl or node program that sets `ENGINEERING_LOOP_HOME` in its own environment and runs a
    step script, or joins a path from pieces at run time, is not seen.
  - Still holds: a read by the Read, Grep or Glob tools is not sent to the hook.
  - Still holds: a grant is not deleted when the person denies the prompt (whether Claude Code reports a denied prompt
    to any hook is unmeasured, and the plugin registers none).
  - Holds now, best-effort (STEP-ANCESTRY): clearing the markers no longer takes a step. Besides the markers the step
    reads its parent chain (`process_ancestry.py`): a `claude` process, or another listed agent (`codex`, `copilot`,
    `cursor-agent`, `droid`, `gemini`, `kimi`, `opencode`), among its ancestors is an agent's shell, whatever the
    environment says, so code that clears the markers without naming them (a name built from parts, `os.execve` with a
    fresh environment) still needs the hook's grant. In a person's own terminal, with no such ancestor, nothing
    changes. The read fails safe: a parent that exists and cannot be read (no `/proc` entry, no `ps`, no Windows
    snapshot), a chain that loops or is longer than 64, counts as an agent's. It reads `/proc` on Linux, `ps` on macOS
    and a toolhelp snapshot on Windows (a `node.exe` or other runtime ancestor is read by its command line, and one
    whose command line cannot be read counts as an agent's). Where a chain ends at pid 0 or 1 it also asks whether
    something hides what is above: a `/proc` that is not the kernel's procfs (checked by statfs), one that belongs to
    another PID namespace (`/proc/self` is not this process's own pid: root's `unshare -pf` with no new `/proc`) or has
    a mount over a process's own entries (`/proc/<pid>`, `/proc/self`), a user namespace that is not the host's
    (`unshare -U`, `-Urpf`, `-Urm`, and a rootless container's shell: a person there runs the step from the host), or
    a `/proc/1` in another PID namespace. Any of these counts as an agent's; the host's own namespaces, a rootful
    container's and a person's terminal do not. This is best-effort against an agent that builds a fake process
    environment, and it is not a boundary: root can bind-mount over `/proc`, or give a PID namespace its own `/proc`
    (`unshare -pf --mount-proc`), and the reads then say what it wrote. Code loaded into the step's own Python (`PYTHONPATH` with a `sitecustomize` module, `PYTHONSTARTUP`,
    `LD_PRELOAD`) can replace the check itself: the same cooperating-agent class, named and not fixed. The other layers still stand: the person's
    prompt and the one-use grant (a step with no grant is refused in the markers' own case), the gate's refusal of a
    write to the grant folder and of a command that names a step with the markers cleared, and the person's review at
    merge. Left, too: a step started so that no agent is among its parents is not seen (`tmux new-session -d`,
    `screen -dm`, `setsid`, `nohup ... &` and `systemd-run`, which the system gives to its reaper); with `/proc`
    mounted `hidepid=1` a person whose parent another user owns (sshd's privileged child, `su`, `sudo -u`) is refused
    with "parent process N could not be read" and the way out, because a root agent could `su nobody` and remount
    `/proc`: the person runs the step from a shell whose parents they own, or as the parent's user; and a step run
    with an environment that has no `CLAUDE_CODE_SESSION_ID` finds no grant to use, so it is refused even after an
    Allow.
  - Still holds: a session that sets `CLAUDE_CODE_SESSION_ID` to another session's value and finds that session's grant,
    or runs the step where the hook does not see it within ten minutes of a prompt the person denied, takes the step
    without the person; so does a person's own allow rule that Claude Code applies over the hook's `ask`
    (undocumented).
  - Still holds: the person's review of the project branch at merge.
