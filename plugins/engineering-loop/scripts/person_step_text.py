"""The text a person's step shows at the permission prompt: what each step does, for what, and the mode refusal."""
import os

ASK_MODES = ("default", "acceptEdits", "auto", "plan")  # the modes in which a call that asks reaches a person

WHAT = {
    "approve": "approve the project folder {target}: check it, then write approval.json with the hash of each file "
               "and the settings it sets",
    "accept-commands": "let the loop go by the settings file as it is now and run its command lines with nobody "
                       "asked; read the old and the new lines first",
    "accept": "accept the project's status files and tests lock in {target} as they are now, after a hand edit",
    "amend": "open an amendment of the approved split {target}: write its record's skeleton (amendments.md) and stop "
             "every resume and next item until you have changed the documents, approved them and re-pinned",
    "amend --cancel": "cancel the open amendment of the approved split {target}: remove its block from amendments.md "
                      "and let every resume and next item go on under the approval the run already has, without "
                      "re-pinning; the documents must be back to what that approval covers",
    "unpark": "accept the committed tests lock of parked item {target}, so resume delivers it after every check "
              "runs again",
    "clear-session": "close the session launch a killed run left for item {target}, so the item can run again; "
                     "check first that no agent session of that item is still running",
    "resume": "lift the stop that waits on you in {target} (one you made, the Stop after brake or an approval park), "
              "so the agent's next resume carries the project on",
    "resume --approval": "re-pin the run of {target} to the amended approval, so every later feature runs under it "
                         "and no longer under the one it began with; read the amendment and what it changed first",
    "ship": "record that the final pull request of split {target} merged, so the split takes no more features and "
            "no runs",
    "accept-config": "record the protected git settings of {target} as they are now (core.bare, core.hooksPath, "
                     "core.fsmonitor and the other guarded keys), so a change made before this is no longer refused",
    "accept-finding": "accept one open blocking finding of the close-time security review, {target}, so the close is "
                      "no longer refused for it at that head (a new head voids it); read the row and the reason first",
    "accept-check": "accept one failed preflight check of the approved split {target}, so start and resume pass it "
                    "as accepted by the name you give and stop on every other fail; it holds for this approval only",
    "accept-settings": "let sessions the loop starts run with the agent settings committed in {target}: read them "
                       "first, as their hooks and commands run with nobody asked; a changed file is asked again",
    "clean --failed-too": "remove the dry-run sandbox {target} although its last report failed: a failed dry run is "
                          "evidence, and it is gone once removed",
    "doctor --fix": "change what this machine lacks, and nothing else: {target}",
    "snapshot": "take a snapshot of {target}: hash every file under it into the store and print the head, which you "
                "keep as the anchor where the agent cannot write; read the head it prints",
    "add": "add the remote {target}: the specs repo is pushed to that address from then on, so read the address "
           "first; nothing is contacted now",
    "accept-row": "accept one open blocking row of the reader, {target}, so the pull request is no longer refused "
                  "for it at that tree (changed code voids it); read the row and the reason first",
    "accept-notes": "take the loop's notes of {target} as they are now as its own copy: read each approval and tests "
                    "lock first; an approval the home cannot confirm is taken out and asked again; the old copy is "
                    "kept aside",
    "reopen": "reopen the finished split {target}: its project-verify.md record is superseded, no feature runs until "
              "it is, and the next finish needs a full suite run on the new head",
}


def target(words):
    """Return what a step acts on, as the prompt names it: the folder approved (with the features and the file to read
    for each), the repo, the parked item or feature, or the split."""
    def value(flag):
        for index, word in enumerate(words):
            if word == flag and index + 1 < len(words):
                return words[index + 1]
            if word.startswith(flag + "="):
                return word[len(flag) + 1:]
        return None
    if words[0] == "approve":
        folder = next((word for word in words[1:] if not word.startswith("-") and word != value("--by")), "?")
        named = [name for name in (value("--features") or "").split(",") if name]
        reads = "".join(f" (feature {name}: read {os.path.join(folder, name, 'feature.md')})" for name in named)
        return f"{folder}{reads} as {value('--by') or '?'}"
    if words[0] in ("unpark", "clear-session"):
        return f"{value('--feature') or value('--item') or '?'} in repo {value('--repo') or '.'}"
    if words[0] == "ship":
        return next((word for word in words[1:] if not word.startswith("-") and word != value("--repo")), "?")
    if words[0] == "accept-finding":
        spec = next((word for word in words[1:] if not word.startswith("-") and word not in (
            value("--head"), value("--row"), value("--reason"))), "?")
        return (f"row {value('--row') or '?'} of {spec} at head {value('--head') or '?'}, "
                f"reason: {value('--reason') or '?'}")
    if words[0] == "accept-commands":
        return f"the lines {value('--hash') or '?'} of the run {value('--name') or '?'}"
    if words[0] == "accept-row":
        return f"row {value('--row') or '?'}, reason: {value('--reason') or '?'}"
    if words[0] == "accept-check":
        return (f"check {value('--check') or '?'} of {next((w for w in words[1:] if not w.startswith('-')), '?')}, "
                f"by {value('--by') or '?'}, reason: {value('--reason') or '?'}")
    if words[0] == "accept-settings":
        return (f"{next((w for w in words[1:] if not w.startswith('-')), '?')} (content {value('--hash') or '?'}), "
                f"by {value('--by') or '?'}")
    if words[0] == "clean":
        return next((word for word in words[1:] if not word.startswith("-")), "the last sandbox started")
    if words[0] == "doctor":
        import onboard_fix  # here, not at the top: only this prompt needs the doctor's checks
        return onboard_fix.preview()
    if words[0] == "snapshot":
        import person_step_lead  # here, not at the top: only this prompt reads folder_backend's parser
        found = person_step_lead.snapshot_args(words)
        return f"{found[0]} (store {found[1]})" if found else "nothing: the script refuses these words"
    if words[0] == "add":
        import specs_remote  # here, not at the top: only this prompt reads the script's own reading of the words
        found = specs_remote.args_of(words)
        return (f"origin at {found[1]} to the specs repo {found[0]}" if found
                else "nothing: the script refuses these words")
    if words[0] == "accept-notes":
        import records_accept  # here, not at the top: only this prompt reads the notes
        lines = records_accept.shown(value("--repo") or ".")
        more = f" (and {len(lines) - 20} more)" if len(lines) > 20 else ""
        return f"repo {value('--repo') or '.'}" + (": " + "; ".join(lines[:20]) + more if lines else "")
    if words[0] in ("reopen", "amend"):
        return f"{value('--split') or '?'} in repo {value('--repo') or '.'}"
    return f"repo {value('--repo') or '.'}"


def ask_reason(script, words, path=None):
    """Return the text the person reads in the permission prompt: what the step does, for what, that it is theirs,
    and the full path of the script it runs when that is given."""
    flag = {"resume": "--approval", "amend": "--cancel", "clean": "--failed-too", "doctor": "--fix"}.get(words[0])
    what = WHAT[f"{words[0]} {flag}" if flag and any(word.split("=")[0] == flag for word in words) else words[0]
                ].format(target=target(words))
    where = f" The script: {path}." if path else ""
    return (f"Engineering loop: a person's step ({script} {words[0]}).{where} Allowing it is your decision as the "
            f"person: it will {what}. Choose Allow only if you have read what it accepts; Deny and it does not run.")


def mode_refusal(mode, agent=None, command=None):
    """Return the refusal for a permission mode in which no prompt is assured, else None.

    For an agent other than Claude Code (`agent` names it) the modes are not its own, so the text names none: the step
    is run in the person's own terminal, and the command (shortened) is given.
    """
    if mode in ASK_MODES:
        return None
    if agent not in (None, "claude"):
        shown = " ".join((command or "").split())
        shown = shown if len(shown) <= 300 else shown[:297] + "..."
        return (f"Engineering loop: refused. This is a person's step, approved only at a permission prompt, and the "
                f"gate cannot send {agent}'s call to one. A person runs it in their own terminal"
                + (f": {shown}" if shown else "."))
    return ("Engineering loop: refused. This is a person's step, approved only at the app's permission prompt, and "
            f"in permission mode {mode or 'unknown'} no prompt is assured. Switch to default, acceptEdits, auto or "
            "plan mode and run it again, or run it yourself in your own terminal.")


def signal_phrase(signal):
    """Return how a refusal says what showed an agent's shell: a marker is set, or a phrase (process_ancestry)."""
    return signal if " " in signal.strip() else f"{signal} is set"


def refusal(word, signal, why):
    """Return the refusal a step prints in an agent's shell without a usable grant."""
    return (f"{word} is for a person's own terminal, or the app's permission prompt; this shell is an agent's "
            f"({signal_phrase(signal)}) and {why}. Run the step with the agent's Bash tool and choose Allow at the "
            "prompt, or run it yourself in your own terminal")
